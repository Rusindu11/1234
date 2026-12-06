"""Agent framework: a tiny ABC plus the shared helpers agents use.

Rules every agent must obey:

* consume a :class:`FeatureSet` and read-only context (regime, news, book);
* return exactly one :class:`AgentSignal` with ``direction``/``confidence``
  bounded to [-1, 1] and [0, 1];
* never size, never place orders, never touch exchange state;
* be deterministic for a given snapshot (no wall-clock, no randomness) so the
  same snapshot replayed in a backtest yields the same signal.
"""

from __future__ import annotations

import math
from abc import ABC, abstractmethod
from dataclasses import dataclass, field

from ..schemas import AgentSignal, FeatureSet, MarkPrice, OrderBookSnapshot, RegimeAssessment, SentimentScore


@dataclass
class AgentContext:
    features: FeatureSet
    orderbook: OrderBookSnapshot | None = None
    mark: MarkPrice | None = None
    sentiment: SentimentScore | None = None
    regime: RegimeAssessment | None = None
    mtf_trend: float = 0.0          # higher timeframe directional bias [-1, 1]
    atr: float = 0.0
    extras: dict[str, float] = field(default_factory=dict)

    @property
    def symbol(self) -> str:
        return self.features.symbol

    @property
    def close(self) -> float:
        return self.features.get("_close")


def squash(x: float, scale: float = 1.0) -> float:
    """Map an unbounded score to (-1, 1) with a tanh, preserving sign."""
    return math.tanh(x / max(scale, 1e-9))


def clip(x: float, lo: float = -1.0, hi: float = 1.0) -> float:
    return max(lo, min(hi, x))


class Agent(ABC):
    name: str = "base"
    horizon: str = "5m"
    #: minimum number of closed bars the agent needs before it can opine
    min_bars: int = 60

    @abstractmethod
    def _signal(self, ctx: AgentContext) -> AgentSignal: ...

    def evaluate(self, ctx: AgentContext) -> AgentSignal:
        if not ctx.features.ready:
            return self.abstain(ctx, "warmup: not enough closed bars")
        try:
            sig = self._signal(ctx)
        except Exception as exc:  # noqa: BLE001 - one bad agent must not stop the desk
            return self.abstain(ctx, f"error: {type(exc).__name__}: {exc}")
        # enforce contract
        sig.direction = clip(sig.direction)
        sig.confidence = max(0.0, min(1.0, sig.confidence))
        sig.agent = self.name
        sig.horizon = self.horizon
        sig.as_of = ctx.features.as_of
        return sig

    # ------------------------------------------------------------------ #
    def abstain(self, ctx: AgentContext, reason: str, confidence: float = 0.0) -> AgentSignal:
        return AgentSignal(
            agent=self.name,
            symbol=ctx.symbol,
            direction=0.0,
            confidence=confidence,
            horizon=self.horizon,
            rationale=reason,
            as_of=ctx.features.as_of,
        )

    def veto(self, ctx: AgentContext, reason: str, meta: dict[str, float] | None = None) -> AgentSignal:
        return AgentSignal(
            agent=self.name,
            symbol=ctx.symbol,
            direction=0.0,
            confidence=1.0,
            rationale=reason,
            veto=True,
            veto_reason=reason,
            meta=meta or {},
            as_of=ctx.features.as_of,
        )


# --------------------------------------------------------------------------- #
# Shared scoring helpers
# --------------------------------------------------------------------------- #
def trend_vote(fs: FeatureSet) -> tuple[float, float]:
    """Directional score in [-1,1] and confidence from trend features."""
    slope = fs.get("ema_slope_9_21") / 0.5
    spread = fs.get("ema_spread_atr")
    don = fs.get("donchian_pos")
    macd_h = fs.get("macd_hist_norm")
    score = (
        0.35 * squash(slope, 1.0)
        + 0.25 * squash(spread, 1.5)
        + 0.20 * squash((don - 0.5) * 2.0, 1.0)
        + 0.20 * squash(macd_h, 1.5)
    )
    strength = min(1.0, (abs(spread) * 0.6 + abs(macd_h) * 0.5) / 2.0)
    return clip(score), clip(0.25 + 0.75 * strength, 0, 1)


def mean_reversion_vote(fs: FeatureSet) -> tuple[float, float]:
    rsi_ = fs.get("rsi_14")
    bb = fs.get("bb_pos")
    vwap = fs.get("vwap_dev_pct")
    atr_pct = max(fs.get("atr_pct"), 1e-6)
    stretch = -squash((bb - 0.5) * 2.0, 1.0)
    rsi_pull = -squash((rsi_ - 50) / 15.0, 1.0)
    vwap_pull = -squash(vwap / (atr_pct * 1.2), 1.0)
    score = 0.35 * stretch + 0.30 * rsi_pull + 0.35 * vwap_pull
    extreme = max(abs(rsi_ - 50) / 30.0, abs(bb - 0.5) * 2.0)
    return clip(score), clip(0.15 + 0.85 * extreme, 0, 1)


def cost_bps(orderbook: OrderBookSnapshot | None, taker_fee_bps: float, slippage_bps: float) -> float:
    spread = orderbook.spread_bps if orderbook else 0.0
    return 2.0 * (taker_fee_bps + slippage_bps) + max(spread, 0.0)
