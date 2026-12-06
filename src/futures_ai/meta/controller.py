"""4. Meta-controller.

Takes seven :class:`AgentSignal` objects and produces one :class:`MetaDecision`.
Nothing here can size a trade; the output is a *proposal* with a signed net
score, and the risk manager has final say.

Pipeline (order matters - every stage is recorded for the audit trail):

1. **Anomaly veto**    - anomaly_detector veto => block, no voting at all.
2. **Weighted consensus** - ``net = sum(w_i * dir_i * conf_i) / sum(w_i)`` over
   the six voters.  Agreement is ``|sum(sign_i * w_i)| / sum(w_i)``.
3. **Disagreement gate**  - if agreement collapses, hold.
4. **MTF veto**        - higher-timeframe trend opposes the net direction
   => penalise, and block if the opposition is strong.
5. **Regime gate**     - chaos blocks; range regime halves scalp weight.
6. **Cost filter (2x)** - expected edge must exceed 2x the modelled round-trip
   cost (fees + slippage + spread).  Kills low-edge trades before sizing.
7. **Blackout veto**   - news/macro windows block new entries.
8. **Circuit breakers** - vol spike, spread spike, stale quotes, funding
   settlement => block for a cooldown.
9. **Exposure gate**   - an opposing position in the same symbol => exit/hold.
"""

from __future__ import annotations

import logging
import math
import time
from dataclasses import dataclass, field

from ..agents import VOTING_ORDER
from ..config import EXEC, LIMITS, META, MetaConfig
from ..schemas import (
    AgentSignal,
    FeatureSet,
    MacroEvent,
    MarkPrice,
    MetaDecision,
    OrderBookSnapshot,
    Regime,
    RegimeAssessment,
    SentimentScore,
    TradeProposal,
    VetoRecord,
    now_ms,
)

log = logging.getLogger(__name__)


@dataclass
class MetaContext:
    """Everything the controller may consult besides the agent signals."""

    features: FeatureSet
    orderbook: OrderBookSnapshot | None = None
    mark: MarkPrice | None = None
    sentiment: SentimentScore | None = None
    regime: RegimeAssessment | None = None
    mtf_trend: float = 0.0
    macro_events: list[MacroEvent] = field(default_factory=list)
    open_side: str | None = None          # existing position side on this symbol
    now: int = field(default_factory=now_ms)


