"""Meta-Controller: weighted voting, MTF alignment, regime adjustments, cost filter (>2x), rejection logging, per-agent circuit breakers."""

from __future__ import annotations

import uuid
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from trading_system.agents.base import BaseAgent
from trading_system.agents.mean_reversion import MeanReversionAgent
from trading_system.agents.ml_quant import MLQuantAgent
from trading_system.agents.news_sentiment import NewsSentimentAgent
from trading_system.agents.pattern_recognition import PatternRecognitionAgent
from trading_system.agents.regime import AnomalyAgent, RLSizingAgent, RegimeAgent
from trading_system.agents.scalping import ScalpingAgent
from trading_system.agents.trend import TrendAgent
from trading_system.config import RiskAndTradingConfig
from trading_system.data.features import FeatureSnapshot
from trading_system.domain.enums import Regime, RejectionCode, SignalDirection
from trading_system.domain.models import AgentVote, RejectionLogEntry, TradeSignal


@dataclass
class AgentHealth:
    name: str
    base_weight: float = 1.0
    operator_boost: float = 1.0
    suspended_by_breaker: bool = False
    suspended_by_operator: bool = False
    suspension_reason: str | None = None
    recent_outcomes: deque[float] = field(default_factory=lambda: deque(maxlen=25))

    @property
    def is_active(self) -> bool:
        return not (self.suspended_by_breaker or self.suspended_by_operator)

    @property
    def rolling_win_rate(self) -> float:
        if not self.recent_outcomes:
            return 0.55
        wins = sum(1 for r in self.recent_outcomes if r > 0)
        return wins / len(self.recent_outcomes)

    @property
    def rolling_pnl(self) -> float:
        return float(sum(self.recent_outcomes))

    @property
    def effective_weight(self) -> float:
        if not self.is_active:
            return 0.0
        perf_factor = max(0.3, min(1.6, 0.5 + self.rolling_win_rate))
        return round(self.base_weight * self.operator_boost * perf_factor, 4)


@dataclass
class MetaDecision:
    signal: TradeSignal | None
    regime: Regime
    black_swan_detected: bool = False
    rejection: RejectionLogEntry | None = None
    votes: list[AgentVote] = field(default_factory=list)


