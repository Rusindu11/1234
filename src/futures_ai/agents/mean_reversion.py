"""4. Mean-reversion agent - Bollinger stretch, RSI extremes, VWAP distance.

Only fires inside a range regime: fades extensions away from VWAP when the
market is statistically stretched.  In a strong trend it stands down, because
fading a trend is how small accounts die.
"""

from __future__ import annotations

from ..schemas import AgentSignal, Regime
from .base import Agent, AgentContext, clip, mean_reversion_vote


class MeanReversionAgent(Agent):
    name = "mean_reversion"
    horizon = "5m"
    min_bars = 60

    def __init__(self, trend_flat_spread: float = 0.9) -> None:
        self.trend_flat_spread = trend_flat_spread

    def _signal(self, ctx: AgentContext) -> AgentSignal:
        fs = ctx.features
        if ctx.regime is not None and ctx.regime.regime in (Regime.TREND_UP, Regime.TREND_DOWN):
            if abs(ctx.regime.trendiness) > 0.55 or abs(ctx.mtf_trend) > 0.6:
                return self.abstain(ctx, "trending market: reversion disabled", 0.0)

        if abs(fs.get("ema_spread_atr")) > self.trend_flat_spread * 3:
            return self.abstain(ctx, "extended EMA separation: not a range", 0.0)

        score, conf = mean_reversion_vote(fs)

        # volatility regime scaling: reversion needs *stable* vol
        rv = fs.get("realized_vol_pct")
        atr_pct = max(fs.get("atr_pct"), 1e-6)
        if rv > 4 * atr_pct:
            conf *= 0.7

        # do not fade into a fresh book imbalance (someone knows something)
        imb = fs.get("ob_imbalance")
        if (score > 0 and imb < -0.5) or (score < 0 and imb > 0.5):
            conf *= 0.6

        if abs(score) < 0.18:
            return self.abstain(ctx, "no statistical stretch", conf * 0.3)

        return AgentSignal(
            agent=self.name,
            symbol=ctx.symbol,
            direction=clip(score),
            confidence=clip(conf, 0, 1),
            rationale=(
                f"bb_pos={fs.get('bb_pos'):.2f} rsi={fs.get('rsi_14'):.1f} "
                f"vwap_dev={fs.get('vwap_dev_pct'):.2f}%"
            ),
            features_used=["bb_pos", "rsi_14", "vwap_dev_pct", "bb_width_pct", "realized_vol_pct"],
            meta={"score": score},
        )
