"""Regime Agent (TRENDING / RANGING / VOLATILE / ILLIQUID) and Anomaly Agent (black-swan detection)."""

from __future__ import annotations

from trading_system.agents.base import BaseAgent
from trading_system.data.features import FeatureSnapshot
from trading_system.domain.enums import Regime, SignalDirection
from trading_system.domain.models import AgentVote


class RegimeAgent(BaseAgent):
    name = "regime"

    def classify(self, features: FeatureSnapshot) -> tuple[Regime, float, str]:
        if features.spread_bps >= 20.0 or features.volume_ratio < 0.15:
            return Regime.ILLIQUID, 0.90, f"Illiquid book (spread={features.spread_bps:.1f}bps, vol_ratio={features.volume_ratio:.2f})"
        if features.atr_pct >= 0.035 or features.realized_vol >= 0.03:
            return Regime.VOLATILE, 0.85, f"High volatility regime (ATR%={features.atr_pct:.2%}, rvol={features.realized_vol:.2%})"
        if features.adx >= 22.0 and abs(features.ema_trend_slope) >= 0.0007:
            return Regime.TRENDING, 0.82, f"Trending regime (ADX={features.adx:.1f}, slope={features.ema_trend_slope:.4f})"
        return Regime.RANGING, 0.78, f"Ranging regime (ADX={features.adx:.1f})"

    def _evaluate(self, features: FeatureSnapshot) -> AgentVote:
        regime, conf, reason = self.classify(features)
        return AgentVote(
            agent_name=self.name,
            direction=SignalDirection.NEUTRAL,
            confidence=conf,
            calibrated_confidence=conf,
            reason=reason,
            metadata={"regime": regime.value},
        )


class AnomalyAgent(BaseAgent):
    """Detects black-swan market shocks (flash crashes, spread blowups, extreme volume/VPIN spikes)."""

    name = "anomaly"

    def is_black_swan(self, features: FeatureSnapshot) -> tuple[bool, float, str]:
        triggers: list[str] = []
        if abs(features.return_1) >= 0.05:
            triggers.append(f"1-bar shock {features.return_1:.2%}")
        if abs(features.return_5) >= 0.10:
            triggers.append(f"5-bar shock {features.return_5:.2%}")
        if features.spread_bps >= 40.0:
            triggers.append(f"Spread blowup {features.spread_bps:.1f}bps")
        if features.volume_ratio >= 8.0 and abs(features.return_1) >= 0.03:
            triggers.append(f"Panic volume {features.volume_ratio:.1f}x")
        if features.vpin >= 0.92 and abs(features.return_1) >= 0.025:
            triggers.append(f"Extreme VPIN {features.vpin:.2f}")

        if triggers:
            return True, min(0.99, 0.75 + 0.08 * len(triggers)), "BLACK_SWAN: " + "; ".join(triggers)
        return False, 0.10, "Normal market behavior"

    def _evaluate(self, features: FeatureSnapshot) -> AgentVote:
        is_bs, conf, reason = self.is_black_swan(features)
        return AgentVote(
            agent_name=self.name,
            direction=SignalDirection.NEUTRAL,
            confidence=conf,
            calibrated_confidence=conf,
            reason=reason,
            metadata={"black_swan": is_bs},
        )


class RLSizingAgent:
    """Optional later-phase RL agent (PPO/DQN policy stub) proposing sizing/timing multiplier ONLY.

    Risk Manager ALWAYS overrides and strictly caps multiplier <= 1.0.
    """

    name = "rl_sizing"

    def __init__(self, enabled: bool = False) -> None:
        self.enabled = enabled

    def propose_size_multiplier(self, features: FeatureSnapshot, consensus_confidence: float) -> float:
        if not self.enabled:
            return 1.0
        # Conservative sizing reduction when volatility or VPIN is elevated
        vol_penalty = max(0.4, 1.0 - features.realized_vol * 15.0)
        vpin_penalty = max(0.5, 1.0 - max(0.0, features.vpin - 0.5))
        conf_scale = min(1.0, max(0.3, consensus_confidence))
        return round(min(1.0, max(0.25, vol_penalty * vpin_penalty * conf_scale)), 3)
