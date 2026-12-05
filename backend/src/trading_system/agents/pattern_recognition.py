"""Pattern Recognition Agent: strictly causal candlestick & market-structure pattern detector (Engulfing, Pin Bar, Donchian Breakout, BB Squeeze Release, Swing Structure)."""

from __future__ import annotations

from trading_system.agents.base import BaseAgent
from trading_system.data.features import FeatureSnapshot
from trading_system.domain.enums import SignalDirection
from trading_system.domain.models import AgentVote


class PatternRecognitionAgent(BaseAgent):
    """Detects volume-confirmed price-action & market-structure patterns from closed candles."""

    name = "pattern_recognition"

    def _evaluate(self, features: FeatureSnapshot) -> AgentVote:
        engulf = features.engulfing_signal
        pinbar = features.pinbar_signal
        breakout = features.breakout_signal
        squeeze = features.squeeze_release_signal
        swing = features.swing_structure_signal
        vol_ratio = features.volume_ratio

        detected: list[str] = []
        score = 0.0

        if engulf != 0.0:
            w = 0.38 if vol_ratio >= 1.15 else 0.28
            score += w * engulf
            detected.append("BULL_ENGULFING" if engulf > 0 else "BEAR_ENGULFING")

        if pinbar != 0.0:
            w = 0.30 if vol_ratio >= 1.10 else 0.22
            score += w * pinbar
            detected.append("BULL_PINBAR" if pinbar > 0 else "BEAR_PINBAR")

        if breakout != 0.0:
            w = 0.42 if vol_ratio >= 1.25 else 0.26
            score += w * breakout
            detected.append("DONCHIAN_UP_BREAKOUT" if breakout > 0 else "DONCHIAN_DOWN_BREAKOUT")

        if squeeze != 0.0:
            score += 0.32 * squeeze
            detected.append("BB_SQUEEZE_UP" if squeeze > 0 else "BB_SQUEEZE_DOWN")

        if swing != 0.0:
            score += 0.20 * swing
            detected.append("HH_HL_STRUCTURE" if swing > 0 else "LH_LL_STRUCTURE")

        if score >= 0.35:
            conf = min(0.88, 0.48 + min(0.40, score * 0.45))
            return AgentVote(
                agent_name=self.name,
                direction=SignalDirection.LONG,
                confidence=round(conf, 4),
                calibrated_confidence=round(conf, 4),
                reason=f"Bullish patterns ({', '.join(detected)}; vol={vol_ratio:.2f}x)",
                metadata={"patterns": detected, "pattern_score": round(score, 4), "volume_ratio": round(vol_ratio, 2)},
            )

        if score <= -0.35:
            conf = min(0.88, 0.48 + min(0.40, abs(score) * 0.45))
            return AgentVote(
                agent_name=self.name,
                direction=SignalDirection.SHORT,
                confidence=round(conf, 4),
                calibrated_confidence=round(conf, 4),
                reason=f"Bearish patterns ({', '.join(detected)}; vol={vol_ratio:.2f}x)",
                metadata={"patterns": detected, "pattern_score": round(score, 4), "volume_ratio": round(vol_ratio, 2)},
            )

        return AgentVote(
            agent_name=self.name,
            direction=SignalDirection.NEUTRAL,
            confidence=0.20,
            calibrated_confidence=0.0,
            reason=f"No decisive price-action pattern ({', '.join(detected) if detected else 'none'})",
            metadata={"patterns": detected, "pattern_score": round(score, 4), "volume_ratio": round(vol_ratio, 2)},
        )
