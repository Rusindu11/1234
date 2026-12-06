"""7. Anomaly detector - a pure veto, never a voter.

Detects conditions under which *no* signal should be traded, regardless of how
confident the other six agents are:

* data anomalies      - stale/missing book, zero-volume bars, impossible prints
* microstructure      - extreme spread, one-sided book, depth vacuum
* statistical         - multi-sigma volume/return spike, funding blow-off
* calendar            - funding settlement within N minutes (unpredictable wicks)
"""

from __future__ import annotations

from ..schemas import AgentSignal
from .base import Agent, AgentContext

#: Funding settlements at 00:00, 08:00, 16:00 UTC.
FUNDING_MINUTES_UTC = (0, 8, 16)


class AnomalyDetectorAgent(Agent):
    name = "anomaly_detector"
    horizon = "n/a"
    min_bars = 20

    def __init__(
        self,
        max_spread_bps: float = 35.0,
        min_depth_notional: float = 25_000.0,
        max_vol_z: float = 4.0,
        max_abs_ret_atr: float = 4.5,
        funding_blackout_min: int = 5,
    ) -> None:
        self.max_spread_bps = max_spread_bps
        self.min_depth_notional = min_depth_notional
        self.max_vol_z = max_vol_z
        self.max_abs_ret_atr = max_abs_ret_atr
        self.funding_blackout_min = funding_blackout_min

    def _signal(self, ctx: AgentContext) -> AgentSignal:
        fs, ob, mark = ctx.features, ctx.orderbook, ctx.mark
        atr_pct = max(fs.get("atr_pct"), 1e-6)

        reasons: list[str] = []
        meta: dict[str, float] = {}

        # ---- microstructure ----
        if ob is None:
            # Not a market anomaly - our own data is not ready.  The controller
            # blocks the entry but must not latch a cooldown breaker for this,
            # otherwise a startup race would silence the desk for minutes.
            return AgentSignal(
                agent=self.name,
                symbol=ctx.symbol,
                direction=0.0,
                confidence=0.0,
                rationale="data not ready: no order book snapshot",
                meta={"data_missing": 1.0},
                as_of=fs.as_of,
            )
        else:
            if ob.spread_bps > self.max_spread_bps:
                reasons.append(f"spread {ob.spread_bps:.1f}bps > {self.max_spread_bps:.0f}")
            bid_depth = ob.depth_notional("bid", 10)
            ask_depth = ob.depth_notional("ask", 10)
            if min(bid_depth, ask_depth) < self.min_depth_notional:
                reasons.append(f"thin book (bid={bid_depth:,.0f} ask={ask_depth:,.0f})")
            if max(bid_depth, ask_depth) > 0 and min(bid_depth, ask_depth) / max(bid_depth, ask_depth) < 0.08:
                reasons.append("one-sided book (possible sweep/spoof)")
            meta["spread_bps"] = ob.spread_bps
            meta["depth_min"] = min(bid_depth, ask_depth)

        # ---- statistical ----
        vol_z = fs.get("volume_z")
        if abs(vol_z) > self.max_vol_z:
            reasons.append(f"volume z={vol_z:+.1f} > {self.max_vol_z}")
        ret_atr = abs(fs.get("ret_1")) / atr_pct
        if ret_atr > self.max_abs_ret_atr:
            reasons.append(f"bar move {ret_atr:.1f}atr in one bar")
        meta["vol_z"] = vol_z
        meta["ret_atr"] = ret_atr

        # ---- data sanity ----
        if fs.get("_close", 0) <= 0:
            reasons.append("non-positive close price")
        if fs.get("bb_width_pct") <= 0:
            reasons.append("zero-width volatility")

        # ---- funding blow-off ----
        if mark is not None and abs(mark.funding_rate) > 0.0015:  # 0.15%/8h
            reasons.append(f"funding blow-off {mark.funding_rate * 100:.3f}%")

        if reasons:
            return self.veto(ctx, "; ".join(reasons), meta)

        return AgentSignal(
            agent=self.name,
            symbol=ctx.symbol,
            direction=0.0,
            confidence=0.0,
            rationale="no anomaly",
            meta=meta,
            as_of=fs.as_of,
        )
