"""Abstract Executor interface shared across Live, Testnet, Paper, and Backtest."""

from __future__ import annotations

from abc import ABC, abstractmethod
from decimal import Decimal

from trading_system.domain.models import ClosedTrade, OrderRecord, Position, TradeSignal


class BaseExecutor(ABC):
    """Single execution contract swapped between BinanceExecutor (Testnet/Live) and SimulatedExecutor (Paper/Backtest)."""

    @abstractmethod
    async def open_position(
        self,
        signal: TradeSignal,
        quantity: Decimal,
        leverage: int,
        *,
        manual_approved: bool | None = None,
    ) -> tuple[Position, list[OrderRecord]]:
        """Submit POST_ONLY LIMIT entry + protective SL and TP orders."""

    @abstractmethod
    async def replace_stop_loss(self, position: Position, new_stop_loss: float) -> OrderRecord:
        """Safe SL replacement: ALWAYS place the new stop FIRST, then cancel the old stop."""

    @abstractmethod
    async def reduce_position(
        self,
        position: Position,
        reduce_qty: Decimal,
        reason: str,
        max_slippage_bps: float | None = None,
    ) -> OrderRecord:
        """Reduce an open position via reduce-only order."""

    @abstractmethod
    async def close_position(self, position: Position, reason: str) -> ClosedTrade:
        """Close full position and cancel associated resting/algo orders."""

    @abstractmethod
    async def cancel_all_orders(self, symbol: str | None = None) -> int:
        """Cancel all open regular and algo orders."""

    @abstractmethod
    async def flatten_all(self, reason: str = "EMERGENCY_FLATTEN") -> list[ClosedTrade]:
        """Close all open positions and cancel all orders."""
