"""3. Scalping agent - micro momentum from book pressure, taker flow, volume.

Highest-frequency voter.  It is gated hard: it refuses to vote when the spread
is wide, when the last bar is tiny, or when micro momentum is inside the cost
envelope.  On a 5m bar this agent expresses "the next 1-2 bars" and the
meta-controller only lets it act when another voter agrees.
"""

from __future__ import annotations

from ..schemas import AgentSignal
from .base import Agent, AgentContext, clip, cost_bps, squash


class ScalpingAgent(Agent):
    name = "scalping"
    horizon = "1-2 bars"
    min_bars = 30

    def __init__(self, max_spread_bps: float = 12.0, min_cost_multiple: float = 1.35) -> None:
        self.max_spread_bps = max_spread_bps
        self.min_cost_multiple = min_cost_multiple

    def _signal(self, ctx: AgentContext) -> AgentSignal:
        fs, ob = ctx.features, ctx.orderbook
        if ob is not None and ob.spread_bps > self.max_spread_bps:
            return self.abstain(ctx, f"spread too wide {ob.spread_bps:.1f}bps", 0.0)

        imb = fs.get("ob_imbalance")
        tbr = fs.get("taker_buy_ratio")
        ret1 = fs.get("ret_1")
        volz = fs.get("volume_z")
        atr_pct = max(fs.get("atr_pct"), 1e-6)

        # Signed micro pressure components in [-1, 1]
        flow = clip(2.0 * (tbr - 0.5) * 2.0)          # 0.5 neutral, +-1 extremes
        book = clip(imb * 1.5)
        mom = squash(ret1 / (atr_pct * 0.35), 1.0)
        vol_boost = clip(volz / 2.0, -1, 1)

        score = 0.35 * flow + 0.30 * book + 0.25 * mom + 0.10 * vol_boost
        # scalps need volume confirmation
        conf = clip(0.20 + 0.45 * abs(score) + 0.25 * max(0.0, volz / 2.0), 0, 1)

        # expected move must clear round-trip cost by the configured multiple
        expected_bps = abs(ret1) * 100.0 * 0.35 + abs(imb) * 3.0
        rt = cost_bps(ob, 4.5, 1.5)
        if expected_bps < rt * self.min_cost_multiple:
            return self.abstain(
                ctx, f"edge {expected_bps:.1f}bps < cost floor {rt * self.min_cost_multiple:.1f}bps", 0.0
            )

        if abs(score) < 0.20:
            return self.abstain(ctx, "micro pressure flat", conf * 0.3)

        return AgentSignal(
            agent=self.name,
            symbol=ctx.symbol,
            direction=clip(score),
            confidence=conf,
            rationale=(
                f"flow={flow:+.2f} book={book:+.2f} mom={mom:+.2f} "
                f"volz={volz:+.2f} rt_cost={rt:.1f}bps"
            ),
            features_used=["ob_imbalance", "taker_buy_ratio", "ret_1", "volume_z", "spread_bps"],
            meta={"expected_bps": expected_bps, "rt_cost_bps": rt, "edge_ratio": expected_bps / max(rt, 1e-6)},
        )
