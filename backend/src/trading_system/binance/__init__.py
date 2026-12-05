"""Binance USD-M Futures integration package."""

from trading_system.binance.client import (
    CONDITIONAL_ORDER_TYPES,
    BinanceAPIError,
    BinanceFuturesClient,
    build_deterministic_client_order_id,
)
from trading_system.binance.filters import (
    ExchangeInfoCache,
    OrderValidationError,
    SymbolFilters,
    floor_qty,
    round_price,
)
from trading_system.binance.rate_limiter import BinanceRateLimiter, ClockSyncMonitor, RateLimitBlockedError
from trading_system.binance.reconciler import ExchangeReconciler, ReconciliationReport
from trading_system.binance.streams import BinanceStreamManager, compute_backoff_seconds

__all__ = [
    "BinanceAPIError",
    "BinanceFuturesClient",
    "BinanceRateLimiter",
    "BinanceStreamManager",
    "CONDITIONAL_ORDER_TYPES",
    "ClockSyncMonitor",
    "ExchangeInfoCache",
    "ExchangeReconciler",
    "OrderValidationError",
    "RateLimitBlockedError",
    "ReconciliationReport",
    "SymbolFilters",
    "build_deterministic_client_order_id",
    "compute_backoff_seconds",
    "floor_qty",
    "round_price",
]
