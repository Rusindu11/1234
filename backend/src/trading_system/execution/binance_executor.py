"""Binance USD-M Futures live/testnet executor implementing post-Dec-2025 Algo Order API and safe SL replacement."""

from __future__ import annotations

import uuid
from decimal import Decimal

from trading_system.binance.client import BinanceFuturesClient, build_deterministic_client_order_id
from trading_system.config import ConfigManager
from trading_system.domain.enums import (
    OrderStatus,
    OrderType,
    PositionMode,
    PositionSide,
    Side,
    SignalDirection,
    TimeInForce,
)
from trading_system.domain.models import ClosedTrade, OrderRecord, OrderRequest, Position, TradeSignal
from trading_system.execution.base import BaseExecutor
from trading_system.logging_setup import get_logger

logger = get_logger(__name__)


class DuplicateOrderError(RuntimeError):
    """Raised when a deterministic clientOrderId has already been submitted to Binance."""


class BinanceExecutor(BaseExecutor):
    """Executes orders on Binance Testnet or Live (when unlocked) via BinanceFuturesClient."""

    def __init__(
        self,
        *,
        client: BinanceFuturesClient,
        config_manager: ConfigManager,
        positions: dict[str, Position],
    ) -> None:
        self.client = client
        self.config_manager = config_manager
        self.positions = positions
        self.tracked_client_order_ids: set[str] = set()
        self.sl_replace_counter = 0

    def _position_side_for(self, direction: SignalDirection) -> PositionSide:
        cfg = self.config_manager.current
        if cfg.position_mode == PositionMode.HEDGE:
            return PositionSide.LONG if direction == SignalDirection.LONG else PositionSide.SHORT
        return PositionSide.BOTH

    async def open_position(
        self,
        signal: TradeSignal,
        quantity: Decimal,
        leverage: int,
        *,
        manual_approved: bool | None = None,
    ) -> tuple[Position, list[OrderRecord]]:
        cfg = self.config_manager.current
        sym = signal.symbol.upper()
        entry_side = Side.BUY if signal.direction == SignalDirection.LONG else Side.SELL
        close_side = Side.SELL if signal.direction == SignalDirection.LONG else Side.BUY
        pos_side = self._position_side_for(signal.direction)

        # 1. POST_ONLY LIMIT entry (timeInForce=GTX) with strict clientOrderId duplicate protection
        entry_cid = build_deterministic_client_order_id("EXEC", sym, signal.signal_id, "ENT")
        if entry_cid in self.tracked_client_order_ids:
            raise DuplicateOrderError(f"Duplicate entry order blocked for clientOrderId={entry_cid}")
        self.tracked_client_order_ids.add(entry_cid)

        await self.client.set_leverage(sym, leverage, cfg.leverage_cap)

        entry_req = OrderRequest(
            symbol=sym,
            side=entry_side,
            order_type=OrderType.LIMIT,
            quantity=quantity,
            price=Decimal(str(signal.entry_price)),
            time_in_force=TimeInForce.GTX,
            position_side=pos_side,
            client_order_id=entry_cid,
        )
        entry_resp = await self.client.place_order(
            entry_req,
            allowlist=cfg.symbol_allowlist,
            position_mode=cfg.position_mode,
        )

        # Partial fill awareness: capture actual filled quantity & avg price if exchange filled immediately
        raw_exec_qty = Decimal(str(entry_resp.get("executedQty", "0") or "0"))
        raw_avg_px = float(entry_resp.get("avgPrice", 0.0) or 0.0)
        entry_status_str = str(entry_resp.get("status", "NEW"))
        try:
            entry_status = OrderStatus(entry_status_str)
        except ValueError:
            entry_status = OrderStatus.NEW
        effective_qty = raw_exec_qty if raw_exec_qty > 0 else quantity
        effective_entry_px = raw_avg_px if raw_avg_px > 0 else signal.entry_price

        # 2. Protective SL: STOP_MARKET closePosition=true via /fapi/v1/algoOrder (NEVER mix with quantity)
        sl_cid = build_deterministic_client_order_id("EXEC", sym, signal.signal_id, "SL")
        sl_req = OrderRequest(
            symbol=sym,
            side=close_side,
            order_type=OrderType.STOP_MARKET,
            trigger_price=Decimal(str(signal.stop_loss)),
            position_side=pos_side,
            close_position=True,
            working_type="MARK_PRICE",
            price_protect=True,
            client_order_id=sl_cid,
        )
        sl_resp = await self.client.place_order(
            sl_req,
            allowlist=cfg.symbol_allowlist,
            position_mode=cfg.position_mode,
        )
        self.tracked_client_order_ids.add(sl_cid)

        # 3. Protective TP: TAKE_PROFIT_MARKET closePosition=true via /fapi/v1/algoOrder
        tp_cid = build_deterministic_client_order_id("EXEC", sym, signal.signal_id, "TP")
        tp_req = OrderRequest(
            symbol=sym,
            side=close_side,
            order_type=OrderType.TAKE_PROFIT_MARKET,
            trigger_price=Decimal(str(signal.take_profit)),
            position_side=pos_side,
            close_position=True,
            working_type="MARK_PRICE",
            price_protect=True,
            client_order_id=tp_cid,
        )
        tp_resp = await self.client.place_order(
            tp_req,
            allowlist=cfg.symbol_allowlist,
            position_mode=cfg.position_mode,
        )
        self.tracked_client_order_ids.add(tp_cid)

        pos = Position(
            position_id=f"pos_{uuid.uuid4().hex[:12]}",
            symbol=sym,
            side=signal.direction,
            position_side=pos_side,
            quantity=effective_qty,
            initial_quantity=quantity,
            entry_price=effective_entry_px,
            mark_price=effective_entry_px,
            liquidation_price=0.0,
            leverage=leverage,
            isolated_margin=float(effective_qty) * effective_entry_px / max(1, leverage),
            stop_loss=signal.stop_loss,
            take_profit=signal.take_profit,
            sl_client_order_id=sl_cid,
            tp_client_order_id=tp_cid,
            atr_at_entry=signal.atr,
            regime_at_entry=signal.regime,
            agent_votes=signal.agent_votes,
        )
        self.positions[sym] = pos

        records = [
            OrderRecord(
                client_order_id=entry_cid,
                exchange_order_id=str(entry_resp.get("orderId", "")),
                is_algo=False,
                symbol=sym,
                side=entry_side,
                order_type=OrderType.LIMIT,
                position_side=pos_side,
                status=entry_status,
                quantity=quantity,
                filled_qty=raw_exec_qty,
                price=Decimal(str(signal.entry_price)),
            ),
            OrderRecord(
                client_order_id=sl_cid,
                exchange_order_id=str(sl_resp.get("algoId", "")),
                is_algo=True,
                symbol=sym,
                side=close_side,
                order_type=OrderType.STOP_MARKET,
                position_side=pos_side,
                status=OrderStatus.NEW,
                trigger_price=Decimal(str(signal.stop_loss)),
                close_position=True,
            ),
            OrderRecord(
                client_order_id=tp_cid,
                exchange_order_id=str(tp_resp.get("algoId", "")),
                is_algo=True,
                symbol=sym,
                side=close_side,
                order_type=OrderType.TAKE_PROFIT_MARKET,
                position_side=pos_side,
                status=OrderStatus.NEW,
                trigger_price=Decimal(str(signal.take_profit)),
                close_position=True,
            ),
        ]
        return pos, records

    async def on_order_trade_update(self, order_data: dict[str, object]) -> dict[str, object]:
        """Synchronize local position quantity and ensure protective Algo SL/TP on PARTIALLY_FILLED / FILLED events."""
        sym = str(order_data.get("s", "")).upper()
        status = str(order_data.get("X", ""))
        cum_filled = Decimal(str(order_data.get("z", "0") or "0"))
        avg_px = float(order_data.get("ap", 0.0) or 0.0)
        is_reduce = bool(order_data.get("R", False))

        pos = self.positions.get(sym)
        if pos is None or is_reduce or status not in ("PARTIALLY_FILLED", "FILLED") or cum_filled <= 0:
            return {"synced": False, "symbol": sym, "status": status}

        pos.quantity = cum_filled
        if avg_px > 0:
            pos.entry_price = avg_px

        # Safety net: if a partial fill arrived before protective SL/TP was attached, attach immediately via /fapi/v1/algoOrder
        attached: list[str] = []
        cfg = self.config_manager.current
        close_side = Side.SELL if pos.side == SignalDirection.LONG else Side.BUY
        if not pos.sl_client_order_id and pos.stop_loss > 0:
            sl_cid = build_deterministic_client_order_id("EXEC", sym, pos.position_id, "SLPF")
            if sl_cid not in self.tracked_client_order_ids:
                sl_req = OrderRequest(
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
                await self.client.place_order(sl_req, allowlist=cfg.symbol_allowlist, position_mode=cfg.position_mode)
                self.tracked_client_order_ids.add(sl_cid)
                pos.sl_client_order_id = sl_cid
                attached.append("SL")

        if not pos.tp_client_order_id and pos.take_profit > 0:
            tp_cid = build_deterministic_client_order_id("EXEC", sym, pos.position_id, "TPPF")
            if tp_cid not in self.tracked_client_order_ids:
                tp_req = OrderRequest(
                    symbol=sym,
                    side=close_side,
                    order_type=OrderType.TAKE_PROFIT_MARKET,
                    trigger_price=Decimal(str(pos.take_profit)),
                    position_side=pos.position_side,
                    close_position=True,
                    working_type="MARK_PRICE",
                    price_protect=True,
                    client_order_id=tp_cid,
                )
                await self.client.place_order(tp_req, allowlist=cfg.symbol_allowlist, position_mode=cfg.position_mode)
                self.tracked_client_order_ids.add(tp_cid)
                pos.tp_client_order_id = tp_cid
                attached.append("TP")

        logger.info(
            "partial_fill_synced",
            symbol=sym,
            status=status,
            filled_qty=str(cum_filled),
            attached_protections=attached,
        )
        return {"synced": True, "symbol": sym, "filled_qty": str(cum_filled), "attached": attached}

    async def replace_stop_loss(self, position: Position, new_stop_loss: float) -> OrderRecord:
        """CRITICAL SAFETY RULE: Place the NEW stop FIRST, then cancel the OLD stop so position is NEVER unprotected."""
        cfg = self.config_manager.current
        self.sl_replace_counter += 1
        close_side = Side.SELL if position.side == SignalDirection.LONG else Side.BUY
        new_sl_cid = build_deterministic_client_order_id(
            "EXEC", position.symbol, position.position_id, "SL", attempt=self.sl_replace_counter
        )
        old_sl_cid = position.sl_client_order_id

        # Step 1: Place new SL algo order FIRST
        new_sl_req = OrderRequest(
            symbol=position.symbol,
            side=close_side,
            order_type=OrderType.STOP_MARKET,
            trigger_price=Decimal(str(new_stop_loss)),
            position_side=position.position_side,
            close_position=True,
            working_type="MARK_PRICE",
            price_protect=True,
            client_order_id=new_sl_cid,
        )
        resp = await self.client.place_order(
            new_sl_req,
            allowlist=cfg.symbol_allowlist,
            position_mode=cfg.position_mode,
        )
        self.tracked_client_order_ids.add(new_sl_cid)

        # Step 2: Only after new SL is live, cancel old SL algo order
        if old_sl_cid and old_sl_cid != new_sl_cid:
            try:
                await self.client.cancel_order(position.symbol, old_sl_cid, is_algo=True)
            except Exception as exc:
                logger.warning("old_sl_cancel_failed", symbol=position.symbol, old_cid=old_sl_cid, error=str(exc))

        position.stop_loss = new_stop_loss
        position.sl_client_order_id = new_sl_cid
        return OrderRecord(
            client_order_id=new_sl_cid,
            exchange_order_id=str(resp.get("algoId", "")),
            is_algo=True,
            symbol=position.symbol,
            side=close_side,
            order_type=OrderType.STOP_MARKET,
            position_side=position.position_side,
            status=OrderStatus.NEW,
            trigger_price=Decimal(str(new_stop_loss)),
            close_position=True,
        )

    async def reduce_position(
        self,
        position: Position,
        reduce_qty: Decimal,
        reason: str,
        max_slippage_bps: float | None = None,
    ) -> OrderRecord:
        cfg = self.config_manager.current
        close_side = Side.SELL if position.side == SignalDirection.LONG else Side.BUY
        cid = build_deterministic_client_order_id("RED", position.symbol, position.position_id, uuid.uuid4().hex[:6])

        # Use limit with slippage guard when requested, otherwise market reduce-only
        if max_slippage_bps is not None and position.mark_price > 0:
            slip = max_slippage_bps / 10_000.0
            limit_px = (
                position.mark_price * (1.0 - slip)
                if close_side == Side.SELL
                else position.mark_price * (1.0 + slip)
            )
            req = OrderRequest(
                symbol=position.symbol,
                side=close_side,
                order_type=OrderType.LIMIT,
                quantity=reduce_qty,
                price=Decimal(str(limit_px)),
                time_in_force=TimeInForce.IOC,
                position_side=position.position_side,
                reduce_only=(cfg.position_mode == PositionMode.ONE_WAY),
                client_order_id=cid,
            )
        else:
            req = OrderRequest(
                symbol=position.symbol,
                side=close_side,
                order_type=OrderType.MARKET,
                quantity=reduce_qty,
                position_side=position.position_side,
                reduce_only=(cfg.position_mode == PositionMode.ONE_WAY),
                client_order_id=cid,
            )

        resp = await self.client.place_order(
            req,
            allowlist=cfg.symbol_allowlist,
            position_mode=cfg.position_mode,
            reference_price=Decimal(str(position.mark_price)),
        )
        position.quantity = max(Decimal("0"), position.quantity - reduce_qty)
        return OrderRecord(
            client_order_id=cid,
            exchange_order_id=str(resp.get("orderId", "")),
            is_algo=False,
            symbol=position.symbol,
            side=close_side,
            order_type=req.order_type,
            position_side=position.position_side,
            status=OrderStatus.FILLED,
            quantity=reduce_qty,
            filled_qty=reduce_qty,
            reduce_only=True,
        )

    async def close_position(self, position: Position, reason: str) -> ClosedTrade:
        await self.reduce_position(position, position.quantity, reason=reason)
        await self.client.cancel_all_open_orders(position.symbol)
        self.positions.pop(position.symbol, None)
        exit_px = position.mark_price or position.entry_price
        sign = 1.0 if position.side == SignalDirection.LONG else -1.0
        gross = sign * (exit_px - position.entry_price) * float(position.initial_quantity)
        r_dist = max(1e-9, abs(position.entry_price - position.stop_loss) * float(position.initial_quantity))
        net = gross - position.fees_usdt - position.funding_usdt
        return ClosedTrade(
            trade_id=f"trd_{uuid.uuid4().hex[:12]}",
            symbol=position.symbol,
            side=position.side,
            entry_price=position.entry_price,
            exit_price=exit_px,
            quantity=float(position.initial_quantity),
            gross_pnl_usdt=gross,
            fees_usdt=position.fees_usdt,
            funding_usdt=position.funding_usdt,
            net_pnl_usdt=net,
            r_multiple=net / r_dist,
            mae_usdt=position.mae_usdt,
            mfe_usdt=position.mfe_usdt,
            slippage_bps=position.slippage_bps,
            regime_at_entry=position.regime_at_entry,
            agent_votes=position.agent_votes,
            opened_at=position.opened_at,
            exit_reason=reason,
            mode=self.client.mode,
        )

    async def cancel_all_orders(self, symbol: str | None = None) -> int:
        cfg = self.config_manager.current
        targets = [symbol.upper()] if symbol else list(cfg.symbol_allowlist)
        count = 0
        for sym in targets:
            await self.client.cancel_all_open_orders(sym)
            count += 1
        return count

    async def flatten_all(self, reason: str = "EMERGENCY_FLATTEN") -> list[ClosedTrade]:
        closed: list[ClosedTrade] = []
        for pos in list(self.positions.values()):
            closed.append(await self.close_position(pos, reason=reason))
        await self.cancel_all_orders()
        return closed
