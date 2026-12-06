"""6. Regime classifier - trend / range / chaos, plus the chaos veto.

Combines ADX-style trendiness, realised-vol z-score and Bollinger-width
expansion into a discrete regime.  Regime is not itself a directional vote in
the usual sense: the agent returns a *bias* consistent with the trend when it
is trending, and abstains in ranges (letting the mean-reversion agent take the
wheel).  When it detects chaos it also emits a veto flag that the
meta-controller honours unconditionally.
"""

from __future__ import annotations

import numpy as np

from ..schemas import AgentSignal, Regime, RegimeAssessment
from .base import Agent, AgentContext, clip, squash, trend_vote


def classify(fs) -> RegimeAssessment:
    atr_pct = max(fs.get("atr_pct"), 1e-6)
    rv = fs.get("realized_vol_pct")
    vol_z = float(np.clip((rv - atr_pct) / max(atr_pct, 1e-6), -6, 6))

    trendiness = clip(
        0.55 * abs(squash(fs.get("ema_spread_atr"), 1.2))
        + 0.25 * abs(fs.get("macd_hist_norm")) / 2.0
        + 0.20 * abs(fs.get("donchian_pos") - 0.5) * 2.0,
        0,
        1,
    )
    width_expansion = fs.get("bb_width_pct") / max(atr_pct, 1e-6)

    if vol_z > 2.2 and width_expansion > 6.0 and trendiness < 0.35:
        reg = Regime.CHAOS
        conf = clip(0.5 + 0.25 * (vol_z - 2.2), 0, 1)
    elif trendiness > 0.42:
        reg = Regime.TREND_UP if fs.get("ema_spread_atr") > 0 else Regime.TREND_DOWN
        conf = clip(0.45 + 0.55 * trendiness, 0, 1)
    elif trendiness < 0.20:
        reg = Regime.RANGE
        conf = clip(0.40 + 0.5 * (0.20 - trendiness) * 5, 0, 1)
    else:
        reg = Regime.UNKNOWN
        conf = 0.35

    return RegimeAssessment(
        regime=reg,
        confidence=conf,
        vol_z=vol_z,
        trendiness=trendiness,
        as_of=fs.as_of,
        symbol=fs.symbol,
    )


class RegimeClassifierAgent(Agent):
    name = "regime_classifier"
    horizon = "5m-4h"
    min_bars = 60

    def __init__(self) -> None:
        self._last: dict[str, RegimeAssessment] = {}

    def assess(self, ctx: AgentContext) -> RegimeAssessment:
        ra = classify(ctx.features)
        self._last[ctx.symbol] = ra
        return ra

    def _signal(self, ctx: AgentContext) -> AgentSignal:
        ra = ctx.regime or self.assess(ctx)

        if ra.blocked:
            sig = self.veto(
                ctx,
                f"chaos regime (vol_z={ra.vol_z:.1f}, trendiness={ra.trendiness:.2f})",
                {"vol_z": ra.vol_z, "trendiness": ra.trendiness},
            )
            sig.meta["regime"] = 0.0
            return sig

        if ra.regime in (Regime.TREND_UP, Regime.TREND_DOWN):
            score, conf = trend_vote(ctx.features)
            sign = 1.0 if ra.regime == Regime.TREND_UP else -1.0
            # regime gives a prior; the trend vote refines the magnitude
            direction = clip(sign * (0.45 + 0.55 * abs(score)) if score * sign > -0.3 else sign * 0.25)
            confidence = clip(ra.confidence * (0.5 + 0.5 * abs(score)), 0, 1)
            return AgentSignal(
                agent=self.name,
                symbol=ctx.symbol,
                direction=direction,
                confidence=confidence,
                rationale=f"regime={ra.regime.value} trendiness={ra.trendiness:.2f} conf={ra.confidence:.2f}",
                features_used=["ema_spread_atr", "macd_hist_norm", "donchian_pos", "bb_width_pct"],
                meta={"trendiness": ra.trendiness, "vol_z": ra.vol_z, "regime": 1.0},
            )

        if ra.regime == Regime.RANGE:
            # in ranges the regime agent votes *against* directional extension
            don = ctx.features.get("donchian_pos")
            direction = clip(-(don - 0.5) * 1.6)
            return AgentSignal(
                agent=self.name,
                symbol=ctx.symbol,
                direction=direction,
                confidence=clip(ra.confidence * 0.75, 0, 1),
                rationale=f"regime=range fade edges (don={don:.2f})",
                features_used=["donchian_pos", "bb_width_pct"],
                meta={"trendiness": ra.trendiness, "regime": -1.0},
            )

        return self.abstain(ctx, f"regime unclear ({ra.regime.value})", 0.2)
