"""Base AI Agent interface with fail-safe NEUTRAL voting and confidence calibration."""

from __future__ import annotations

import math
from abc import ABC, abstractmethod

from trading_system.backtest.labeling import ConfidenceCalibrator
from trading_system.data.features import FeatureSnapshot
from trading_system.domain.enums import SignalDirection
from trading_system.domain.models import AgentVote
from trading_system.logging_setup import get_logger

logger = get_logger(__name__)


class BaseAgent(ABC):
    """Fail-safe agent base: any exception or NaN/bad input yields a NEUTRAL vote."""

    name: str = "base"

    def __init__(self, calibrator: ConfidenceCalibrator | None = None) -> None:
        self.calibrator = calibrator or ConfidenceCalibrator()

    @staticmethod
    def _has_bad_inputs(features: FeatureSnapshot) -> bool:
        check_vals = [
            features.close,
            features.atr,
            features.rsi,
            features.adx,
            features.ema_trend_slope,
            features.spread_bps,
        ]
        if any(math.isnan(v) or math.isinf(v) for v in check_vals):
            return True
        if features.close <= 0 or features.atr < 0:
            return True
        return False

    def vote(self, features: FeatureSnapshot) -> AgentVote:
        """Safe wrapper that guarantees a valid AgentVote even on exceptions or corrupt inputs."""
        try:
            if self._has_bad_inputs(features):
                return AgentVote(
                    agent_name=self.name,
                    direction=SignalDirection.NEUTRAL,
                    confidence=0.0,
                    calibrated_confidence=0.0,
                    reason="Bad/NaN input features -> fail-safe NEUTRAL",
                    failed=True,
                )
            raw_vote = self._evaluate(features)
            cal = self.calibrator.calibrate(raw_vote.confidence) if raw_vote.direction != SignalDirection.NEUTRAL else 0.0
            return raw_vote.model_copy(update={"calibrated_confidence": round(cal, 4)})
        except Exception as exc:
            logger.error("agent_evaluation_failed", agent=self.name, error=str(exc))
            return AgentVote(
                agent_name=self.name,
                direction=SignalDirection.NEUTRAL,
                confidence=0.0,
                calibrated_confidence=0.0,
                reason=f"Agent exception ({type(exc).__name__}) -> fail-safe NEUTRAL",
                failed=True,
            )

    @abstractmethod
    def _evaluate(self, features: FeatureSnapshot) -> AgentVote:
        """Produce raw direction, confidence, and human-readable reason."""
