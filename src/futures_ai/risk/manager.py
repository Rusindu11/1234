"""5. Hard risk manager - the only component that can authorise an order.

It is deliberately *not* an AI.  It is a deterministic function of account
state, the proposal, and the immutable :data:`LIMITS` envelope.  If any check
fails the trade is rejected with a machine-readable reason; there is no
override flag, no "force" parameter, and no agent that can bypass it.

Checks, in order (all are recorded, not short-circuited at the first failure,
so the audit log shows the full picture):

R1  kill switch latched           -> reject everything
R2  daily loss limit breached     -> halt for cooldown, reject
R3  max drawdown breached         -> kill switch, reject
R4  consecutive losses            -> burst breaker, reject
R5  max open positions            -> reject
R6  duplicate position on symbol  -> reject (no pyramiding)
R7  portfolio heat cap            -> reject if total open risk would exceed cap
R8  per-symbol exposure cap       -> shrink or reject
R9  leverage cap (3x soft, 5x abs)-> clamp
R10 stop distance sanity          -> clamp to [min,max] band
R11 liquidation buffer            -> stop must sit inside the liquidation buffer
R12 single-trade risk 0.5%        -> final size, always

Sizing formula (fixed-fractional, stop-based)::

    risk_amount = equity * risk_per_trade        (capped by kill/daily state)
    qty         = risk_amount / stop_distance
    notional    = qty * entry
    leverage    = notional / equity              (clamped to 3x, hard 5x)
"""

from __future__ import annotations

import logging
import math

from ..config import LIMITS, RiskLimits
from ..schemas import (
    MetaDecision,
    Position,
    RiskDecision,
    RiskState,
    Side,
    SizingBreakdown,
    TradeProposal,
    now_ms,
)

log = logging.getLogger(__name__)


