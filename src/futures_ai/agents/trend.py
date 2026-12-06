"""1. Trend agent - EMA structure, MACD, Donchian breakout, MTF alignment.

Deliberately slow and stubborn: it is the anchor vote that keeps the desk from
over-trading chop.  It abstains when the trend is not measurable.
"""

from __future__ import annotations

from ..schemas import AgentSignal
from .base import Agent, AgentContext, clip, squash, trend_vote


class TrendAgent(Agent):
    name = "trend"
    horizon = "5m"
    min_bars = 60

    def _signal(self, ctx: AgentContext) -> AgentSignal:
        fs = ctx.features
        score, conf = trend_vote(fs)

        # MTF alignment: only *strengthen* when higher timeframe agrees,
        # *weaken* (not flip) when it disagrees.
        if ctx.mtf_trend != 0.0 and score != 0.0:
            agree = 1.0 if (ctx.mtf_trend > 0) == (score > 0) else 0.0
            align = min(1.0, abs(ctx.mtf_trend))
            if agree:
                score *= 1.0 + 0.35 * align
                conf = min(1.0, conf + 0.15 * align)
            else:
                score *= 1.0 - 0.40 * align
                conf = max(0.0, conf - 0.25 * align)

        # structure filter: above/below EMA21 with expanding bodies
        ema21 = fs.get("_ema21")
        if ema21 > 0:
            above = fs.get("_close") > ema21
            if (score > 0 and not above) or (score < 0 and above):
                conf *= 0.65

        # breakout confirmation via Donchian position at the extreme
        don = fs.get("donchian_pos")
        if (score > 0 and don > 0.85) or (score < 0 and don < 0.15):
            conf = min(1.0, conf + 0.10)

        if abs(score) < 0.12:
            return self.abstain(ctx, "no measurable trend (flat EMAs)", conf * 0.4)

        return AgentSignal(
            agent=self.name,
            symbol=ctx.symbol,
            direction=clip(score),
            confidence=clip(conf, 0, 1),
            rationale=(
                f"ema_spread={fs.get('ema_spread_atr'):.2f}atr "
                f"macd_hist={fs.get('macd_hist_norm'):.2f} "
                f"don={fs.get('donchian_pos'):.2f} mtf={ctx.mtf_trend:+.2f}"
            ),
            features_used=["ema_spread_atr", "ema_slope_9_21", "macd_hist_norm", "donchian_pos"],
            meta={"score": score, "squash": squash(score)},
        )
