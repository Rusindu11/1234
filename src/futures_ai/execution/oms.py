"""Order Management System.

Translates a *risk-approved* :class:`RiskDecision` into exchange calls and
keeps the local position ledger in sync.  Three guarantees:

1. **No order without approval.**  :meth:`execute` asserts
   ``decision.approved`` and a positive quantity.
2. **Bracket always attached.**  Immediately after the entry fill we place a
   STOP_MARKET plus TAKE_PROFIT_MARKET in ``closePosition`` mode.  If the
   bracket fails we *close the position immediately* rather than hold naked
   risk; a naked position is a bug, not a state.
3. **Reconciliation.**  :meth:`reconcile` compares local vs exchange positions
   and reports (and by default resolves) drift by trusting the exchange.
"""

from __future__ import annotations

import asyncio
import inspect
import logging
from typing import Protocol

from ..config import EXEC
from ..schemas import (
    ExecutionReport,
    OrderRequest,
    OrderResult,
    OrderSide,
    OrderStatus,
    OrderType,
    Position,
    RiskDecision,
    now_ms,
)

log = logging.getLogger(__name__)


class ExchangeLike(Protocol):
    """Structural contract satisfied by both PaperExchange and the live client.

    Methods are declared sync because paper executes instantly and the live
    client returns awaited coroutines; call sites use :func:`_maybe_await`.
    """

    def place_order(self, req: OrderRequest): ...
    def cancel_all(self, symbol: str): ...
    def positions_list(self, symbol: str | None = None): ...
    def set_leverage(self, symbol: str, leverage: int): ...
    def price(self, symbol: str) -> float: ...


async def _maybe_await(value):
    if inspect.isawaitable(value):
        return await value
    return value


