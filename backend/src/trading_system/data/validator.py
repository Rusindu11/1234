"""Market data validator: rejects malformed candles, detects gaps for backfill, and pauses on stale data."""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timezone

from trading_system.domain.models import Candle

INTERVAL_MS: dict[str, int] = {
    "1m": 60_000,
    "5m": 300_000,
    "15m": 900_000,
    "1h": 3_600_000,
    "4h": 14_400_000,
}


@dataclass
class DataValidationResult:
    valid: bool
    reason: str = "OK"
    gap_start_ms: int | None = None
    gap_end_ms: int | None = None
    missing_bars: int = 0


class MarketDataValidator:
    """Validates incoming OHLCV candles, detects gaps, and monitors feed staleness."""

    def __init__(self, stale_multiplier: float = 2.5) -> None:
        self._last_close_ms: dict[tuple[str, str], int] = {}
        self.stale_multiplier = stale_multiplier

    @staticmethod
    def validate_candle(candle: Candle, *, require_closed: bool = True) -> tuple[bool, str]:
        if require_closed and not candle.is_closed:
            return False, "Unclosed candle rejected (no-lookahead policy)"

        vals = [candle.open, candle.high, candle.low, candle.close, candle.volume]
        if any(math.isnan(v) or math.isinf(v) for v in vals):
            return False, "Candle contains NaN or Inf"

        if candle.open <= 0 or candle.high <= 0 or candle.low <= 0 or candle.close <= 0:
            return False, "Candle prices must be strictly positive"

        if candle.volume < 0:
            return False, "Candle volume cannot be negative"

        if candle.high < max(candle.open, candle.close) or candle.low > min(candle.open, candle.close):
            return False, "Candle OHLC consistency violated (high/low bounds)"

        if candle.high < candle.low:
            return False, "Candle high < low"

        if candle.close_time <= candle.open_time:
            return False, "Candle close_time must be > open_time"

        return True, "OK"

    def ingest_and_check_gap(self, candle: Candle, *, require_closed: bool = True) -> DataValidationResult:
        ok, reason = self.validate_candle(candle, require_closed=require_closed)
        if not ok:
            return DataValidationResult(valid=False, reason=reason)

        key = (candle.symbol.upper(), candle.interval)
        step_ms = INTERVAL_MS.get(candle.interval, 60_000)
        prev_close = self._last_close_ms.get(key)

        gap_start = None
        gap_end = None
        missing = 0
        if prev_close is not None:
            if candle.open_time < prev_close - 1000:
                return DataValidationResult(valid=False, reason="Out-of-order/duplicate historical candle")
            delta = candle.open_time - prev_close
            if delta > step_ms * 1.5:
                missing = max(1, int(round(delta / step_ms)))
                gap_start = prev_close + 1
                gap_end = candle.open_time - 1

        self._last_close_ms[key] = candle.close_time
        return DataValidationResult(
            valid=True,
            reason="GAP_DETECTED" if missing > 0 else "OK",
            gap_start_ms=gap_start,
            gap_end_ms=gap_end,
            missing_bars=missing,
        )

    def is_stale(self, symbol: str, interval: str, now: datetime | None = None) -> bool:
        key = (symbol.upper(), interval)
        last_close = self._last_close_ms.get(key)
        if last_close is None:
            return True
        now_ms = int((now or datetime.now(timezone.utc)).timestamp() * 1000)
        step_ms = INTERVAL_MS.get(interval, 60_000)
        return (now_ms - last_close) > int(step_ms * self.stale_multiplier)