class MetaController:
    """Combines AI agent votes with strict multi-timeframe, regime, cost, and circuit-breaker discipline."""

    def __init__(
        self,
        *,
        trend_agent: BaseAgent | None = None,
        scalping_agent: BaseAgent | None = None,
        mean_reversion_agent: BaseAgent | None = None,
        pattern_agent: BaseAgent | None = None,
        ml_agent: MLQuantAgent | None = None,
        news_agent: NewsSentimentAgent | None = None,
        regime_agent: RegimeAgent | None = None,
        anomaly_agent: AnomalyAgent | None = None,
        rl_sizing_agent: RLSizingAgent | None = None,
        maker_fee_bps: float = 2.0,
        taker_fee_bps: float = 5.0,
        estimated_slippage_bps: float = 2.5,
        min_breaker_samples: int = 8,
        min_rolling_win_rate: float = 0.30,
        max_rolling_loss_usdt: float = -250.0,
    ) -> None:
        self.trend_agent = trend_agent or TrendAgent()
        self.scalping_agent = scalping_agent or ScalpingAgent()
        self.mean_reversion_agent = mean_reversion_agent or MeanReversionAgent()
        self.pattern_agent = pattern_agent or PatternRecognitionAgent()
        self.ml_agent = ml_agent or MLQuantAgent()
        self.news_agent = news_agent or NewsSentimentAgent()
        self.regime_agent = regime_agent or RegimeAgent()
        self.anomaly_agent = anomaly_agent or AnomalyAgent()
        self.rl_sizing_agent = rl_sizing_agent or RLSizingAgent(enabled=False)

        self.maker_fee_bps = maker_fee_bps
        self.taker_fee_bps = taker_fee_bps
        self.estimated_slippage_bps = estimated_slippage_bps
        self.min_breaker_samples = min_breaker_samples
        self.min_rolling_win_rate = min_rolling_win_rate
        self.max_rolling_loss_usdt = max_rolling_loss_usdt

        self.health: dict[str, AgentHealth] = {
            "trend": AgentHealth(name="trend", base_weight=1.3),
            "scalping": AgentHealth(name="scalping", base_weight=1.0),
            "mean_reversion": AgentHealth(name="mean_reversion", base_weight=0.9),
            "pattern_recognition": AgentHealth(name="pattern_recognition", base_weight=0.95),
            "ml_quant": AgentHealth(name="ml_quant", base_weight=1.1),
            "news_sentiment": AgentHealth(name="news_sentiment", base_weight=0.75),
        }
        self.rejection_log: list[RejectionLogEntry] = []

    def _log_rejection(self, symbol: str, code: RejectionCode, reason: str, details: dict[str, Any] | None = None) -> RejectionLogEntry:
        entry = RejectionLogEntry(symbol=symbol, code=code, reason=reason, details=details or {})
        self.rejection_log.append(entry)
        return entry

    def record_agent_outcome(self, agent_name: str, net_pnl_usdt: float) -> None:
        """Update rolling performance and trip per-agent circuit breaker if deteriorating."""
        h = self.health.get(agent_name)
        if h is None:
            return
        h.recent_outcomes.append(net_pnl_usdt)
        if len(h.recent_outcomes) >= self.min_breaker_samples:
            if h.rolling_win_rate < self.min_rolling_win_rate:
                h.suspended_by_breaker = True
                h.suspension_reason = f"Rolling win rate {h.rolling_win_rate:.1%} < {self.min_rolling_win_rate:.0%}"
            elif h.rolling_pnl <= self.max_rolling_loss_usdt:
                h.suspended_by_breaker = True
                h.suspension_reason = f"Rolling PnL {h.rolling_pnl:.2f} <= {self.max_rolling_loss_usdt:.2f}"

    def set_operator_override(self, agent_name: str, *, suspended: bool | None = None, boost: float | None = None) -> AgentHealth:
        h = self.health[agent_name]
        if suspended is not None:
            h.suspended_by_operator = suspended
            if not suspended:
                h.suspended_by_breaker = False
                h.suspension_reason = None
        if boost is not None:
            h.operator_boost = max(0.1, min(2.0, boost))
        return h

    def evaluate(
        self,
        features: FeatureSnapshot,
        cfg: RiskAndTradingConfig,
        *,
        now: datetime | None = None,
    ) -> MetaDecision:
        ts = now or datetime.now(timezone.utc)
        sym = features.symbol.upper()

        # 1. Regime & Anomaly checks first
        regime_vote = self.regime_agent.vote(features)
        anomaly_vote = self.anomaly_agent.vote(features)
        regime = Regime(regime_vote.metadata.get("regime", Regime.RANGING.value))
        is_black_swan = bool(anomaly_vote.metadata.get("black_swan", False))

        trend_vote = self.trend_agent.vote(features)
        scalp_vote = self.scalping_agent.vote(features)
        mr_vote = self.mean_reversion_agent.vote(features)
        pattern_vote = self.pattern_agent.vote(features)
        ml_vote = self.ml_agent.vote(features)
        self.news_agent.set_clock_for_evaluation(ts)
        news_vote = self.news_agent.vote(features)
        all_votes = [trend_vote, scalp_vote, mr_vote, pattern_vote, ml_vote, news_vote, regime_vote, anomaly_vote]

        if is_black_swan:
            rej = self._log_rejection(sym, RejectionCode.ANOMALY_BLACK_SWAN, anomaly_vote.reason)
            return MetaDecision(signal=None, regime=regime, black_swan_detected=True, rejection=rej, votes=all_votes)

        if bool(news_vote.metadata.get("news_veto", False)):
            rej = self._log_rejection(
                sym,
                RejectionCode.NEWS_MACRO_VETO,
                str(news_vote.metadata.get("veto_reason", news_vote.reason)),
                {"critical_sources": news_vote.metadata.get("critical_risk_sources", 0)},
            )
            return MetaDecision(signal=None, regime=regime, rejection=rej, votes=all_votes)

        if regime == Regime.ILLIQUID:
            rej = self._log_rejection(sym, RejectionCode.REGIME_ILLIQUID, regime_vote.reason)
            return MetaDecision(signal=None, regime=regime, rejection=rej, votes=all_votes)

        # 2. Multi-timeframe conflict veto: macro Trend vs Scalping opposing directions
        if (
            trend_vote.direction != SignalDirection.NEUTRAL
            and scalp_vote.direction != SignalDirection.NEUTRAL
            and trend_vote.direction != scalp_vote.direction
        ):
            high_conf_override = max(trend_vote.calibrated_confidence, scalp_vote.calibrated_confidence) >= 0.88
            if not high_conf_override:
                rej = self._log_rejection(
                    sym,
                    RejectionCode.MTF_CONFLICT,
                    f"Macro trend ({trend_vote.direction.value}) conflicts with scalp ({scalp_vote.direction.value})",
                    {"trend_conf": trend_vote.calibrated_confidence, "scalp_conf": scalp_vote.calibrated_confidence},
                )
                return MetaDecision(signal=None, regime=regime, rejection=rej, votes=all_votes)

        # 3. Weighted voting across active directional agents (rule-based + calibrated ML + news sentiment)
        # Safety invariant: news_sentiment alone can NEVER initiate a trade without market/ML confirmation.
        core_directional = [
            v
            for v in (trend_vote, scalp_vote, mr_vote, pattern_vote, ml_vote)
            if (self.health.get(v.agent_name).effective_weight if self.health.get(v.agent_name) else 1.0) > 0.0
            and not v.failed
            and v.direction != SignalDirection.NEUTRAL
        ]
        if not core_directional:
            rej = self._log_rejection(
                sym,
                RejectionCode.LOW_CONSENSUS,
                "All core market/ML agents voted NEUTRAL (news alone cannot open trades)",
            )
            return MetaDecision(signal=None, regime=regime, rejection=rej, votes=all_votes)

        long_score = 0.0
        short_score = 0.0
        total_weight = 0.0
        for v in (trend_vote, scalp_vote, mr_vote, pattern_vote, ml_vote, news_vote):
            h = self.health.get(v.agent_name)
            w = h.effective_weight if h else 1.0
            if w <= 0.0 or v.failed or v.direction == SignalDirection.NEUTRAL:
                continue
            total_weight += w
            if v.direction == SignalDirection.LONG:
                long_score += w * v.calibrated_confidence
            elif v.direction == SignalDirection.SHORT:
                short_score += w * v.calibrated_confidence

        if total_weight <= 0.0:
            rej = self._log_rejection(sym, RejectionCode.LOW_CONSENSUS, "All active directional agents voted NEUTRAL")
            return MetaDecision(signal=None, regime=regime, rejection=rej, votes=all_votes)

        net_score = (long_score - short_score) / total_weight
        consensus_conf = abs(net_score)
        direction = SignalDirection.LONG if net_score > 0 else SignalDirection.SHORT

        # Stricter consensus in VOLATILE regime
        min_consensus = 0.72 if regime == Regime.VOLATILE else 0.55
        if consensus_conf < min_consensus:
            rej = self._log_rejection(
                sym,
                RejectionCode.LOW_CONSENSUS,
                f"Consensus {consensus_conf:.2f} < threshold {min_consensus:.2f} (regime={regime.value})",
            )
            return MetaDecision(signal=None, regime=regime, rejection=rej, votes=all_votes)

        # 3b. Anti-Chase / Peak-Exhaustion Guard: never buy overbought tops or short oversold bottoms
        if direction == SignalDirection.LONG and (features.rsi >= 68.0 or features.bb_zscore >= 1.85):
            rej = self._log_rejection(
                sym,
                RejectionCode.LOW_CONSENSUS,
                f"Anti-chase guard blocked late LONG entry (RSI={features.rsi:.1f}, BB_z={features.bb_zscore:.2f})",
            )
            return MetaDecision(signal=None, regime=regime, rejection=rej, votes=all_votes)
        if direction == SignalDirection.SHORT and (features.rsi <= 32.0 or features.bb_zscore <= -1.85):
            rej = self._log_rejection(
                sym,
                RejectionCode.LOW_CONSENSUS,
                f"Anti-chase guard blocked late SHORT entry (RSI={features.rsi:.1f}, BB_z={features.bb_zscore:.2f})",
            )
            return MetaDecision(signal=None, regime=regime, rejection=rej, votes=all_votes)

        # 4. Compute entry, SL, TP, and cost filter: expected edge > (fees + slippage + funding) * 2
        entry = features.close
        sl_dist = cfg.atr_stop_multiplier * features.atr
        tp_dist = sl_dist * 1.45
        if direction == SignalDirection.LONG:
            sl = entry - sl_dist
            tp = entry + tp_dist
            funding_bps = max(0.0, features.funding_rate * 10_000.0)
        else:
            sl = entry + sl_dist
            tp = entry - tp_dist
            funding_bps = max(0.0, -features.funding_rate * 10_000.0)

        # Expected edge in bps scales with TP distance and consensus probability edge
        tp_bps = (tp_dist / max(1e-9, entry)) * 10_000.0
        sl_bps = (sl_dist / max(1e-9, entry)) * 10_000.0
        expected_edge_bps = consensus_conf * tp_bps - (1.0 - consensus_conf) * sl_bps

        # Round-trip maker entry + taker exit + slippage + expected funding
        total_cost_bps = self.maker_fee_bps + self.taker_fee_bps + self.estimated_slippage_bps + funding_bps
        required_edge_bps = total_cost_bps * cfg.cost_edge_multiplier

        if expected_edge_bps <= required_edge_bps:
            rej = self._log_rejection(
                sym,
                RejectionCode.INSUFFICIENT_EDGE,
                f"Expected edge {expected_edge_bps:.1f}bps <= {cfg.cost_edge_multiplier:.1f}x cost ({required_edge_bps:.1f}bps)",
                {"expected_edge_bps": expected_edge_bps, "total_cost_bps": total_cost_bps},
            )
            return MetaDecision(signal=None, regime=regime, rejection=rej, votes=all_votes)

        # 5. Regime + News caution sizing multiplier: RANGING = half size (0.5x), VOLATILE = 0.7x, TRENDING = 1.0x
        size_mult = 0.5 if regime == Regime.RANGING else (0.7 if regime == Regime.VOLATILE else 1.0)
        news_penalty = float(news_vote.metadata.get("size_penalty", 1.0))
        rl_mult = self.rl_sizing_agent.propose_size_multiplier(features, consensus_conf)
        final_size_mult = min(1.0, size_mult * news_penalty * rl_mult)

        signal = TradeSignal(
            signal_id=f"sig_{uuid.uuid4().hex[:12]}",
            symbol=sym,
            direction=direction,
            entry_price=entry,
            stop_loss=sl,
            take_profit=tp,
            atr=features.atr,
            confidence=round(consensus_conf, 4),
            expected_edge_bps=round(expected_edge_bps, 2),
            estimated_cost_bps=round(total_cost_bps, 2),
            regime=regime,
            size_multiplier=round(final_size_mult, 3),
            agent_votes=all_votes,
            created_at=ts,
        )
        return MetaDecision(signal=signal, regime=regime, votes=all_votes)