class OrderManager:
    def __init__(self, exchange: ExchangeLike, audit=None) -> None:
        self.ex = exchange
        self.audit = audit
        self.positions: dict[str, Position] = {}
        self.history: list[ExecutionReport] = []
        self.rejections: list[dict] = []

    # ------------------------------------------------------------------ #
    # Entry
    # ------------------------------------------------------------------ #
    async def execute(self, decision: RiskDecision, mark_price: float, atr: float) -> ExecutionReport:
        rep = ExecutionReport(proposal_symbol=decision.symbol)
        if not decision.approved or decision.qty <= 0 or decision.side is None:
            rep.ok = False
            rep.error = "decision not approved"
            self.rejections.append({"ts": now_ms(), "symbol": decision.symbol, "reason": rep.error})
            return rep

        sym = decision.symbol
        side = decision.side
        req = OrderRequest(
            symbol=sym,
            side=OrderSide.BUY if side == "LONG" else OrderSide.SELL,
            type=OrderType(EXEC.order_type_entry),
            qty=decision.qty,
            client_order_id=f"{EXEC.client_order_prefix}-en-{now_ms()}",
        )
        try:
            await _maybe_await(self.ex.set_leverage(sym, int(decision.leverage)))
            entry = await _maybe_await(self.ex.place_order(req))
        except Exception as exc:  # noqa: BLE001
            rep.ok = False
            rep.error = f"entry failed: {exc}"
            log.error("entry failed %s: %s", sym, exc)
            await self._audit("execution", "entry_failed", sym, {"error": str(exc), "decision": decision.decision_id})
            return rep

        rep.entry = entry
        if entry.status in (OrderStatus.REJECTED, OrderStatus.EXPIRED) or entry.qty <= 0:
            rep.ok = False
            rep.error = f"entry rejected: {entry.raw.get('error', entry.status.value)}"
            self.rejections.append({"ts": now_ms(), "symbol": sym, "reason": rep.error})
            return rep

        fill = entry.avg_price or mark_price
        # A stop on the wrong side of the fill is not a stop - it is an instant
        # loss or an inverted bracket. Refuse and unwind on the spot.
        if side == "LONG" and decision.stop_loss >= fill:
            await self.exit_market(sym, entry.qty, "LONG", "invalid_stop_side")
            rep.ok = False
            rep.error = f"invalid stop {decision.stop_loss} >= fill {fill} for LONG - unwound"
            await self._audit("execution", "invalid_stop", sym, {"stop": decision.stop_loss, "fill": fill})
            return rep
        if side == "SHORT" and decision.stop_loss <= fill:
            await self.exit_market(sym, entry.qty, "SHORT", "invalid_stop_side")
            rep.ok = False
            rep.error = f"invalid stop {decision.stop_loss} <= fill {fill} for SHORT - unwound"
            await self._audit("execution", "invalid_stop", sym, {"stop": decision.stop_loss, "fill": fill})
            return rep
        pos = Position(
            symbol=sym,
            side=side,
            qty=entry.qty,
            entry_price=fill,
            mark_price=mark_price,
            leverage=decision.leverage,
            stop_loss=decision.stop_loss,
            take_profits=list(decision.take_profits),
            risk_amount=abs(fill - decision.stop_loss) * entry.qty,
            initial_risk=abs(fill - decision.stop_loss),
            entry_fee=entry.fee,
            opened_at=now_ms(),
        )
        self.positions[sym] = pos
        rep.position = pos

        # ---- protective bracket (mandatory) ---- #
        try:
            stop_req = OrderRequest(
                symbol=sym,
                side=OrderSide.SELL if side == "LONG" else OrderSide.BUY,
                type=OrderType.STOP_MARKET,
                qty=entry.qty,
                stop_price=round(decision.stop_loss, 8),
                close_position=True,
                working_type=EXEC.algo_sl_tp_working_type,
                client_order_id=f"{EXEC.client_order_prefix}-sl-{now_ms()}",
            )
            rep.protective.append(await _maybe_await(self.ex.place_order(stop_req)))
            for i, tp in enumerate(decision.take_profits):
                tp_req = OrderRequest(
                    symbol=sym,
                    side=OrderSide.SELL if side == "LONG" else OrderSide.BUY,
                    type=OrderType.TAKE_PROFIT_MARKET,
                    qty=entry.qty,
                    stop_price=round(tp, 8),
                    close_position=True,
                    working_type=EXEC.algo_sl_tp_working_type,
                    client_order_id=f"{EXEC.client_order_prefix}-tp{i}-{now_ms()}",
                )
                rep.protective.append(await _maybe_await(self.ex.place_order(tp_req)))
        except Exception as exc:  # noqa: BLE001
            log.critical("protective bracket FAILED on %s: %s - flattening", sym, exc)
            await self._audit("execution", "bracket_failed", sym, {"error": str(exc)})
            await self.flatten(sym, reason="bracket_failed")
            rep.ok = False
            rep.error = f"bracket failed, position flattened: {exc}"
            return rep

        self.history.append(rep)
        await self._audit(
            "execution",
            "entry_filled",
            sym,
            {
                "qty": entry.qty,
                "price": fill,
                "stop": decision.stop_loss,
                "tps": decision.take_profits,
                "leverage": decision.leverage,
                "risk_decision": decision.model_dump(mode="json"),
            },
        )
        log.info("ENTERED %s %s qty=%.6f @ %.4f SL=%.4f", sym, side, entry.qty, fill, decision.stop_loss)
        return rep

    async def exit_market(self, symbol: str, qty: float, side: Side, reason: str) -> OrderResult | None:
        """Reduce a raw exchange position that is not (yet) in the local ledger."""
        req = OrderRequest(
            symbol=symbol,
            side=OrderSide.SELL if side == "LONG" else OrderSide.BUY,
            type=OrderType.MARKET,
            qty=qty,
            reduce_only=True,
            client_order_id=f"{EXEC.client_order_prefix}-rx-{now_ms()}",
        )
        try:
            res = await _maybe_await(self.ex.place_order(req))
            await _maybe_await(self.ex.cancel_all(symbol))
            self.positions.pop(symbol, None)
            await self._audit("execution", "emergency_exit", symbol, {"reason": reason, "qty": qty})
            return res
        except Exception as exc:  # noqa: BLE001
            log.critical("emergency exit failed %s: %s", symbol, exc)
            return None

    # ------------------------------------------------------------------ #
    # Exit
    # ------------------------------------------------------------------ #
    async def exit(self, symbol: str, reason: str, fraction: float = 1.0) -> OrderResult | None:
        pos = self.positions.get(symbol)
        if pos is None:
            return None
        qty = pos.qty * max(0.0, min(1.0, fraction))
        req = OrderRequest(
            symbol=symbol,
            side=OrderSide.SELL if pos.side == "LONG" else OrderSide.BUY,
            type=OrderType.MARKET,
            qty=qty,
            reduce_only=True,
            client_order_id=f"{EXEC.client_order_prefix}-ex-{now_ms()}",
        )
        try:
            res = await _maybe_await(self.ex.place_order(req))
        except Exception as exc:  # noqa: BLE001
            log.error("exit failed %s: %s", symbol, exc)
            await self._audit("execution", "exit_failed", symbol, {"error": str(exc), "reason": reason})
            return None

        if res.status != OrderStatus.REJECTED:
            await _maybe_await(self.ex.cancel_all(symbol))
            if fraction >= 0.999:
                pnl = (res.avg_price - pos.entry_price) * pos.qty * (1 if pos.side == "LONG" else -1)
                pos.realized_pnl += pnl
                del self.positions[symbol]
            else:
                pos.qty -= qty
            await self._audit(
                "execution",
                "exit_filled",
                symbol,
                {"reason": reason, "qty": res.qty, "price": res.avg_price, "remaining": self.positions.get(symbol).qty if symbol in self.positions else 0},
            )
            log.info("EXITED %s %.6f @ %.4f (%s)", symbol, res.qty, res.avg_price, reason)
        return res

    async def flatten(self, symbol: str | None = None, reason: str = "manual") -> list[OrderResult]:
        out: list[OrderResult] = []
        targets = [symbol] if symbol else list(self.positions)
        for sym in targets:
            res = await self.exit(sym, reason=reason, fraction=1.0)
            if res:
                out.append(res)
        return out

    async def update_stop(self, symbol: str, new_stop: float) -> bool:
        """Cancel & re-place the protective stop (algo order modification)."""
        pos = self.positions.get(symbol)
        if pos is None or new_stop == pos.stop_loss:
            return False
        try:
            await _maybe_await(self.ex.cancel_all(symbol))
            req = OrderRequest(
                symbol=symbol,
                side=OrderSide.SELL if pos.side == "LONG" else OrderSide.BUY,
                type=OrderType.STOP_MARKET,
                qty=pos.qty,
                stop_price=round(new_stop, 8),
                close_position=True,
                working_type=EXEC.algo_sl_tp_working_type,
                client_order_id=f"{EXEC.client_order_prefix}-sl-{now_ms()}",
            )
            await _maybe_await(self.ex.place_order(req))
            for i, tp in enumerate(pos.take_profits):
                tp_req = OrderRequest(
                    symbol=symbol,
                    side=OrderSide.SELL if pos.side == "LONG" else OrderSide.BUY,
                    type=OrderType.TAKE_PROFIT_MARKET,
                    qty=pos.qty,
                    stop_price=round(tp, 8),
                    close_position=True,
                    client_order_id=f"{EXEC.client_order_prefix}-tp{i}-{now_ms()}",
                )
                await _maybe_await(self.ex.place_order(tp_req))
        except Exception as exc:  # noqa: BLE001
            log.error("update_stop failed %s: %s", symbol, exc)
            return False
        old = pos.stop_loss
        pos.stop_loss = round(new_stop, 8)
        await self._audit("execution", "stop_moved", symbol, {"old": old, "new": new_stop})
        return True

    # ------------------------------------------------------------------ #
    # Reconciliation
    # ------------------------------------------------------------------ #
    async def reconcile(self) -> dict:
        try:
            remote = {p.symbol: p for p in await _maybe_await(self.ex.positions_list())}
        except Exception as exc:  # noqa: BLE001
            log.error("reconcile: cannot read exchange positions: %s", exc)
            return {"ok": False, "error": str(exc)}

        local = dict(self.positions)
        drift: list[dict] = []
        for sym in set(local) | set(remote):
            lp, rp = local.get(sym), remote.get(sym)
            if lp is None and rp is not None:
                drift.append({"symbol": sym, "kind": "orphan_remote", "detail": f"{rp.side} {rp.qty}"})
                self.positions[sym] = rp  # trust exchange
            elif rp is None and lp is not None:
                drift.append({"symbol": sym, "kind": "orphan_local", "detail": f"{lp.side} {lp.qty}"})
                del self.positions[sym]
            elif lp and rp and (lp.side != rp.side or abs(lp.qty - rp.qty) > 1e-6):
                drift.append(
                    {"symbol": sym, "kind": "mismatch", "detail": f"local {lp.side} {lp.qty} vs remote {rp.side} {rp.qty}"}
                )
                self.positions[sym] = rp
        if drift:
            await self._audit("execution", "reconcile_drift", "", {"drift": drift})
            log.warning("reconcile drift: %s", drift)
        return {"ok": True, "drift": drift, "positions": len(self.positions)}

    def open_positions(self) -> list[Position]:
        return list(self.positions.values())

    @property
    def open_risk(self) -> float:
        return sum(p.risk_amount for p in self.positions.values())

    async def _audit(self, stage: str, kind: str, symbol: str, payload: dict) -> None:
        if self.audit is not None:
            try:
                await self.audit.append(stage=stage, kind=kind, symbol=symbol, payload=payload)
            except Exception as exc:  # noqa: BLE001
                log.error("audit write failed: %s", exc)
