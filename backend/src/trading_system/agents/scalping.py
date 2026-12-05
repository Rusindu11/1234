"""Scalping Agent (1m/5m): microstructure order-book imbalance, aggTrade flow, and VPIN."""

from __future__ import annotations

from trading_system.agents.base import BaseAgent
from trading_system.data.features import FeatureSnapshot
from trading_system.domain.enums import SignalDirection
from trading_system.domain.models import AgentVote


class ScalpingAgent(BaseAgent):
    name = "scalping"

    def _evaluate(self, features: FeatureSnapshot) -> AgentVote:
        obi = features.order_book_imbalance
        flow = features.agg_trade_imbalance
        vpin = features.vpin
        ret1 = features.return_1

        # High VPIN + wide spread indicates toxic flow -> abstain
        if vpin > 0.85 and features.spread_bps > 10.0:
            return AgentVote(
                agent_name=self.name,
                direction=SignalDirection.NEUTRAL,
                confidence=0.1,
                calibrated_confidence=0.1,
                reason=f"Toxic order flow (VPIN={vpin:.2f}, spread={features.spread_bps:.1f}bps)",
                metadata={"obi": obi, "flow": flow, "vpin": vpin},
            )

        score = 0.45 * obi + 0.40 * flow + 0.15 * max(-1.0, min(1.0, ret1 * 150.0))

        if score >= 0.25:
            conf = min(0.92, 0.50 + abs(score) * 0.45)
            return AgentVote(
                agent_name=self.name,
                direction=SignalDirection.LONG,
                confidence=round(conf, 4),
                calibrated_confidence=round(conf, 4),
                reason=f"Bullish microstructure (OBI={obi:.2f}, flow={flow:.2f}, VPIN={vpin:.2f})",
                metadata={"obi": obi, "flow": flow, "vpin": vpin, "score": score},
            )

        if score <= -0.25:
            conf = min(0.92, 0.50 + abs(score) * 0.45)
            return AgentVote(
                agent_name=self.name,
                direction=SignalDirection.SHORT,
                confidence=round(conf, 4),
                calibrated_confidence=round(conf, 4),
                reason=f"Bearish microstructure (OBI={obi:.2f}, flow={flow:.2f}, VPIN={vpin:.2f})",
                metadata={"obi": obi, "flow": flow, "vpin": vpin, "score": score},
            )

        return AgentVote(
            agent_name=self.name,
            direction=SignalDirection.NEUTRAL,
            confidence=0.30,
            calibrated_confidence=0.30,
            reason=f"Balanced order flow (score={score:.2f})",
            metadata={"obi": obi, "flow": flow, "vpin": vpin, "score": score},
        )
