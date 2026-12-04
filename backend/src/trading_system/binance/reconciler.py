"""Exchange-to-DB Reconciler: runs on boot, every 60s, and after reconnect.

Compares local positions/orders against Binance positions + openOrders + openAlgoOrders,
fixes orphans/ghosts, places missing protective STOP_MARKET algo orders immediately,
and emits alerts on any mismatch.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any, Callable

from trading_system.binance.client import BinanceFuturesClient, build_deterministic_client_order_id
from trading_system.domain.enums import (
    AlertSeverity,
    OrderType,
    PositionMode,
    PositionSide,
    Side,
    SignalDirection,
)
from trading_system.domain.models import OrderRequest, Position
from trading_system.logging_setup import get_logger

logger = get_logger(__name__)


@dataclass
class ReconciliationReport:
    orphan_exchange_positions: list[str] = field(default_factory=list)
    ghost_local_positions: list[str] = field(default_factory=list)
    orphan_exchange_orders: list[str] = field(default_factory=list)
    missing_sl_repaired: list[str] = field(default_factory=list)
    mismatches: list[str] = field(default_factory=list)

    @property
    def is_clean(self) -> bool:
        return not (
            self.orphan_exchange_positions
            or self.ghost_local_positions
            or self.orphan_exchange_orders
            or self.missing_sl_repaired
            or self.mismatches
        )


class ExchangeReconciler:
    """Reconciles local state with Binance USD-M Futures (including Algo conditional orders)."""

    def __init__(
        self,
        *,
        client: BinanceFuturesClient,
        allowlist: list[str],
        position_mode: PositionMode = PositionMode.ONE_WAY,
        emergency_sl_pct: float = 0.02,
        alert_callback: Callable[[AlertSeverity, str, str], Any] | None = None,
    ) -> None:
        self.client = client
        self.allowlist = [s.upper() for s in allowlist]
        self.position_mode = position_mode
        self.emergency_sl_pct = emergency_sl_pct
        self.alert_callback = alert_callback

    def _alert(self, severity: AlertSeverity, title: str, message: str) -> None:
        logger.warning("reconciler_alert", severity=severity.value, title=title, message=message)
        if self.alert_callback:
            self.alert_callback(severity, title, message)

    async def reconcile(
        self,
        local_positions: dict[str, Position],
        known_client_order_ids: set[str],
    ) -> ReconciliationReport:
        report = ReconciliationReport()

        ex_positions_raw = await self.client.get_positions()
        ex_open_orders = await self.client.get_open_orders()
        ex_open_algo_orders = await self.client.get_open_algo_orders()

        # Index active exchange positions by symbol
        ex_positions: dict[str, dict[str, Any]] = {}
        for row in ex_positions_raw:
            amt = Decimal(str(row.get("positionAmt", "0")))
            if amt == 0:
                continue
            sym = str(row["symbol"]).upper()
            ex_positions[sym] = row

        # Index live STOP_MARKET protective algo orders by symbol
        live_sl_by_symbol: dict[str, list[dict[str, Any]]] = {}
        for ao in ex_open_algo_orders:
            sym = str(ao.get("symbol", "")).upper()
            if ao.get("type") == OrderType.STOP_MARKET.value and str(ao.get("closePosition", "")).lower() == "true":
                live_sl_by_symbol.setdefault(sym, []).append(ao)

        # 1. Detect ghost local positions (local thinks open, exchange has zero)
        for sym in list(local_positions.keys()):
            if sym not in ex_positions:
                report.ghost_local_positions.append(sym)
                report.mismatches.append(f"Ghost local position removed: {sym}")
                del local_positions[sym]
                self._alert(AlertSeverity.WARN, "Ghost Position Cleared", f"Removed ghost local position {sym}")

        # 2. Detect orphan exchange positions & verify every open exchange position has a live SL
        for sym, ex_row in ex_positions.items():
            amt = Decimal(str(ex_row["positionAmt"]))
            entry_px = float(ex_row.get("entryPrice", 0.0))
            mark_px = float(ex_row.get("markPrice", entry_px))
            liq_px = float(ex_row.get("liquidationPrice", 0.0))
            leverage = int(float(ex_row.get("leverage", 1)))
            direction = SignalDirection.LONG if amt > 0 else SignalDirection.SHORT
            pos_side = (
                PositionSide.LONG
                if (self.position_mode == PositionMode.HEDGE and direction == SignalDirection.LONG)
                else PositionSide.SHORT
                if (self.position_mode == PositionMode.HEDGE and direction == SignalDirection.SHORT)
                else PositionSide.BOTH
            )

            if sym not in local_positions:
                report.orphan_exchange_positions.append(sym)
                report.mismatches.append(f"Adopted orphan exchange position: {sym} qty={amt}")
                fallback_sl = (
                    entry_px * (1.0 - self.emergency_sl_pct)
                    if direction == SignalDirection.LONG
                    else entry_px * (1.0 + self.emergency_sl_pct)
                )
                fallback_tp = (
                    entry_px * (1.0 + self.emergency_sl_pct * 2.0)
                    if direction == SignalDirection.LONG
                    else entry_px * (1.0 - self.emergency_sl_pct * 2.0)
                )
                local_positions[sym] = Position(
                    position_id=f"adopted_{sym}",
                    symbol=sym,
                    side=direction,
                    position_side=pos_side,
                    quantity=abs(amt),
                    initial_quantity=abs(amt),
                    entry_price=entry_px,
                    mark_price=mark_px,
                    liquidation_price=liq_px,
                    leverage=leverage,
                    isolated_margin=float(ex_row.get("isolatedMargin", 0.0)),
                    stop_loss=fallback_sl,
                    take_profit=fallback_tp,
                )
                self._alert(
                    AlertSeverity.CRITICAL,
                    "Orphan Exchange Position Adopted",
                    f"Adopted untracked {direction.value} position on {sym} qty={abs(amt)}",
                )
            else:
                # Sync quantity discrepancy
                loc = local_positions[sym]
                if loc.quantity != abs(amt):
                    report.mismatches.append(f"Quantity drift on {sym}: local={loc.quantity} vs ex={abs(amt)}")
                    loc.quantity = abs(amt)
                loc.mark_price = mark_px
                loc.liquidation_price = liq_px

            # CRITICAL INVARIANT: Every open position MUST have a live STOP_MARKET closePosition=true SL
            if not live_sl_by_symbol.get(sym):
                pos = local_positions[sym]
                close_side = Side.SELL if pos.side == SignalDirection.LONG else Side.BUY
                sl_cid = build_deterministic_client_order_id("REC", sym, pos.position_id, "SL")
                sl_order = OrderRequest(
                    symbol=sym,
                    side=close_side,
                    order_type=OrderType.STOP_MARKET,
                    trigger_price=Decimal(str(pos.stop_loss)),
                    position_side=pos.position_side,
                    close_position=True,
                    working_type="MARK_PRICE",
                    price_protect=True,
                    client_order_id=sl_cid,
                )
                if sym in self.allowlist:
                    await self.client.place_order(
                        sl_order,
                        allowlist=self.allowlist,
                        position_mode=self.position_mode,
                    )
                    pos.sl_client_order_id = sl_cid
                    known_client_order_ids.add(sl_cid)
                    report.missing_sl_repaired.append(sym)
                    self._alert(
                        AlertSeverity.CRITICAL,
                        "Missing Stop-Loss Repaired",
                        f"Placed emergency STOP_MARKET algo SL for {sym} at {pos.stop_loss}",
                    )

        # 3. Cancel orphan open regular orders on symbols with no matching tracked order or no position
        for oo in ex_open_orders:
            cid = str(oo.get("clientOrderId", ""))
            sym = str(oo.get("symbol", "")).upper()
            if cid and cid not in known_client_order_ids:
                report.orphan_exchange_orders.append(cid)
                await self.client.cancel_order(sym, cid, is_algo=False)
                self._alert(AlertSeverity.WARN, "Orphan Order Canceled", f"Canceled untracked order {cid} on {sym}")

        # 4. Cancel orphan algo orders for symbols with NO open position
        for ao in ex_open_algo_orders:
            cid = str(ao.get("clientAlgoId", ""))
            sym = str(ao.get("symbol", "")).upper()
            if sym not in ex_positions and cid:
                report.orphan_exchange_orders.append(cid)
                await self.client.cancel_order(sym, cid, is_algo=True)
                self._alert(
                    AlertSeverity.WARN,
                    "Orphan Algo Order Canceled",
                    f"Canceled dangling conditional order {cid} on flat symbol {sym}",
                )

        return report
