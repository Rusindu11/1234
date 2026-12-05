"""SimulatedExecutor shared by Paper mode and Backtest engine (identical code path to live)."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from decimal import Decimal

from trading_system.domain.enums import (
    OrderStatus,
    OrderType,
    PositionSide,
    Side,
    SignalDirection,
    TradingMode,
)
from trading_system.domain.models import AccountState, Candle, ClosedTrade, OrderRecord, Position, TradeSignal
from trading_system.execution.base import BaseExecutor


class SimulatedExecutor(BaseExecutor):
    """Realistic USD-M Futures simulator with maker/taker fees, slippage, funding, SL/TP, and MAE/MFE tracking."""

    def __init__(
        self,
        *,
        account: AccountState,
        maker_fee_rate: float = 0.0002,
        taker_fee_rate: float = 0.0005,
        slippage_bps: float = 2.0,
        mode: TradingMode = TradingMode.PAPER,
    ) -> None:
        self.account = account
        self.maker_fee_rate = maker_fee_rate
        self.taker_fee_rate = taker_fee_rate
        self.slippage_bps = slippage_bps
        self.mode = mode
        self.positions: dict[str, Position] = {}
        self.orders: list[OrderRecord] = []
        self.closed_trades: list[ClosedTrade] = []
        self._manual_flags: dict[str, bool | None] = {}

    def _apply_slippage(self, price: float, side: Side, is_maker: bool) -> float:
        if is_maker:
            return price
        slip = self.slippage_bps / 10_000.0
        return price * (1.0 + slip) if side == Side.BUY else price * (1.0 - slip)

    async def open_position(
        self,
        signal: TradeSignal,
        quantity: Decimal,
        leverage: int,
        *,
        manual_approved: bool | None = None,
    ) -> tuple[Position, list[OrderRecord]]:
        sym = signal.symbol.upper()
        entry_side = Side.BUY if signal.direction == SignalDirection.LONG else Side.SELL
        close_side = Side.SELL if signal.direction == SignalDirection.LONG else Side.BUY
        # POST_ONLY LIMIT -> maker fill at signal entry price
        fill_price = self._apply_slippage(signal.entry_price, entry_side, is_maker=True)
        notional = float(quantity) * fill_price
        entry_fee = notional * self.maker_fee_rate
        margin = notional / max(1, leverage)

        self.account.equity_usdt -= entry_fee
        self.account.used_margin_usdt += margin
        self.account.available_balance_usdt = max(0.0, self.account.equity_usdt - self.account.used_margin_usdt)

        liq_buffer = max(0.005, (1.0 / max(1, leverage)) - 0.005)
        liq_price = (
            fill_price * (1.0 - liq_buffer)
            if signal.direction == SignalDirection.LONG
            else fill_price * (1.0 + liq_buffer)
        )

        existing = self.positions.get(sym)
        if existing is not None and existing.side == signal.direction:
            # Proper scale-in merge: never overwrite/delete an existing winning position or leak margin
            old_qty_f = float(existing.quantity)
            add_qty_f = float(quantity)
            total_qty = existing.quantity + quantity
            total_qty_f = max(1e-12, float(total_qty))
            weighted_entry = (existing.entry_price * old_qty_f + fill_price * add_qty_f) / total_qty_f
            existing.entry_price = weighted_entry
            existing.mark_price = fill_price
            existing.quantity = total_qty
            existing.initial_quantity = existing.initial_quantity + quantity
            existing.isolated_margin += margin
            existing.fees_usdt += entry_fee
            # Keep the tighter protective stop-loss (never loosen SL)
            if existing.side == SignalDirection.LONG:
                existing.stop_loss = max(existing.stop_loss, signal.stop_loss)
            else:
                existing.stop_loss = min(existing.stop_loss, signal.stop_loss)
            existing.take_profit = signal.take_profit
            pos = existing
            sl_cid = existing.sl_client_order_id or f"SIM_{sym}_SL_{uuid.uuid4().hex[:8]}"
            tp_cid = existing.tp_client_order_id or f"SIM_{sym}_TP_{uuid.uuid4().hex[:8]}"
            ent_cid = f"SIM_{sym}_SCL_{uuid.uuid4().hex[:8]}"
            recs = [
                OrderRecord(
                    client_order_id=ent_cid,
                    exchange_order_id=ent_cid,
                    is_algo=False,
                    symbol=sym,
                    side=entry_side,
                    order_type=OrderType.LIMIT,
                    status=OrderStatus.FILLED,
                    quantity=quantity,
                    filled_qty=quantity,
                    price=Decimal(str(fill_price)),
                    avg_fill_price=Decimal(str(fill_price)),
                    fee_usdt=entry_fee,
                )
            ]
            self.orders.extend(recs)
            return pos, recs

        sl_cid = f"SIM_{sym}_SL_{uuid.uuid4().hex[:8]}"
        tp_cid = f"SIM_{sym}_TP_{uuid.uuid4().hex[:8]}"
        ent_cid = f"SIM_{sym}_ENT_{uuid.uuid4().hex[:8]}"

        pos = Position(
            position_id=f"simpos_{uuid.uuid4().hex[:10]}",
            symbol=sym,
            side=signal.direction,
            position_side=PositionSide.BOTH,
            quantity=quantity,
            initial_quantity=quantity,
            entry_price=fill_price,
            mark_price=fill_price,
            liquidation_price=liq_price,
            leverage=leverage,
            isolated_margin=margin,
            stop_loss=signal.stop_loss,
            take_profit=signal.take_profit,
            sl_client_order_id=sl_cid,
            tp_client_order_id=tp_cid,
            atr_at_entry=signal.atr,
            regime_at_entry=signal.regime,
            fees_usdt=entry_fee,
            slippage_bps=0.0,
            agent_votes=signal.agent_votes,
            opened_at=signal.created_at,
        )
        self.positions[sym] = pos
        self._manual_flags[pos.position_id] = manual_approved

        recs = [
            OrderRecord(
                client_order_id=ent_cid,
                exchange_order_id=ent_cid,
                is_algo=False,
                symbol=sym,
                side=entry_side,
                order_type=OrderType.LIMIT,
                status=OrderStatus.FILLED,
                quantity=quantity,
                filled_qty=quantity,
                price=Decimal(str(fill_price)),
                avg_fill_price=Decimal(str(fill_price)),
                fee_usdt=entry_fee,
            ),
            OrderRecord(
                client_order_id=sl_cid,
                exchange_order_id=sl_cid,
                is_algo=True,
                symbol=sym,
                side=close_side,
                order_type=OrderType.STOP_MARKET,
                status=OrderStatus.NEW,
                trigger_price=Decimal(str(signal.stop_loss)),
                close_position=True,
            ),
            OrderRecord(
                client_order_id=tp_cid,
                exchange_order_id=tp_cid,
                is_algo=True,
                symbol=sym,
                side=close_side,
                order_type=OrderType.TAKE_PROFIT_MARKET,
                status=OrderStatus.NEW,
                trigger_price=Decimal(str(signal.take_profit)),
                close_position=True,
            ),
        ]
        self.orders.extend(recs)
        return pos, recs

    async def replace_stop_loss(self, position: Position, new_stop_loss: float) -> OrderRecord:
        close_side = Side.SELL if position.side == SignalDirection.LONG else Side.BUY
        new_cid = f"SIM_{position.symbol}_SL_{uuid.uuid4().hex[:8]}"
        position.stop_loss = new_stop_loss
        position.sl_client_order_id = new_cid
        rec = OrderRecord(
            client_order_id=new_cid,
            exchange_order_id=new_cid,
            is_algo=True,
            symbol=position.symbol,
            side=close_side,
            order_type=OrderType.STOP_MARKET,
            status=OrderStatus.NEW,
            trigger_price=Decimal(str(new_stop_loss)),
            close_position=True,
        )
        self.orders.append(rec)
        return rec

    async def reduce_position(
        self,
        position: Position,
        reduce_qty: Decimal,
        reason: str,
        max_slippage_bps: float | None = None,
    ) -> OrderRecord:
        actual_qty = min(position.quantity, reduce_qty)
        close_side = Side.SELL if position.side == SignalDirection.LONG else Side.BUY
        fill_px = self._apply_slippage(position.mark_price, close_side, is_maker=False)
        sign = 1.0 if position.side == SignalDirection.LONG else -1.0
        pnl = sign * (fill_px - position.entry_price) * float(actual_qty)
        fee = float(actual_qty) * fill_px * self.taker_fee_rate

        position.realized_pnl += pnl
        position.fees_usdt += fee
        position.slippage_bps = max(position.slippage_bps, self.slippage_bps)

        released_margin = position.isolated_margin * (float(actual_qty) / max(1e-12, float(position.quantity)))
        position.isolated_margin = max(0.0, position.isolated_margin - released_margin)
        position.quantity -= actual_qty

        self.account.equity_usdt += pnl - fee
        self.account.used_margin_usdt = max(0.0, self.account.used_margin_usdt - released_margin)
        self.account.available_balance_usdt = max(0.0, self.account.equity_usdt - self.account.used_margin_usdt)
        self.account.peak_equity_usdt = max(self.account.peak_equity_usdt, self.account.equity_usdt)

        rec = OrderRecord(
            client_order_id=f"SIM_RED_{uuid.uuid4().hex[:8]}",
            is_algo=False,
            symbol=position.symbol,
            side=close_side,
            order_type=OrderType.MARKET,
            status=OrderStatus.FILLED,
            quantity=actual_qty,
            filled_qty=actual_qty,
            avg_fill_price=Decimal(str(fill_px)),
            reduce_only=True,
            fee_usdt=fee,
        )
        self.orders.append(rec)
        return rec

    async def close_position(
        self,
        position: Position,
        reason: str,
        *,
        exit_price: float | None = None,
        closed_at: datetime | None = None,
    ) -> ClosedTrade:
        close_side = Side.SELL if position.side == SignalDirection.LONG else Side.BUY
        base_px = exit_price if exit_price is not None else position.mark_price
        fill_px = self._apply_slippage(base_px, close_side, is_maker=False)
        sign = 1.0 if position.side == SignalDirection.LONG else -1.0
        rem_pnl = sign * (fill_px - position.entry_price) * float(position.quantity)
        fee = float(position.quantity) * fill_px * self.taker_fee_rate

        total_gross = position.realized_pnl + rem_pnl
        total_fees = position.fees_usdt + fee
        net_pnl = total_gross - total_fees - position.funding_usdt

        self.account.equity_usdt += rem_pnl - fee
        self.account.used_margin_usdt = max(0.0, self.account.used_margin_usdt - position.isolated_margin)
        self.account.available_balance_usdt = max(0.0, self.account.equity_usdt - self.account.used_margin_usdt)
        self.account.peak_equity_usdt = max(self.account.peak_equity_usdt, self.account.equity_usdt)
        self.account.daily_pnl_usdt = self.account.equity_usdt - self.account.day_start_equity_usdt

        self.positions.pop(position.symbol, None)
        risk_denom = max(1e-9, abs(position.entry_price - position.stop_loss) * float(position.initial_quantity))
        trade = ClosedTrade(
            trade_id=f"simtrd_{uuid.uuid4().hex[:10]}",
            symbol=position.symbol,
            side=position.side,
            entry_price=position.entry_price,
            exit_price=fill_px,
            quantity=float(position.initial_quantity),
            gross_pnl_usdt=total_gross,
            fees_usdt=total_fees,
            funding_usdt=position.funding_usdt,
            net_pnl_usdt=net_pnl,
            r_multiple=net_pnl / risk_denom,
            mae_usdt=position.mae_usdt,
            mfe_usdt=position.mfe_usdt,
            slippage_bps=max(position.slippage_bps, self.slippage_bps),
            regime_at_entry=position.regime_at_entry,
            agent_votes=position.agent_votes,
            opened_at=position.opened_at,
            closed_at=closed_at or datetime.now(timezone.utc),
            exit_reason=reason,
            mode=self.mode,
            manual_approved=self._manual_flags.pop(position.position_id, None),
        )
        self.closed_trades.append(trade)
        return trade

    def apply_funding(self, symbol: str, funding_rate: float) -> float:
        """Apply funding payment/charge to open position (positive rate: longs pay shorts)."""
        pos = self.positions.get(symbol.upper())
        if pos is None:
            return 0.0
        notional = float(pos.quantity) * pos.mark_price
        # Positive cost means trader paid funding
        cost = notional * funding_rate if pos.side == SignalDirection.LONG else -notional * funding_rate
        pos.funding_usdt += cost
        self.account.equity_usdt -= cost
        self.account.available_balance_usdt = max(0.0, self.account.equity_usdt - self.account.used_margin_usdt)
        return cost

    async def on_candle_update(self, candle: Candle) -> ClosedTrade | None:
        """Update mark price, MAE/MFE, and evaluate conservative SL/TP/liquidation hits within a candle."""
        pos = self.positions.get(candle.symbol.upper())
        if pos is None:
            return None

        pos.mark_price = candle.close
        sign = 1.0 if pos.side == SignalDirection.LONG else -1.0
        qty_f = float(pos.quantity)

        # Conservative intrabar excursion tracking
        favorable_px = candle.high if pos.side == SignalDirection.LONG else candle.low
        adverse_px = candle.low if pos.side == SignalDirection.LONG else candle.high
        pos.mfe_usdt = max(pos.mfe_usdt, sign * (favorable_px - pos.entry_price) * qty_f)
        pos.mae_usdt = min(pos.mae_usdt, sign * (adverse_px - pos.entry_price) * qty_f)
        pos.unrealized_pnl = sign * (candle.close - pos.entry_price) * qty_f

        ts = datetime.fromtimestamp(candle.close_time / 1000.0, tz=timezone.utc)

        # Conservative ordering: check liquidation -> SL -> TP (worst case first)
        if pos.side == SignalDirection.LONG:
            if candle.low <= pos.liquidation_price:
                return await self.close_position(pos, "LIQUIDATION", exit_price=pos.liquidation_price, closed_at=ts)
            if candle.low <= pos.stop_loss:
                reason = "PROFIT_LOCK_TRAIL" if pos.stop_loss > pos.entry_price else "STOP_LOSS"
                return await self.close_position(pos, reason, exit_price=pos.stop_loss, closed_at=ts)
            if candle.high >= pos.take_profit:
                return await self.close_position(pos, "TAKE_PROFIT", exit_price=pos.take_profit, closed_at=ts)
        else:
            if candle.high >= pos.liquidation_price:
                return await self.close_position(pos, "LIQUIDATION", exit_price=pos.liquidation_price, closed_at=ts)
            if candle.high >= pos.stop_loss:
                reason = "PROFIT_LOCK_TRAIL" if pos.stop_loss < pos.entry_price else "STOP_LOSS"
                return await self.close_position(pos, reason, exit_price=pos.stop_loss, closed_at=ts)
            if candle.low <= pos.take_profit:
                return await self.close_position(pos, "TAKE_PROFIT", exit_price=pos.take_profit, closed_at=ts)
        return None

    async def cancel_all_orders(self, symbol: str | None = None) -> int:
        count = 0
        for o in self.orders:
            if o.status == OrderStatus.NEW and (symbol is None or o.symbol == symbol.upper()):
                o.status = OrderStatus.CANCELED
                count += 1
        return count

    async def flatten_all(self, reason: str = "EMERGENCY_FLATTEN") -> list[ClosedTrade]:
        closed: list[ClosedTrade] = []
        for pos in list(self.positions.values()):
            closed.append(await self.close_position(pos, reason=reason))
        await self.cancel_all_orders()
        return closed
