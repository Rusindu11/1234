"""Mean-Reversion Agent: funding rate z-score, open interest delta, long/short ratio, and Bollinger stretch."""

from __future__ import annotations

from trading_system.agents.base import BaseAgent
from trading_system.data.features import FeatureSnapshot
from trading_system.domain.enums import SignalDirection
from trading_system.domain.models import AgentVote


class MeanReversionAgent(BaseAgent):
    name = "mean_reversion"

    def _evaluate(self, features: FeatureSnapshot) -> AgentVote:
        fz = features.funding_zscore
        oi_d = features.oi_delta_pct
        ls = features.long_short_ratio
        bbz = features.bb_zscore
        basis = features.basis_bps

        # Crowded longs (high positive funding, stretched price, heavy L/S ratio, high contango basis) -> fade SHORT
        short_pressure = (
            (1.0 if fz > 1.5 else 0.0) * 0.30
            + (1.0 if bbz > 1.8 else 0.0) * 0.25
            + (1.0 if ls > 1.35 else 0.0) * 0.20
            + (1.0 if oi_d > 3.0 else 0.0) * 0.10
            + (1.0 if basis > 25.0 else 0.0) * 0.15
        )
        # Crowded shorts (very negative funding, oversold BB, low L/S ratio, deep backwardation basis) -> fade LONG
        long_pressure = (
            (1.0 if fz < -1.5 else 0.0) * 0.30
            + (1.0 if bbz < -1.8 else 0.0) * 0.25
            + (1.0 if ls < 0.75 else 0.0) * 0.20
            + (1.0 if oi_d > 3.0 else 0.0) * 0.10
            + (1.0 if basis < -25.0 else 0.0) * 0.15
        )

        if short_pressure >= 0.55:
            conf = min(0.90, 0.45 + short_pressure * 0.45)
            return AgentVote(
                agent_name=self.name,
                direction=SignalDirection.SHORT,
                confidence=round(conf, 4),
                calibrated_confidence=round(conf, 4),
                reason=f"Crowded longs fade (funding_z={fz:.2f}, BB_z={bbz:.2f}, L/S={ls:.2f}, OI_d={oi_d:.1f}%, basis={basis:+.1f}bps)",
                metadata={"funding_zscore": fz, "bb_zscore": bbz, "ls_ratio": ls, "oi_delta_pct": oi_d, "basis_bps": basis},
            )

        if long_pressure >= 0.55:
            conf = min(0.90, 0.45 + long_pressure * 0.45)
            return AgentVote(
                agent_name=self.name,
                direction=SignalDirection.LONG,
                confidence=round(conf, 4),
                calibrated_confidence=round(conf, 4),
                reason=f"Crowded shorts fade (funding_z={fz:.2f}, BB_z={bbz:.2f}, L/S={ls:.2f}, OI_d={oi_d:.1f}%, basis={basis:+.1f}bps)",
                metadata={"funding_zscore": fz, "bb_zscore": bbz, "ls_ratio": ls, "oi_delta_pct": oi_d, "basis_bps": basis},
            )

        return AgentVote(
            agent_name=self.name,
            direction=SignalDirection.NEUTRAL,
            confidence=0.25,
            calibrated_confidence=0.25,
            reason=f"No positioning extreme (funding_z={fz:.2f}, BB_z={bbz:.2f})",
            metadata={"funding_zscore": fz, "bb_zscore": bbz, "ls_ratio": ls, "oi_delta_pct": oi_d},
        )