class CircuitBreakers:
    """Per-symbol breaker with cooldown.

    A breaker that trips stays latched for ``cooldown`` seconds even if the
    triggering condition disappears, so we never re-enter into the same
    instability.
    """

    def __init__(self, cfg: MetaConfig = META) -> None:
        self.cfg = cfg
        self._until: dict[str, int] = {}
        self._reason: dict[str, str] = {}
        self.trips = 0

    def tripped(self, symbol: str, now: int | None = None) -> tuple[bool, str]:
        now = now or now_ms()
        until = self._until.get(symbol, 0)
        if now < until:
            return True, self._reason.get(symbol, "breaker active")
        return False, ""

    def trip(self, symbol: str, reason: str, now: int | None = None, cooldown_s: int | None = None) -> None:
        now = now or now_ms()
        cd = self.cfg.circuit_breaker_cooldown_s if cooldown_s is None else cooldown_s
        self._until[symbol] = now + cd * 1000
        self._reason[symbol] = reason
        self.trips += 1
        log.warning("circuit breaker %s: %s (cooldown %ss)", symbol, reason, cd)

    def state(self) -> dict[str, dict]:
        now = now_ms()
        return {
            s: {"remaining_s": max(0, (t - now) // 1000), "reason": self._reason.get(s, "")}
            for s, t in self._until.items()
            if t > now
        }


class MetaController:
    def __init__(self, cfg: MetaConfig = META, breakers: CircuitBreakers | None = None) -> None:
        self.cfg = cfg
        self.breakers = breakers or CircuitBreakers(cfg)

    # ------------------------------------------------------------------ #
    # Public API
    # ------------------------------------------------------------------ #
    def decide(self, signals: list[AgentSignal], ctx: MetaContext) -> MetaDecision:
        d = MetaDecision(symbol=ctx.features.symbol, action="hold", regime=ctx.regime, as_of=ctx.now)
        d.signals = list(signals)
        by_name = {s.agent: s for s in signals}
        sym = ctx.features.symbol

        def block(code: str, detail: str, severity: str = "block") -> MetaDecision:
            d.vetoes.append(VetoRecord(code=code, detail=detail, severity=severity))  # type: ignore[arg-type]
            d.action = "block"
            d.explain.append(f"BLOCK[{code}] {detail}")
            return d

        # 8a. breaker latch first - cheap and absolute
        trip, reason = self.breakers.tripped(sym, ctx.now)
        if trip:
            return block("circuit_breaker", reason)

        # 1. anomaly veto
        anomaly = by_name.get("anomaly_detector")
        if anomaly is not None and anomaly.meta.get("data_missing"):
            d.action = "block"
            d.explain.append("data not ready: order book missing")
            return d
        if anomaly is not None and anomaly.veto:
            self.breakers.trip(sym, f"anomaly: {anomaly.veto_reason}", ctx.now)
            return block("anomaly", anomaly.veto_reason)

        # 2. weighted consensus over voters
        contribs: dict[str, float] = {}
        weights: dict[str, float] = {}
        for name in VOTING_ORDER:
            sig = by_name.get(name)
            if sig is None or sig.veto:
                continue
            w = self.cfg.weights.get(name, 0.0)
            if w <= 0:
                continue
            weights[name] = w
            contribs[name] = w * sig.direction * sig.confidence

        # Effective weight = desk weight of the agents that actually took a
        # position.  A silent agent must not dilute consensus to zero (that
        # would make the desk trade only when all seven agree, which never
        # happens), but *participation* is gated explicitly below.
        voters = [n for n in weights if by_name[n].direction != 0.0 and by_name[n].confidence > 0.0]
        eff_w = sum(weights[n] for n in voters)
        total_w = sum(weights.values())
        if total_w <= 0:
            return block("no_voters", "no usable agent signals", "warn")
        d.explain.append(f"participants={len(voters)}/{len(weights)} effective_weight={eff_w:.3f}")
        if len(voters) < self.cfg.min_voters or eff_w < self.cfg.min_effective_weight:
            d.action = "hold"
            d.hold_code = "participation"
            d.explain.append(
                f"insufficient participation (voters {len(voters)}<{self.cfg.min_voters} "
                f"or weight {eff_w:.2f}<{self.cfg.min_effective_weight})"
            )
            return d

        # Confidence-weighted consensus: net is the conviction-weighted mean
        # direction of the agents that voted.
        net = sum(contribs.values()) / max(eff_w, 1e-9)
        # Conviction amplifies or shrinks the signed consensus.  Directional
        # *agreement* must not be used as a multiplier here: at |mean| = 0.3 with
        # half the voters slightly positive and half slightly negative the
        # mean is right but the agreement is ~0.7, and scaling would erase a
        # legitimate edge.  Agreement is a separate quality gate below.
        net *= self._conviction(by_name, voters, net)
        d.agreement = self._agreement(by_name, weights)
        d.explain.append(f"net={net:+.3f} agreement={d.agreement:.2f} voters={len(weights)}")

        # 4. MTF veto / penalty
        if self.cfg.mtf_veto_enabled and ctx.mtf_trend != 0.0 and net != 0.0:
            opposes = (ctx.mtf_trend > 0) != (net > 0)
            if opposes:
                align = min(1.0, abs(ctx.mtf_trend))
                if align >= 0.6 and abs(net) < 0.6:
                    return block("mtf_veto", f"HTF trend {ctx.mtf_trend:+.2f} opposes net {net:+.3f}")
                net *= 1.0 - self.cfg.mtf_veto_penalty * align
                d.explain.append(f"mtf penalty -> net={net:+.3f}")

        # 5. regime gate
        if ctx.regime is not None:
            if ctx.regime.regime == Regime.CHAOS:
                self.breakers.trip(sym, "chaos regime", ctx.now)
                return block("regime_chaos", "chaos regime blocks all entries")
            if ctx.regime.regime == Regime.RANGE:
                # scalps fade in ranges; scale their contribution down (recompute)
                if "scalping" in contribs:
                    contribs["scalping"] *= 0.5
                    net = sum(contribs.values()) / max(eff_w, 1e-9) * self._conviction(by_name, voters, net)
                    d.explain.append(f"range regime: scalp weight halved -> net={net:+.3f}")

        # 3. thresholds
        if abs(net) < self.cfg.min_net_score:
            d.action = "hold"
            d.hold_code = "net_threshold"
            d.explain.append(f"|net| {abs(net):.3f} < min {self.cfg.min_net_score}")
            return d
        if d.agreement < (1.0 - self.cfg.max_disagreement):
            d.action = "hold"
            d.hold_code = "disagreement"
            d.explain.append(f"disagreement too high (agreement {d.agreement:.2f})")
            return d

        side = "LONG" if net > 0 else "SHORT"

        # 9. opposing open position
        if ctx.open_side is not None and ctx.open_side != side:
            d.action = "exit"
            d.explain.append(f"net flipped against open {ctx.open_side} position")
            return d

        # 6a. liquidity gate: never trade into an illiquid book even if the
        # bracket expectancy model says the numbers work
        if ctx.orderbook is not None and ctx.orderbook.spread_bps > self.cfg.max_spread_bps:
            d.action = "hold"
            d.hold_code = "spread"
            d.vetoes.append(
                VetoRecord(code="spread", detail=f"spread {ctx.orderbook.spread_bps:.1f}bps > {self.cfg.max_spread_bps}", severity="warn")
            )
            d.explain.append(d.vetoes[-1].detail)
            return d

        # 6. cost filter
        est_cost = self._round_trip_bps(ctx.orderbook)
        expected = self._expected_edge_bps(net, ctx)
        if expected < est_cost * self.cfg.cost_multiplier:
            d.action = "hold"
            d.hold_code = "cost_filter"
            d.vetoes.append(
                VetoRecord(
                    code="cost_filter",
                    detail=f"edge {expected:.1f}bps < {self.cfg.cost_multiplier:.1f}x cost {est_cost:.1f}bps",
                    severity="warn",
                )
            )
            d.explain.append(d.vetoes[-1].detail)
            return d
        if expected < self.cfg.min_expected_edge_bps:
            d.action = "hold"
            d.hold_code = "edge_floor"
            d.explain.append(f"edge {expected:.1f}bps < floor {self.cfg.min_expected_edge_bps:.1f}bps")
            return d

        # 7. blackout veto
        in_blackout, why = self._blackout(ctx)
        if in_blackout:
            return block("news_blackout", why)

        # 8b. remaining breakers: vol / spread / staleness / funding
        broke, why = self._breaker_checks(ctx)
        if broke:
            self.breakers.trip(sym, why, ctx.now)
            return block("circuit_breaker", why)

        # -------- proposal -------- #
        atr = max(ctx.features.get("_atr"), 1e-9)
        sign = 1.0 if net > 0 else -1.0
        close = ctx.features.get("_close")
        stop_hint = close - sign * atr * LIMITS.stop_loss_atr_mult
        tp_hint = close + sign * atr * LIMITS.stop_loss_atr_mult * LIMITS.take_profit_r
        proposal = TradeProposal(
            symbol=sym,
            side=side,  # type: ignore[arg-type]
            net_score=net,
            agreement=d.agreement,
            expected_edge_bps=expected,
            est_round_trip_bps=est_cost,
            contribs={k: round(v, 4) for k, v in contribs.items()},
            rationale="; ".join(d.explain[-3:]),
            as_of=ctx.now,
            stop_hint=stop_hint,
            take_profit_hint=tp_hint,
        )
        d.proposal = proposal
        d.action = "enter"
        d.explain.append(f"ENTER {side} net={net:+.3f} edge={expected:.1f}bps cost={est_cost:.1f}bps")
        return d

    # ------------------------------------------------------------------ #
    # Helpers
    # ------------------------------------------------------------------ #
    def _conviction(self, by_name: dict[str, AgentSignal], voters: list[str], net: float) -> float:
        """Multiplier in [0.6, 1.25] from *directional agreement weighted by size*.

        ``agree = sum(w * dir_i) / sum(w)`` uses the *raw* directions, so a large
        counter-vote cancels a weak majority.  The multiplier is convex in
        agreement: full agreement adds 25 %, complete conflict keeps 60 % of
        the net (which is already small in that case).
        """
        if not voters or net == 0.0:
            return 1.0
        sign = 1.0 if net > 0 else -1.0
        wsum = sum(self.cfg.weights.get(n, 0.0) for n in voters)
        if wsum <= 0:
            return 1.0
        agree = sum(self.cfg.weights.get(n, 0.0) * (1.0 if by_name[n].direction * sign > 0 else -1.0) for n in voters) / wsum
        return 0.6 + 0.65 * (agree + 1.0) / 2.0

    def _agreement(self, by_name: dict[str, AgentSignal], weights: dict[str, float]) -> float:
        signed_w = 0.0
        tot = 0.0
        for name, w in weights.items():
            s = by_name[name]
            if s.direction == 0.0:
                continue
            signed_w += w * (1.0 if s.direction > 0 else -1.0)
            tot += w
        return abs(signed_w) / tot if tot > 0 else 0.0

    def _round_trip_bps(self, ob: OrderBookSnapshot | None) -> float:
        """Full round-trip cost: 2 fees + 2 slippages + the spread you cross.

        The spread is paid **once** (enter at ask, exit at bid) and is counted in
        full rather than half, because a stop-out crosses the spread against us
        at the worst moment.
        """
        spread = ob.spread_bps if ob else 5.0
        return 2.0 * (EXEC.taker_fee_bps + EXEC.slippage_bps) + spread

    def _expected_edge_bps(self, net: float, ctx: MetaContext) -> float:
        """Expected value of the *bracketed* trade, in bps.

        A proposal is only actionable if it is a bracket: stop at
        ``stop_loss_atr_mult`` x ATR and first target at ``take_profit_r`` R.
        For such a trade the expectancy per unit of risk is:

            EV = (1 + R) * p - 1          (in R units, R = take_profit_r)

        where ``p`` is the win probability.  We estimate ``p`` conservatively
        from the consensus strength - a full-conviction consensus is credited
        with a 60 % hit-rate, a threshold consensus with ~44 % - and then
        convert R to bps using the ATR stop distance.  Using a bracket EV
        (rather than a single-bar excursion) is what makes the 2x cost filter
        meaningful: costs are compared against what the trade can actually
        earn over its lifetime.
        """
        atr_pct = max(ctx.features.get("atr_pct"), 1e-6)
        r_bps = atr_pct * LIMITS.stop_loss_atr_mult * 100.0     # 1R in bps
        p = min(0.60, max(0.40, 0.38 + 0.22 * abs(net)))       # win probability
        ev_r = (1.0 + LIMITS.take_profit_r) * p - 1.0
        return max(0.0, ev_r * r_bps)

    def _blackout(self, ctx: MetaContext) -> tuple[bool, str]:
        for ev in ctx.macro_events:
            if ev.impact != "high":
                continue
            delta_ms = ev.at - ctx.now          # >0 => event is in the future
            if -self.cfg.news_blackout_after_s * 1000 <= delta_ms <= self.cfg.news_blackout_before_s * 1000:
                return True, f"macro blackout: {ev.name} at {ev.at} (delta {delta_ms // 60000:+d}m)"
        return False, ""

    def _breaker_checks(self, ctx: MetaContext) -> tuple[bool, str]:
        ob = ctx.orderbook
        if ob is None:
            return False, ""
        if ob.spread_bps > self.cfg.circuit_breaker_spread_bps:
            return True, f"spread spike {ob.spread_bps:.1f}bps"
        age = ctx.now - ob.ts if ob.ts else 0
        if age > self.cfg.stale_quote_ms:
            return True, f"stale quote ({age}ms)"
        rv = ctx.features.get("realized_vol_pct")
        atr_pct = max(ctx.features.get("atr_pct"), 1e-6)
        if rv > 0 and (rv - atr_pct) / atr_pct > self.cfg.circuit_breaker_vol_z:
            return True, f"vol spike z={(rv - atr_pct) / atr_pct:.1f}"
        # funding settlement window (00/08/16 UTC)
        ts_s = ctx.now // 1000
        mins_utc = (ts_s // 60) % (24 * 60)
        for h in (0, 8, 16):
            if abs(mins_utc - h * 60) < 3:
                return True, "funding settlement window"
        return False, ""

    # ------------------------------------------------------------------ #
    def status(self) -> dict:
        return {"breakers": self.breakers.state(), "trips": self.breakers.trips, "config": {
            "min_net_score": self.cfg.min_net_score,
            "cost_multiplier": self.cfg.cost_multiplier,
            "max_disagreement": self.cfg.max_disagreement,
        }}
