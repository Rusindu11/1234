"""Trend Agent (1h/15m): evaluates directional trend strength via EMA slope, HTF alignment, and ADX."""

from __future__ import annotations

from trading_system.agents.base import BaseAgent
from trading_system.data.features import FeatureSnapshot
from trading_system.domain.enums import SignalDirection
from trading_system.domain.models import AgentVote


class TrendAgent(BaseAgent):
    name = "trend"

    def _evaluate(self, features: FeatureSnapshot) -> AgentVote:
        slope = features.ema_trend_slope
        htf = features.htf_trend_dir
        adx = features.adx

        if adx < 18.0:
            return AgentVote(
                agent_name=self.name,
                direction=SignalDirection.NEUTRAL,
                confidence=0.25,
                calibrated_confidence=0.25,
                reason=f"Weak trend strength (ADX={adx:.1f} < 18)",
                metadata={"adx": adx, "htf_trend_dir": htf},
            )

        if slope > 0.0008 and htf > 0.15:
            # Zero-lag rollover guard: do not fire LONG when price is actively breaking down below fast EMA
            if (features.close < features.ema_fast and features.return_1 < 0.0) or features.return_1 <= -0.0025:
                return AgentVote(
                    agent_name=self.name,
                    direction=SignalDirection.NEUTRAL,
                    confidence=0.30,
                    calibrated_confidence=0.30,
                    reason=f"Bullish EMA lagging price rollover (close={features.close:.2f}, ema_fast={features.ema_fast:.2f}, ret1={features.return_1:.4f})",
                    metadata={"adx": adx, "slope": slope, "htf_trend_dir": htf},
                )
            raw_conf = min(0.95, 0.50 + min(0.25, (adx - 18.0) / 100.0) + min(0.20, abs(htf) * 0.25))
            return AgentVote(
                agent_name=self.name,
                direction=SignalDirection.LONG,
                confidence=round(raw_conf, 4),
                calibrated_confidence=round(raw_conf, 4),
                reason=f"Bullish macro trend (EMA slope={slope:.4f}, HTF={htf:.2f}, ADX={adx:.1f})",
                metadata={"adx": adx, "slope": slope, "htf_trend_dir": htf},
            )

        if slope < -0.0008 and htf < -0.15:
            # Zero-lag bounce guard: do not fire SHORT when price is actively rebounding above fast EMA
            if (features.close > features.ema_fast and features.return_1 > 0.0) or features.return_1 >= 0.0025:
                return AgentVote(
                    agent_name=self.name,
                    direction=SignalDirection.NEUTRAL,
                    confidence=0.30,
                    calibrated_confidence=0.30,
                    reason=f"Bearish EMA lagging price bounce (close={features.close:.2f}, ema_fast={features.ema_fast:.2f}, ret1={features.return_1:.4f})",
                    metadata={"adx": adx, "slope": slope, "htf_trend_dir": htf},
                )
            raw_conf = min(0.95, 0.50 + min(0.25, (adx - 18.0) / 100.0) + min(0.20, abs(htf) * 0.25))
            return AgentVote(
                agent_name=self.name,
                direction=SignalDirection.SHORT,
                confidence=round(raw_conf, 4),
                calibrated_confidence=round(raw_conf, 4),
                reason=f"Bearish macro trend (EMA slope={slope:.4f}, HTF={htf:.2f}, ADX={adx:.1f})",
                metadata={"adx": adx, "slope": slope, "htf_trend_dir": htf},
            )

        return AgentVote(
            agent_name=self.name,
            direction=SignalDirection.NEUTRAL,
            confidence=0.35,
            calibrated_confidence=0.35,
            reason=f"Mixed trend signals (slope={slope:.4f}, HTF={htf:.2f})",
            metadata={"adx": adx, "slope": slope, "htf_trend_dir": htf},
        )