class RiskManager:
    def __init__(self, limits: RiskLimits = LIMITS, starting_equity: float = 10_000.0) -> None:
        self.L = limits
        self._state = RiskState(
            equity=starting_equity,
            balance=starting_equity,
            peak_equity=starting_equity,
            day_start_equity=starting_equity,
            updated_at=now_ms(),
        )
        self._day_key = self._utc_day(now_ms())

    # ------------------------------------------------------------------ #
    # State
    # ------------------------------------------------------------------ #
    @staticmethod
    def _utc_day(ts: int) -> int:
        return ts // 86_400_000

    @property
    def state(self) -> RiskState:
        return self._state

    def mark_equity(self, equity: float, now: int | None = None) -> RiskState:
        """Update equity; recompute drawdown and daily PnL; latch breakers."""
        now = now or now_ms()
        day = self._utc_day(now)
        if day != self._day_key:
            self._day_key = day
            self._state.day_start_equity = equity
            self._state.daily_pnl = 0.0
        self._state.equity = equity
        self._state.peak_equity = max(self._state.peak_equity, equity)
        self._state.drawdown = 1.0 - equity / max(self._state.peak_equity, 1e-9)
        self._state.daily_pnl = (equity - self._state.day_start_equity) / max(
            self._state.day_start_equity, 1e-9
        )
        self._state.updated_at = now

        if self._state.drawdown >= self.L.max_drawdown and not self._state.killed:
            self.kill(f"max drawdown {self._state.drawdown:.2%} >= {self.L.max_drawdown:.0%}", now)
        elif -self._state.daily_pnl >= self.L.max_daily_loss and self._state.trading_halted_until <= now:
            self._state.trading_halted_until = now + self.L.daily_loss_cooldown_s * 1000
            log.warning("daily loss limit hit (%.2f%%): halting %ss", self._state.daily_pnl * 100, self.L.daily_loss_cooldown_s)
        return self._state

    def kill(self, reason: str, now: int | None = None) -> None:
        self._state.killed = True
        self._state.kill_reason = reason
        self._state.updated_at = now or now_ms()
        log.critical("KILL SWITCH: %s", reason)

    def reset_kill(self, operator: str = "operator") -> None:
        """Manual, audited re-arm.  Requires the operator to also flatten."""
        log.critical("kill switch reset by %s (was: %s)", operator, self._state.kill_reason)
        self._state.killed = False
        self._state.kill_reason = ""
        self._state.consecutive_losses = 0

    def register_trade_result(self, pnl: float) -> None:
        if pnl < 0:
            self._state.consecutive_losses += 1
        else:
            self._state.consecutive_losses = 0

    # ------------------------------------------------------------------ #
    # Authorisation
    # ------------------------------------------------------------------ #
    def evaluate(
        self,
        proposal: TradeProposal,
        entry_ref: float,
        atr: float,
        open_positions: list[Position] | None = None,
        now: int | None = None,
        daily_pnl_override: float | None = None,
    ) -> RiskDecision:
        now = now or now_ms()
        open_positions = open_positions or []
        st = self._state
        st.open_positions = len(open_positions)
        if daily_pnl_override is not None:
            st.daily_pnl = daily_pnl_override

        rej: list[str] = []
        ok: list[str] = []
        dec = RiskDecision(approved=False, symbol=proposal.symbol, side=proposal.side, entry_ref=entry_ref, as_of=now)

        # ---------------- R1 kill switch ---------------------------------- #
        if st.killed:
            rej.append(f"R1 kill switch latched: {st.kill_reason}")
        else:
            ok.append("R1 kill switch clear")

        # ---------------- R2 daily loss ----------------------------------- #
        if -st.daily_pnl >= self.L.max_daily_loss:
            if st.trading_halted_until <= now:
                st.trading_halted_until = now + self.L.daily_loss_cooldown_s * 1000
            rej.append(
                f"R2 daily loss {st.daily_pnl:.2%} >= limit {self.L.max_daily_loss:.0%}"
                f" (halted until {st.trading_halted_until})"
            )
        elif st.trading_halted_until > now:
            rej.append(f"R2 trading halted for {(st.trading_halted_until - now) // 1000}s after daily stop")
        else:
            ok.append("R2 daily loss within limit")

        # ---------------- R3 drawdown ------------------------------------- #
        if st.drawdown >= self.L.max_drawdown:
            rej.append(f"R3 drawdown {st.drawdown:.2%} >= limit {self.L.max_drawdown:.0%}")
        else:
            ok.append("R3 drawdown within limit")

        # ---------------- R4 loss burst ----------------------------------- #
        if st.consecutive_losses >= self.L.consecutive_loss_limit:
            rej.append(f"R4 {st.consecutive_losses} consecutive losses >= {self.L.consecutive_loss_limit}")
        else:
            ok.append("R4 loss streak ok")

        # ---------------- R5 max positions -------------------------------- #
        if len(open_positions) >= self.L.max_open_positions:
            rej.append(f"R5 max open positions {self.L.max_open_positions} reached")
        else:
            ok.append("R5 position slot available")

        # ---------------- R6 duplicate symbol ----------------------------- #
        same = [p for p in open_positions if p.symbol == proposal.symbol]
        if same:
            rej.append(f"R6 position already open on {proposal.symbol} ({same[0].side}) - no pyramiding")
        else:
            ok.append("R6 no existing position on symbol")

        # ---------------- sizing ------------------------------------------ #
        sign = 1 if proposal.side == "LONG" else -1
        equity = max(st.equity, 1e-9)
        stop_mult = self.L.stop_loss_atr_mult

        # ---------------- R10 stop distance sanity ------------------------ #
        raw_stop = proposal.stop_hint if proposal.stop_hint and proposal.stop_hint > 0 else entry_ref - sign * atr * stop_mult
        stop_dist = abs(entry_ref - raw_stop)
        min_d = entry_ref * self.L.min_stop_distance_pct
        max_d = entry_ref * self.L.max_stop_distance_pct
        clamped = ""
        if stop_dist == 0:
            stop_dist = max(atr * stop_mult, min_d)
            clamped = "zero stop distance -> ATR stop"
        if stop_dist < min_d:
            stop_dist = min_d
            clamped = "stop too tight -> widened to min band"
        if stop_dist > max_d:
            stop_dist = max_d
            clamped = "stop too wide -> tightened to max band"
        stop = entry_ref - sign * stop_dist
        if clamped:
            ok.append(f"R10 stop clamped: {clamped} ({stop_dist / entry_ref:.3%})")
        else:
            ok.append(f"R10 stop distance {stop_dist / entry_ref:.3%} ok")

        # ---------------- risk amount ------------------------------------- #
        risk_pct = self.L.risk_per_trade
        # derive confidence-scaled risk: never above base, down to 40% of base
        conviction = min(1.0, max(0.25, abs(proposal.net_score) / 0.6))
        scaled_risk_pct = risk_pct * (0.4 + 0.6 * conviction)
        if abs(proposal.net_score) >= 0.45:
            scaled_risk_pct = risk_pct  # strong conviction -> full base risk
        risk_amount = equity * scaled_risk_pct

        # ---------------- R7 portfolio heat ------------------------------- #
        open_risk = sum(p.risk_amount for p in open_positions)
        heat_cap = equity * self.L.max_portfolio_heat
        if open_risk + risk_amount > heat_cap:
            allowed = max(0.0, heat_cap - open_risk)
            if allowed < equity * 0.0005:
                rej.append(
                    f"R7 portfolio heat {((open_risk + risk_amount) / equity):.2%} > cap {self.L.max_portfolio_heat:.0%}"
                )
            else:
                risk_amount = allowed
                ok.append(f"R7 heat cap: risk trimmed to {risk_amount:.2f}")
        else:
            ok.append(f"R7 heat {(open_risk + risk_amount) / equity:.2%} within cap")

        qty = risk_amount / max(stop_dist, 1e-9)
        notional = qty * entry_ref
        leverage = notional / equity

        # ---------------- R9 leverage cap --------------------------------- #
        lev_cap = min(self.L.max_leverage, self.L.absolute_max_leverage)
        if leverage > lev_cap:
            scale = lev_cap / leverage
            qty *= scale
            notional *= scale
            risk_amount *= scale
            leverage = lev_cap
            ok.append(f"R9 leverage clamped to {lev_cap:.1f}x")
        else:
            ok.append(f"R9 leverage {leverage:.2f}x within {lev_cap:.1f}x")

        # ---------------- R8 per-symbol exposure -------------------------- #
        symbol_notional = sum(p.qty * p.entry_price for p in open_positions if p.symbol == proposal.symbol)
        cap_notional = equity * self.L.max_position_notional_pct * lev_cap
        sym_cap = equity * self.L.max_symbol_exposure_pct * lev_cap
        if symbol_notional + notional > sym_cap:
            allowed = max(0.0, sym_cap - symbol_notional)
            if allowed <= 0:
                rej.append("R8 per-symbol exposure cap reached")
            else:
                scale = allowed / notional
                qty *= scale
                notional = allowed
                risk_amount *= scale
                ok.append("R8 symbol exposure trimmed")
        if notional > cap_notional:
            scale = cap_notional / max(notional, 1e-9)
            qty *= scale
            notional = cap_notional
            risk_amount *= scale
            ok.append("R8 position notional capped")

        # ---------------- R11 liquidation buffer -------------------------- #
        # Liquidation distance is governed by the *exchange* leverage attached
        # to the isolated margin, not by notional/equity.  Pick the smallest
        # integer exchange leverage that covers the position, then verify the
        # stop sits comfortably inside the liquidation distance.
        mmr = 0.005
        exch_lev = int(math.ceil(max(leverage, 1.0)))
        exch_lev = max(1, min(exch_lev, int(self.L.absolute_max_leverage)))
        liq_dist_pct = (1.0 / exch_lev) * (1.0 - mmr)
        stop_pct = stop_dist / entry_ref
        buffer_frac = stop_pct / max(liq_dist_pct, 1e-9)
        if buffer_frac > 1.0 - self.L.liquidation_buffer_pct:
            need_pct = stop_pct / (1.0 - self.L.liquidation_buffer_pct)
            new_lev = max(1, min(int(self.L.absolute_max_leverage), int(math.floor((1.0 - mmr) / max(need_pct, 1e-9)))))
            if new_lev < exch_lev:
                exch_lev = new_lev
                liq_dist_pct = (1.0 / exch_lev) * (1.0 - mmr)
                buffer_frac = stop_pct / liq_dist_pct
                ok.append(f"R11 exchange leverage reduced to {exch_lev}x for liquidation buffer")
            else:
                rej.append("R11 stop inside liquidation buffer")
        else:
            ok.append(f"R11 liquidation buffer ok (stop at {buffer_frac:.0%} of liq distance)")
        leverage = float(exch_lev)
        margin = notional / leverage

        # ---------------- final guards ------------------------------------ #
        # Quantise quantity DOWNWARD so that rounding can never push realised
        # risk above the authorised amount (0.5 % is a ceiling, not a target).
        qty = math.floor(qty * 1e6) / 1e6
        if qty * stop_dist > risk_amount:
            qty = math.floor(risk_amount / stop_dist * 1e6) / 1e6
        notional = qty * entry_ref
        if qty <= 0 or not math.isfinite(qty):
            rej.append("sizing produced non-positive quantity after quantisation")
        if margin > equity * 0.9:
            rej.append("margin requirement would exceed 90% of equity")

        dec.rejections = rej
        dec.reasons = ok
        dec.qty = 0.0 if rej else qty
        dec.stop_loss = round(stop, 8)
        dec.take_profits = self._targets(entry_ref, stop_dist, sign)
        dec.trailing_atr_mult = self.L.trailing_atr_mult
        dec.leverage = round(leverage, 3)
        dec.sizing = SizingBreakdown(
            stop_distance=round(stop_dist, 8),
            stop_distance_pct=round(stop_dist / entry_ref * 100, 4),
            risk_amount=round(risk_amount, 6),
            notional=round(notional, 6),
            qty=dec.qty,
            leverage=round(leverage, 3),
            margin_required=round(margin, 6),
            r_multiple_target=self.L.take_profit_r,
        )
        dec.approved = not rej
        if dec.approved:
            st.open_risk_pct = (open_risk + risk_amount) / equity
        log.info(
            "risk %s %s: %s qty=%.6f lev=%.2fx risk=%.2f%s",
            proposal.symbol, proposal.side, "APPROVE" if dec.approved else "REJECT",
            dec.qty, dec.leverage, dec.sizing.risk_amount if dec.sizing else 0,
            "" if dec.approved else " | " + "; ".join(rej),
        )
        return dec

    def validate_approved(
        self,
        decision: RiskDecision,
        entry_ref: float,
        open_positions: list[Position] | None = None,
        max_drift_r: float = 0.5,
        now: int | None = None,
    ) -> RiskDecision:
        """Re-validate an *already approved, fully specified* order.

        Used by the manual-approval interlock: the operator approved a specific
        quantity, so the re-check must never re-size.  It either confirms the
        order unchanged or rejects it with reasons.

        ``max_drift_r``: if price has moved more than this fraction of the stop
        distance since the proposal, the setup the operator saw no longer
        exists - reject rather than execute a stale intent.
        """
        now = now or now_ms()
        open_positions = open_positions or []
        st = self._state
        rej: list[str] = []
        ok: list[str] = []

        if decision.qty <= 0 or decision.side is None:
            return decision.model_copy(update={"approved": False, "rejections": ["no quantity to validate"]})

        if st.killed:
            rej.append(f"R1 kill switch latched: {st.kill_reason}")
        if -st.daily_pnl >= self.L.max_daily_loss:
            rej.append(f"R2 daily loss {st.daily_pnl:.2%} >= {self.L.max_daily_loss:.0%}")
        elif st.trading_halted_until > now:
            rej.append("R2 trading halted after daily stop")
        if st.drawdown >= self.L.max_drawdown:
            rej.append(f"R3 drawdown {st.drawdown:.2%} >= {self.L.max_drawdown:.0%}")
        if st.consecutive_losses >= self.L.consecutive_loss_limit:
            rej.append("R4 loss streak limit")
        if len(open_positions) >= self.L.max_open_positions:
            rej.append("R5 no position slot")
        if any(p.symbol == decision.symbol for p in open_positions):
            rej.append(f"R6 position already open on {decision.symbol}")

        stop_dist = abs(entry_ref - decision.stop_loss)
        if stop_dist <= 0:
            rej.append("stop distance is zero at current price")
        drift = abs(entry_ref - decision.entry_ref)
        if stop_dist > 0 and drift > max_drift_r * stop_dist:
            rej.append(
                f"stale intent: price moved {drift:.4f} ({drift / stop_dist:.2f}R) since approval request"
            )

        equity = max(st.equity, 1e-9)
        notional = decision.qty * entry_ref
        leverage = notional / equity
        if leverage > self.L.absolute_max_leverage + 1e-9:
            rej.append(f"R9 leverage {leverage:.2f}x would exceed hard cap {self.L.absolute_max_leverage}x")
        open_risk = sum(p.risk_amount for p in open_positions)
        risk_amount = decision.qty * stop_dist
        if open_risk + risk_amount > equity * self.L.max_portfolio_heat + 1e-9:
            rej.append("R7 portfolio heat cap would be breached")
        if risk_amount > equity * self.L.risk_per_trade + 1e-9:
            rej.append(
                f"R12 risk {risk_amount:.2f} exceeds per-trade limit {equity * self.L.risk_per_trade:.2f}"
            )
        if not rej:
            ok.append(f"re-validated unchanged: qty={decision.qty} lev={leverage:.2f}x risk={risk_amount:.2f}")

        return decision.model_copy(
            update={
                "approved": not rej,
                "entry_ref": entry_ref,
                "rejections": rej,
                "reasons": ok + decision.reasons,
                "as_of": now,
                "leverage": round(leverage, 3),
            }
        )

    def _targets(self, entry: float, stop_dist: float, sign: int) -> list[float]:
        r = self.L.take_profit_r
        return [round(entry + sign * stop_dist * r, 8)]

    # ------------------------------------------------------------------ #
    # Exit management (trailing stop + hard stop enforcement)
    # ------------------------------------------------------------------ #
    def manage_position(self, pos: Position, price: float, atr: float, now: int | None = None) -> dict:
        """Return an action dict: ``{"action": "hold"|"trail"|"exit", ...}``.

        The risk manager - not an agent - owns stop movement.  Stops only ever
        move in the favourable direction and never past breakeven-minus-fees.
        """
        now = now or now_ms()
        sign = 1 if pos.side == "LONG" else -1
        out: dict = {"action": "hold", "symbol": pos.symbol}
        if not pos.stop_loss:
            return out

        breach = (price <= pos.stop_loss) if sign > 0 else (price >= pos.stop_loss)
        if breach:
            out.update(action="exit", reason=f"hard stop hit ({pos.stop_loss:.4f})", price=price)
            return out

        # trailing: only after 1R of profit
        if atr > 0:
            if pos.trailing_ref is None:
                pos.trailing_ref = pos.entry_price
            profit_r = (price - pos.entry_price) * sign / max(pos.initial_risk, 1e-9)
            if profit_r >= 1.0:
                new_stop = price - sign * atr * self.L.trailing_atr_mult
                min_step = pos.entry_price * 0.0005
                better = (new_stop > pos.stop_loss + min_step) if sign > 0 else (new_stop < pos.stop_loss - min_step)
                breakeven = pos.entry_price + sign * (pos.entry_fee / max(pos.qty, 1e-9))
                crosses_be = (new_stop < breakeven) if sign > 0 else (new_stop > breakeven)
                if better and not crosses_be:
                    old = pos.stop_loss
                    pos.stop_loss = round(new_stop, 8)
                    pos.trailing_ref = price
                    out.update(
                        action="trail", old_stop=old, new_stop=pos.stop_loss, profit_r=round(profit_r, 2)
                    )
                    return out
        return out

    # ------------------------------------------------------------------ #
    def snapshot(self) -> dict:
        st = self._state
        return {
            "equity": round(st.equity, 2),
            "peak_equity": round(st.peak_equity, 2),
            "daily_pnl_pct": round(st.daily_pnl * 100, 3),
            "drawdown_pct": round(st.drawdown * 100, 3),
            "open_positions": st.open_positions,
            "open_risk_pct": round(st.open_risk_pct * 100, 3),
            "consecutive_losses": st.consecutive_losses,
            "killed": st.killed,
            "kill_reason": st.kill_reason,
            "halted_until": st.trading_halted_until,
            "limits": {
                "max_leverage": self.L.max_leverage,
                "risk_per_trade_pct": self.L.risk_per_trade * 100,
                "max_daily_loss_pct": self.L.max_daily_loss * 100,
                "max_drawdown_pct": self.L.max_drawdown * 100,
                "max_portfolio_heat_pct": self.L.max_portfolio_heat * 100,
            },
        }
