"""Binance rate-limit weight tracking (30% headroom), 429/418 handling, and clock-drift guard."""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass

from trading_system.config import HARD_MAX_CLOCK_DRIFT_MS


class RateLimitBlockedError(RuntimeError):
    """Raised when rate-limit headroom or HTTP 429/418 ban prevents a request."""


@dataclass
class RateLimitState:
    used_weight_1m: int = 0
    max_weight_1m: int = 2400
    order_count_10s: int = 0
    max_orders_10s: int = 300
    order_count_1m: int = 0
    max_orders_1m: int = 1200
    ban_until_epoch: float = 0.0
    headroom_ratio: float = 0.30  # Keep 30% headroom

    @property
    def effective_weight_limit(self) -> int:
        return int(self.max_weight_1m * (1.0 - self.headroom_ratio))

    @property
    def effective_order_10s_limit(self) -> int:
        return int(self.max_orders_10s * (1.0 - self.headroom_ratio))

    @property
    def effective_order_1m_limit(self) -> int:
        return int(self.max_orders_1m * (1.0 - self.headroom_ratio))


class BinanceRateLimiter:
    """Tracks Binance USD-M Futures IP weight and order rate limits with 30% safety headroom."""

    def __init__(self, max_weight_1m: int = 2400, headroom_ratio: float = 0.30) -> None:
        self.state = RateLimitState(max_weight_1m=max_weight_1m, headroom_ratio=headroom_ratio)
        self._lock = asyncio.Lock()

    def update_from_headers(self, headers: dict[str, str]) -> None:
        lower = {k.lower(): v for k, v in headers.items()}
        if "x-mbx-used-weight-1m" in lower:
            self.state.used_weight_1m = int(lower["x-mbx-used-weight-1m"])
        if "x-mbx-order-count-10s" in lower:
            self.state.order_count_10s = int(lower["x-mbx-order-count-10s"])
        if "x-mbx-order-count-1m" in lower:
            self.state.order_count_1m = int(lower["x-mbx-order-count-1m"])

    def record_http_error(self, status_code: int, retry_after_header: str | None = None) -> float:
        """Handle 429 (rate limit warning) and 418 (IP ban). Returns backoff seconds."""
        now = time.time()
        retry_after = float(retry_after_header) if retry_after_header and retry_after_header.isdigit() else None
        if status_code == 418:
            wait = retry_after if retry_after is not None else 120.0
            self.state.ban_until_epoch = max(self.state.ban_until_epoch, now + wait)
            return wait
        if status_code == 429:
            wait = retry_after if retry_after is not None else 15.0
            self.state.ban_until_epoch = max(self.state.ban_until_epoch, now + wait)
            return wait
        return 0.0

    def can_send(self, weight: int = 1, is_order: bool = False) -> tuple[bool, str]:
        now = time.time()
        if now < self.state.ban_until_epoch:
            remaining = round(self.state.ban_until_epoch - now, 1)
            return False, f"Rate limit cooldown/ban active for {remaining}s"
        if self.state.used_weight_1m + weight > self.state.effective_weight_limit:
            return (
                False,
                f"IP weight headroom exceeded ({self.state.used_weight_1m}+{weight} > {self.state.effective_weight_limit})",
            )
        if is_order:
            if self.state.order_count_10s + 1 > self.state.effective_order_10s_limit:
                return False, "10s order rate limit headroom exceeded"
            if self.state.order_count_1m + 1 > self.state.effective_order_1m_limit:
                return False, "1m order rate limit headroom exceeded"
        return True, "OK"

    async def acquire(self, weight: int = 1, is_order: bool = False) -> None:
        async with self._lock:
            ok, reason = self.can_send(weight=weight, is_order=is_order)
            if not ok:
                raise RateLimitBlockedError(reason)
            self.state.used_weight_1m += weight
            if is_order:
                self.state.order_count_10s += 1
                self.state.order_count_1m += 1


class ClockSyncMonitor:
    """Tracks local-vs-Binance server clock offset; drift > 500ms pauses new entries."""

    def __init__(self, max_drift_ms: int = HARD_MAX_CLOCK_DRIFT_MS) -> None:
        self.max_drift_ms = max_drift_ms
        self.offset_ms: int = 0
        self.last_drift_ms: int = 0
        self.last_sync_epoch: float = 0.0

    def update(self, server_time_ms: int, local_time_ms: int | None = None) -> int:
        local = local_time_ms if local_time_ms is not None else int(time.time() * 1000)
        self.offset_ms = server_time_ms - local
        self.last_drift_ms = abs(self.offset_ms)
        self.last_sync_epoch = time.time()
        return self.last_drift_ms

    @property
    def is_drift_exceeded(self) -> bool:
        return self.last_drift_ms > self.max_drift_ms

    def synced_timestamp_ms(self) -> int:
        return int(time.time() * 1000) + self.offset_ms
