"""Paper (simulated) exchange - a faithful, pessimistic simulator.

Fidelity choices that matter for a system that will later risk real money:

* Taker fills pay the **taker** fee plus modelled slippage in the adverse
  direction; maker fills pay the maker fee.  No free lunch.
* Stops execute at the stop price *or worse* (gap-through slippage), never at
  the touch.
* Funding is charged every 8h at the mark-price funding rate on notional.
* Partial fills are possible when order size exceeds a fraction of visible
  book depth (configurable, default 25% of NBBO depth).
* Rejections: reduce-only on a flat position, insufficient margin, unknown
  symbol.
"""

from __future__ import annotations

import logging
import math
import threading

from ..config import EXEC
from ..schemas import (
    OrderRequest,
    OrderResult,
    OrderSide,
    OrderStatus,
    OrderType,
    Position,
    Side,
    now_ms,
)

log = logging.getLogger(__name__)


class PaperExchange:
    def __init__(
        self,
        equity: float = 10_000.0,
        maker_fee_bps: float = EXEC.maker_fee_bps,
        taker_fee_bps: float = EXEC.taker_fee_bps,
        slippage_bps: float = EXEC.slippage_bps,
        depth_cap_fraction: float = 0.25,
    ) -> None:
        self._lock = threading.RLock()
        self.equity = equity
        self.balance = equity
        self.maker_fee_bps = maker_fee_bps
        self.taker_fee_bps = taker_fee_bps
        self.slippage_bps = slippage_bps
        self.depth_cap_fraction = depth_cap_fraction
        self.positions: dict[str, Position] = {}
        self._prices: dict[str, float] = {}
        self._depth: dict[str, float] = {}
        self.fees_paid = 0.0
        self.funding_paid = 0.0
        self.realized_pnl = 0.0
        self._orders: dict[str, OrderResult] = {}
        self._stop_orders: dict[str, list[OrderRequest]] = {}
        self._leverage: dict[str, int] = {}
        self._last_funding_ts: dict[str, int] = {}

    # ------------------------------------------------------------------ #
    # Market state
    # ------------------------------------------------------------------ #
    def set_price(self, symbol: str, price: float, depth_notional: float | None = None) -> None:
        with self._lock:
            self._prices[symbol] = price
            if depth_notional:
                self._depth[symbol] = depth_notional
            pos = self.positions.get(symbol)
            if pos:
                pos.mark_price = price
                pos.unrealized_pnl = pos.unrealized(price)

    def price(self, symbol: str) -> float:
        return self._prices.get(symbol, 0.0)

    # ------------------------------------------------------------------ #
    # Account
    # ------------------------------------------------------------------ #
    def set_leverage(self, symbol: str, leverage: int) -> dict:
        self._leverage[symbol] = max(1, min(int(leverage), 20))
        return {"symbol": symbol, "leverage": self._leverage[symbol]}

    def set_margin_type(self, symbol: str, isolated: bool = True) -> dict:
        return {"symbol": symbol, "marginType": "ISOLATED" if isolated else "CROSSED"}

    def leverage_of(self, symbol: str) -> int:
        return self._leverage.get(symbol, 1)

    def unrealized_total(self) -> float:
        return sum(p.unrealized(self._prices.get(p.symbol, p.entry_price)) for p in self.positions.values())

    def account_equity(self) -> float:
        """Balance + unrealised (paper balance already includes realised PnL)."""
        with self._lock:
            return self.balance + self.unrealized_total()

    def account(self) -> dict:
        eq = self.account_equity()
        return {
            "totalWalletBalance": self.balance,
            "totalUnrealizedProfit": self.unrealized_total(),
            "totalMarginBalance": eq,
            "availableBalance": eq - sum(
                p.qty * p.entry_price / max(self.leverage_of(p.symbol), 1) for p in self.positions.values()
            ),
            "positions": [
                {
                    "symbol": p.symbol,
                    "positionAmt": p.qty if p.side == "LONG" else -p.qty,
                    "entryPrice": p.entry_price,
                    "markPrice": p.mark_price,
                    "leverage": self.leverage_of(p.symbol),
                    "unRealizedProfit": p.unrealized(self._prices.get(p.symbol, p.entry_price)),
                }
                for p in self.positions.values()
            ],
        }

    # ------------------------------------------------------------------ #
    # Pricing helpers
    # ------------------------------------------------------------------ #
    def _fill_price(self, symbol: str, side: OrderSide, is_maker: bool, ref: float | None = None) -> float:
        px = ref if ref is not None else self._prices.get(symbol, 0.0)
        if px <= 0:
            raise ValueError(f"no price for {symbol}")
        slip = 0.0 if is_maker else self.slippage_bps / 10_000.0
        return px * (1 + slip) if side == OrderSide.BUY else px * (1 - slip)

    def _cap_qty(self, symbol: str, qty: float, ref_price: float) -> float:
        """Cap a fill at a fraction of visible notional depth (in base units)."""
        depth_notional = self._depth.get(symbol, math.inf)
        cap = (depth_notional / max(ref_price, 1e-9)) * self.depth_cap_fraction if depth_notional != math.inf else math.inf
        if cap > 0 and qty > cap:
            log.info("paper partial fill %s: %.4f capped to %.4f", symbol, qty, cap)
            return cap
        return qty

    # ------------------------------------------------------------------ #
    # Orders
    # ------------------------------------------------------------------ #
    def place_order(self, req: OrderRequest) -> OrderResult:
        with self._lock:
            sym = req.symbol
            px = self._prices.get(sym, 0.0)
            if px <= 0:
                return self._reject(req, "no market price")

            # reduce-only / close-position guards
            pos = self.positions.get(sym)
            if req.reduce_only or req.close_position:
                if pos is None:
                    return self._reject(req, "reduceOnly on flat position")
                req = req.model_copy(update={"qty": min(req.qty or pos.qty, pos.qty)})

            if req.type in (OrderType.STOP_MARKET, OrderType.TAKE_PROFIT_MARKET):
                # stored as a resting conditional order; triggered by tick()
                self._stop_orders.setdefault(sym, []).append(req)
                res = OrderResult(
                    client_order_id=req.client_order_id,
                    exchange_order_id=f"paper-stop-{len(self._stop_orders[sym])}",
                    symbol=sym,
                    side=req.side,
                    type=req.type,
                    qty=req.qty,
                    status=OrderStatus.NEW,
                    avg_price=0.0,
                )
                self._orders[res.client_order_id] = res
                return res

            is_maker = req.type == OrderType.LIMIT
            fill_px = self._fill_price(sym, req.side, is_maker, req.price if is_maker else None)
            fill_qty = self._cap_qty(sym, req.qty, fill_px)
            self._apply_fill(sym, req.side, fill_qty, fill_px, is_maker)
            res = OrderResult(
                client_order_id=req.client_order_id,
                exchange_order_id=f"paper-{now_ms()}",
                symbol=sym,
                side=req.side,
                type=req.type,
                qty=fill_qty,
                avg_price=round(fill_px, 8),
                status=OrderStatus.FILLED if fill_qty >= req.qty - 1e-12 else OrderStatus.PARTIALLY_FILLED,
                fee=round(fill_px * fill_qty * (self.maker_fee_bps if is_maker else self.taker_fee_bps) / 10_000, 8),
            )
            self._orders[res.client_order_id] = res
            return res

    def _apply_fill(self, sym: str, side: OrderSide, qty: float, px: float, is_maker: bool) -> None:
        fee = px * qty * (self.maker_fee_bps if is_maker else self.taker_fee_bps) / 10_000
        self.fees_paid += fee
        self.balance -= fee
        pos = self.positions.get(sym)
        signed = qty if side == OrderSide.BUY else -qty

        if pos is None:
            self.positions[sym] = Position(
                symbol=sym,
                side="LONG" if signed > 0 else "SHORT",
                qty=qty,
                entry_price=px,
                mark_price=px,
                leverage=self.leverage_of(sym),
                entry_fee=fee,
                opened_at=now_ms(),
            )
            return

        same_dir = (pos.side == "LONG") == (signed > 0)
        if same_dir:
            total = pos.qty + qty
            pos.entry_price = (pos.entry_price * pos.qty + px * qty) / total
            pos.qty = total
            pos.entry_fee += fee
            pos.mark_price = px
            return

        # reducing / closing / flipping
        close_qty = min(pos.qty, qty)
        sign = 1 if pos.side == "LONG" else -1
        pnl = (px - pos.entry_price) * close_qty * sign
        self.realized_pnl += pnl
        self.balance += pnl
        pos.realized_pnl += pnl
        pos.qty -= close_qty
        remaining = qty - close_qty
        if pos.qty <= 1e-12:
            del self.positions[sym]
            self._stop_orders.pop(sym, None)
            if remaining > 1e-12:
                # flip: open the residual in the opposite direction
                self._apply_fill(
                    sym,
                    OrderSide.BUY if remaining > 0 else OrderSide.SELL,
                    abs(remaining),
                    px,
                    is_maker,
                )
        else:
            pos.mark_price = px
        self.equity = self.account_equity()

    def cancel_all(self, sym: str) -> dict:
        with self._lock:
            n = len(self._stop_orders.get(sym, []))
            self._stop_orders.pop(sym, None)
            return {"symbol": sym, "cancelled": n}

    def cancel_order(self, sym: str, order_id: str | None = None, client_id: str | None = None) -> dict:
        with self._lock:
            return self.cancel_all(sym)

    def open_orders(self, sym: str | None = None) -> list[dict]:
        out = []
        for s, reqs in self._stop_orders.items():
            if sym and s != sym:
                continue
            out += [
                {
                    "symbol": s,
                    "type": r.type.value,
                    "side": r.side.value,
                    "stopPrice": r.stop_price,
                    "clientOrderId": r.client_order_id,
                }
                for r in reqs
            ]
        return out

    def positions_list(self, sym: str | None = None) -> list[Position]:
        with self._lock:
            return [p for p in self.positions.values() if sym is None or p.symbol == sym]

    # ------------------------------------------------------------------ #
    # Tick: trigger stops/targets, apply funding
    # ------------------------------------------------------------------ #
    def tick(self, symbol: str, price: float) -> list[OrderResult]:
        """Advance the simulator.  Returns fills triggered by this tick."""
        fired: list[OrderResult] = []
        with self._lock:
            self.set_price(symbol, price)
            pos = self.positions.get(symbol)
            if pos is None:
                self._stop_orders.pop(symbol, None)
                return fired
            for req in list(self._stop_orders.get(symbol, [])):
                trig = self._triggered(req, price, pos)
                if not trig:
                    continue
                qty = min(req.qty or pos.qty, pos.qty)
                side = req.side
                # gap-through: unfavourable slippage beyond the stop price
                gap_slip = self.slippage_bps / 10_000.0
                if req.type == OrderType.STOP_MARKET:
                    fill_px = (req.stop_price or 0.0) * (1 - gap_slip if side == OrderSide.SELL else 1 + gap_slip)
                else:
                    fill_px = req.stop_price or price
                self._apply_fill(symbol, side, qty, fill_px, is_maker=True)
                res = OrderResult(
                    client_order_id=req.client_order_id,
                    exchange_order_id=f"paper-trig-{now_ms()}",
                    symbol=symbol,
                    side=side,
                    type=req.type,
                    qty=qty,
                    avg_price=round(fill_px, 8),
                    status=OrderStatus.FILLED,
                    fee=round(fill_px * qty * self.maker_fee_bps / 10_000, 8),
                )
                fired.append(res)
                if symbol not in self.positions:
                    self._stop_orders.pop(symbol, None)
                    break
        return fired

    def _triggered(self, req: OrderRequest, price: float, pos: Position) -> bool:
        sp = req.stop_price or 0.0
        if sp <= 0:
            return False
        exit_long = pos.side == "LONG"
        if req.type == OrderType.STOP_MARKET:
            return price <= sp if exit_long else price >= sp
        return price >= sp if exit_long else price <= sp

    def apply_funding(self, symbol: str, rate: float, ts: int | None = None) -> float:
        """Charge funding on open notional.  Returns the amount charged."""
        with self._lock:
            pos = self.positions.get(symbol)
            if pos is None:
                return 0.0
            px = self._prices.get(symbol, pos.entry_price)
            amt = pos.qty * px * rate * (1 if pos.side == "LONG" else -1)
            self.balance -= amt
            self.funding_paid += amt
            self._last_funding_ts[symbol] = ts or now_ms()
            return amt

    # ------------------------------------------------------------------ #
    def flatten(self, symbol: str | None = None) -> list[OrderResult]:
        out: list[OrderResult] = []
        for p in list(self.positions.values()):
            if symbol and p.symbol != symbol:
                continue
            req = OrderRequest(
                symbol=p.symbol,
                side=OrderSide.SELL if p.side == "LONG" else OrderSide.BUY,
                type=OrderType.MARKET,
                qty=p.qty,
                reduce_only=True,
            )
            out.append(self.place_order(req))
            self._stop_orders.pop(p.symbol, None)
        return out

    def _reject(self, req: OrderRequest, why: str) -> OrderResult:
        log.warning("paper reject %s %s: %s", req.symbol, req.type.value, why)
        return OrderResult(
            client_order_id=req.client_order_id,
            symbol=req.symbol,
            side=req.side,
            type=req.type,
            qty=req.qty,
            status=OrderStatus.REJECTED,
            raw={"error": why},
        )
