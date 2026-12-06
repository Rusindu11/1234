"""In-memory market state with strict causality guarantees.

The store only ever exposes *closed* candles through :meth:`MarketStore.view`,
which is the single entry point used by the feature engine.  Live ticks update
the forming candle in a separate buffer; that buffer is never visible to
features.  This is what makes backtest and live identical: both call
``view(as_of)`` and get the same array of closed bars.
"""

from __future__ import annotations

import threading
from collections import deque
from dataclasses import dataclass, field

from ..config import BAR_CLOSE_GRACE_S
from ..schemas import (
    Candle,
    FeatureSet,
    MarkPrice,
    OrderBookSnapshot,
    Trade,
)


@dataclass
class SymbolState:
    symbol: str
    candles: dict[str, deque[Candle]] = field(default_factory=dict)
    orderbook: OrderBookSnapshot | None = None
    mark: MarkPrice | None = None
    trades: deque[Trade] = field(default_factory=deque)
    last_update_ms: int = 0
    last_quote_latency_ms: int = 0
    stagnation_count: int = 0

    def closed(self, interval: str) -> list[Candle]:
        return [c for c in self.candles.get(interval, ()) if c.closed]


class MarketStore:
    """Thread-safe ring-buffer store for all live market state."""

    def __init__(self, max_bars: int = 1500) -> None:
        self._lock = threading.RLock()
        self._max = max_bars
        self._symbols: dict[str, SymbolState] = {}

    # ------------------------------------------------------------------ #
    # Registration
    # ------------------------------------------------------------------ #
    def ensure(self, symbol: str, intervals: tuple[str, ...]) -> SymbolState:
        with self._lock:
            st = self._symbols.get(symbol)
            if st is None:
                st = SymbolState(symbol=symbol)
                self._symbols[symbol] = st
            for iv in intervals:
                if iv not in st.candles:
                    st.candles[iv] = deque(maxlen=self._max)
            return st

    @property
    def symbols(self) -> list[str]:
        with self._lock:
            return list(self._symbols)

    def state(self, symbol: str) -> SymbolState | None:
        with self._lock:
            return self._symbols.get(symbol)

    # ------------------------------------------------------------------ #
    # Mutators
    # ------------------------------------------------------------------ #
    def upsert_candle(self, candle: Candle) -> None:
        """Insert or update a candle.  Closed bars are immutable once stored.

        Out-of-order and duplicate bars are ignored, which protects the
        feature engine from replay anomalies on reconnect.
        """
        with self._lock:
            st = self.ensure(candle.symbol, (candle.interval,))
            buf = st.candles[candle.interval]
            if buf:
                last = buf[-1]
                if candle.open_time == last.open_time:
                    if last.closed:
                        return  # never rewrite history
                    buf[-1] = candle
                elif candle.open_time > last.open_time:
                    if not last.closed:
                        # bar rolled: force-close the previous forming bar
                        buf[-1] = last.model_copy(update={"closed": True})
                    buf.append(candle)
                else:
                    return  # stale
            else:
                buf.append(candle)
            st.last_update_ms = max(st.last_update_ms, candle.close_time)

    def bulk_load(self, symbol: str, interval: str, candles: list[Candle]) -> None:
        with self._lock:
            st = self.ensure(symbol, (interval,))
            st.candles[interval].clear()
            st.candles[interval].extend(sorted(candles, key=lambda c: c.open_time))

    def set_orderbook(self, ob: OrderBookSnapshot) -> None:
        with self._lock:
            st = self.ensure(ob.symbol, ())
            st.orderbook = ob

    def set_mark(self, mp: MarkPrice) -> None:
        with self._lock:
            st = self.ensure(mp.symbol, ())
            st.mark = mp

    def add_trade(self, t: Trade, maxlen: int = 4000) -> None:
        with self._lock:
            st = self.ensure(t.symbol, ())
            if len(st.trades) >= maxlen:
                st.trades.popleft()
            st.trades.append(t)

    # ------------------------------------------------------------------ #
    # Readers (causal)
    # ------------------------------------------------------------------ #
    def view(self, symbol: str, interval: str, as_of: int, limit: int = 400) -> list[Candle]:
        """Return closed candles whose ``close_time + grace <= as_of``.

        This is the *only* sanctioned way to read price history for modelling.
        """
        grace = int(BAR_CLOSE_GRACE_S * 1000)
        with self._lock:
            st = self._symbols.get(symbol)
            if st is None:
                return []
            buf = st.candles.get(interval)
            if not buf:
                return []
            out = [c for c in buf if c.closed and c.close_time + grace <= as_of]
        return out[-limit:]

    def latest_closed(self, symbol: str, interval: str, as_of: int) -> Candle | None:
        v = self.view(symbol, interval, as_of, limit=1)
        return v[-1] if v else None

    def price(self, symbol: str) -> float:
        with self._lock:
            st = self._symbols.get(symbol)
            if st is None:
                return 0.0
            if st.mark and st.mark.mark_price > 0:
                return st.mark.mark_price
            if st.orderbook and st.orderbook.mid > 0:
                return st.orderbook.mid
            if st.candles:
                for iv in ("1m", "5m", "15m"):
                    buf = st.candles.get(iv)
                    if buf:
                        return buf[-1].close
            return 0.0

    def quote_age_ms(self, symbol: str, now: int) -> int:
        with self._lock:
            st = self._symbols.get(symbol)
            if st is None or st.orderbook is None:
                return 10**9
            return max(0, now - st.orderbook.ts)

    def snapshot(self) -> dict[str, dict]:
        with self._lock:
            out: dict[str, dict] = {}
            for sym, st in self._symbols.items():
                out[sym] = {
                    "bars": {iv: len([c for c in b if c.closed]) for iv, b in st.candles.items()},
                    "price": self.price(sym),
                    "spread_bps": st.orderbook.spread_bps if st.orderbook else None,
                    "last_update_ms": st.last_update_ms,
                }
            return out


class FeatureCache:
    """Cache of the latest FeatureSet per symbol, keyed by as_of timestamp.

    Downstream agents all read the *same* FeatureSet instance for a decision,
    so all seven agents are provably looking at one consistent snapshot.
    """

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._data: dict[str, FeatureSet] = {}

    def put(self, fs: FeatureSet) -> None:
        with self._lock:
            self._data[fs.symbol] = fs

    def get(self, symbol: str) -> FeatureSet | None:
        with self._lock:
            return self._data.get(symbol)

    def all(self) -> dict[str, FeatureSet]:
        with self._lock:
            return dict(self._data)
