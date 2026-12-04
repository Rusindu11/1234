"""News & Macro Sentiment Agent: RSS/CryptoPanic sentiment scoring, Macro Blackout Shield, and Multi-Source Shock Veto."""

from __future__ import annotations

from datetime import datetime, timezone

from trading_system.agents.base import BaseAgent
from trading_system.data.features import FeatureSnapshot
from trading_system.data.news_feed import NewsFeedAggregator, NewsSnapshot
from trading_system.domain.enums import SignalDirection
from trading_system.domain.models import AgentVote


class NewsSentimentAgent(BaseAgent):
    """Evaluates crypto market news sentiment, breaking critical shocks, and scheduled macro blackouts."""

    name = "news_sentiment"

    def __init__(
        self,
        *,
        aggregator: NewsFeedAggregator | None = None,
        min_items_for_direction: int = 2,
        sentiment_threshold: float = 0.35,
        critical_sources_for_veto: int = 2,
    ) -> None:
        super().__init__()
        self.aggregator = aggregator or NewsFeedAggregator()
        self.min_items_for_direction = min_items_for_direction
        self.sentiment_threshold = sentiment_threshold
        self.critical_sources_for_veto = critical_sources_for_veto
        self._now_override: datetime | None = None

    def set_clock_for_evaluation(self, now: datetime | None) -> None:
        """Allow deterministic timestamp evaluation in backtests and MetaController."""
        self._now_override = now

    def _evaluate(self, features: FeatureSnapshot) -> AgentVote:
        ts = self._now_override or datetime.now(timezone.utc)
        snap: NewsSnapshot = self.aggregator.snapshot_for_symbol(features.symbol, now=ts)

        # 1. Scheduled HIGH-impact macro blackout (FOMC, CPI, NFP)
        if snap.active_macro_blackout is not None:
            ev = snap.active_macro_blackout
            reason = f"MACRO_BLACKOUT: {ev.title} ({ev.impact}) scheduled {ev.scheduled_at.isoformat()}"
            return AgentVote(
                agent_name=self.name,
                direction=SignalDirection.NEUTRAL,
                confidence=0.95,
                calibrated_confidence=0.0,
                reason=reason,
                metadata={
                    "news_veto": True,
                    "veto_reason": reason,
                    "size_penalty": 0.0,
                    "sentiment_score": round(snap.sentiment_score, 4),
                    "item_count": snap.item_count,
                    "critical_risk_sources": snap.critical_risk_sources,
                },
            )

        # 2. Multi-source critical shock veto (2+ independent sources -> block new entries)
        if snap.critical_risk_sources >= self.critical_sources_for_veto:
            headlines = " | ".join(snap.critical_headlines[:2])
            reason = f"CRITICAL_NEWS_SHOCK ({snap.critical_risk_sources} sources): {headlines}"
            return AgentVote(
                agent_name=self.name,
                direction=SignalDirection.NEUTRAL,
                confidence=0.95,
                calibrated_confidence=0.0,
                reason=reason,
                metadata={
                    "news_veto": True,
                    "veto_reason": reason,
                    "size_penalty": 0.0,
                    "sentiment_score": round(snap.sentiment_score, 4),
                    "item_count": snap.item_count,
                    "critical_risk_sources": snap.critical_risk_sources,
                },
            )

        # 3. Single-source critical warning -> reduce size by 50% (fake-news guard)
        size_penalty = 0.5 if snap.critical_risk_sources == 1 else 1.0

        # 4. No recent news -> clean abstain
        if snap.item_count < self.min_items_for_direction:
            return AgentVote(
                agent_name=self.name,
                direction=SignalDirection.NEUTRAL,
                confidence=0.0,
                calibrated_confidence=0.0,
                reason=f"Insufficient recent news ({snap.item_count} items) -> abstain",
                metadata={
                    "news_veto": False,
                    "size_penalty": size_penalty,
                    "sentiment_score": round(snap.sentiment_score, 4),
                    "item_count": snap.item_count,
                    "critical_risk_sources": snap.critical_risk_sources,
                },
            )

        score = snap.sentiment_score
        if score >= self.sentiment_threshold and snap.critical_risk_sources == 0:
            conf = min(0.78, 0.45 + score * 0.35)
            return AgentVote(
                agent_name=self.name,
                direction=SignalDirection.LONG,
                confidence=round(conf, 4),
                calibrated_confidence=round(conf, 4),
                reason=f"Bullish news sentiment ({score:+.2f} across {snap.item_count} items)",
                metadata={
                    "news_veto": False,
                    "size_penalty": size_penalty,
                    "sentiment_score": round(score, 4),
                    "item_count": snap.item_count,
                    "critical_risk_sources": snap.critical_risk_sources,
                },
            )

        if score <= -self.sentiment_threshold:
            conf = min(0.78, 0.45 + abs(score) * 0.35)
            return AgentVote(
                agent_name=self.name,
                direction=SignalDirection.SHORT,
                confidence=round(conf, 4),
                calibrated_confidence=round(conf, 4),
                reason=f"Bearish news sentiment ({score:+.2f} across {snap.item_count} items)",
                metadata={
                    "news_veto": False,
                    "size_penalty": size_penalty,
                    "sentiment_score": round(score, 4),
                    "item_count": snap.item_count,
                    "critical_risk_sources": snap.critical_risk_sources,
                },
            )

        return AgentVote(
            agent_name=self.name,
            direction=SignalDirection.NEUTRAL,
            confidence=0.25,
            calibrated_confidence=0.0,
            reason=f"Neutral news sentiment ({score:+.2f} across {snap.item_count} items)",
            metadata={
                "news_veto": False,
                "size_penalty": size_penalty,
                "sentiment_score": round(score, 4),
                "item_count": snap.item_count,
                "critical_risk_sources": snap.critical_risk_sources,
            },
        )
