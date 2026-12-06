"""Binance USD-M Futures data feeds.

Two clients live here:

* :class:`BinanceMarketData` - public REST endpoints for klines, depth, mark
  price and exchange info.  No API key required.
* :class:`BinanceWebSocket` - combined stream consumer for
  ``kline``, ``depth20@100ms``, ``aggTrade`` and ``markPrice``.

Both accept an injectable ``httpx.AsyncClient`` so tests never touch the
network.  The websocket consumer takes a ``connector`` callback for the same
reason.

Parsing functions are kept free of I/O and covered directly by unit tests.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable
from typing import Any

import httpx

from ..config import EXEC, get_settings
from ..schemas import (
    Candle,
    MarkPrice,
    OrderBookLevel,
    OrderBookSnapshot,
    Trade,
)

log = logging.getLogger(__name__)

INTERVAL_MS: dict[str, int] = {
    "1m": 60_000,
    "3m": 180_000,
    "5m": 300_000,
    "15m": 900_000,
    "30m": 1_800_000,
    "1h": 3_600_000,
    "4h": 14_400_000,
}


# --------------------------------------------------------------------------- #
# Pure parsers (unit tested)
# --------------------------------------------------------------------------- #
def parse_kline(symbol: str, interval: str, raw: list) -> Candle:
    """Binance kline array -> Candle (REST row or WS ``k`` object)."""
    (open_time, o, h, l, c, v, close_time, qv, n_trades, tbv, *_rest) = list(raw) + [0] * 11
    return Candle(
        symbol=symbol,
        interval=interval,
        open_time=int(open_time),
        close_time=int(close_time),
        open=float(o),
        high=float(h),
        low=float(l),
        close=float(c),
        volume=float(v),
        quote_volume=float(qv or 0),
        trades=int(n_trades or 0),
        taker_buy_volume=float(tbv or 0),
        closed=True,
    )


def parse_ws_kline(payload: dict) -> Candle:
    k = payload["k"]
    return Candle(
        symbol=k["s"],
        interval=k["i"],
        open_time=int(k["t"]),
        close_time=int(k["T"]),
        open=float(k["o"]),
        high=float(k["h"]),
        low=float(k["l"]),
        close=float(k["c"]),
        volume=float(k["v"]),
        quote_volume=float(k.get("q", 0)),
        trades=int(k.get("n", 0)),
        taker_buy_volume=float(k.get("V", 0)),
        closed=bool(k.get("x", False)),
    )


def parse_depth(symbol: str, ts: int, payload: dict, levels: int = 20) -> OrderBookSnapshot:
    def side(rows: list) -> list[OrderBookLevel]:
        return [OrderBookLevel(price=float(p), qty=float(q)) for p, q in rows[:levels]]

    return OrderBookSnapshot(
        symbol=symbol,
        ts=ts,
        bids=side(payload.get("bids", payload.get("b", []))),
        asks=side(payload.get("asks", payload.get("a", []))),
    )


def parse_mark_price(payload: dict) -> MarkPrice:
    """Handles both ``markPriceUpdate`` WS events and REST premiumIndex rows."""
    sym = payload.get("s") or payload.get("symbol")
    return MarkPrice(
        symbol=sym,
        ts=int(payload.get("E") or payload.get("time") or 0),
        mark_price=float(payload.get("p") or payload.get("markPrice") or 0),
        index_price=float(payload.get("i") or payload.get("indexPrice") or 0),
        funding_rate=float(payload.get("r") or payload.get("lastFundingRate") or 0),
        next_funding_time=int(payload.get("T") or payload.get("nextFundingTime") or 0),
    )


def parse_agg_trade(payload: dict) -> Trade:
    return Trade(
        symbol=payload["s"],
        ts=int(payload["T"]),
        price=float(payload["p"]),
        qty=float(payload["q"]),
        is_buyer_maker=bool(payload["m"]),
    )


# --------------------------------------------------------------------------- #
# REST market data
# --------------------------------------------------------------------------- #
class BinanceMarketData:
    def __init__(self, client: httpx.AsyncClient | None = None, base_url: str | None = None) -> None:
        self._client = client
        self._base = base_url or get_settings().base_url
        self._owns_client = client is None

    async def _get(self, path: str, params: dict | None = None) -> Any:
        url = f"{self._base}{path}"
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=10.0)
        r = await self._client.get(url, params=params or {})
        r.raise_for_status()
        return r.json()

    async def ping(self) -> bool:
        try:
            await self._get("/fapi/v1/ping")
            return True
        except Exception as exc:  # noqa: BLE001 - feed health must never raise
            log.warning("ping failed: %s", exc)
            return False

    async def klines(
        self, symbol: str, interval: str, limit: int = 500, end_time: int | None = None
    ) -> list[Candle]:
        params: dict[str, Any] = {"symbol": symbol, "interval": interval, "limit": min(limit, 1500)}
        if end_time:
            params["endTime"] = end_time
        rows = await self._get("/fapi/v1/klines", params)
        out = [parse_kline(symbol, interval, r) for r in rows]
        # the final REST row is usually still forming; the store drops it anyway
        return out

    async def depth(self, symbol: str, limit: int = 20) -> OrderBookSnapshot:
        raw = await self._get("/fapi/v1/depth", {"symbol": symbol, "limit": limit})
        return parse_depth(symbol, int(raw.get("T", 0)), raw, limit)

    async def mark_price(self, symbol: str) -> MarkPrice:
        raw = await self._get("/fapi/v1/premiumIndex", {"symbol": symbol})
        return parse_mark_price(raw)

    async def exchange_info(self) -> dict:
        return await self._get("/fapi/v1/exchangeInfo")

    async def server_time(self) -> int:
        raw = await self._get("/fapi/v1/time")
        return int(raw["serverTime"])

    async def aclose(self) -> None:
        if self._owns_client and self._client is not None:
            await self._client.aclose()
            self._client = None


# --------------------------------------------------------------------------- #
# WebSocket consumer
# --------------------------------------------------------------------------- #
Handler = Callable[[dict], Awaitable[None]]


class BinanceWebSocket:
    """Reconnecting combined-stream consumer.

    ``on_event`` receives the raw stream payload (with ``stream`` key stripped
    by :meth:`dispatch`) so the feed layer can route by stream name.
    """

    def __init__(
        self,
        symbols: list[str],
        intervals: tuple[str, ...],
        on_event: Handler,
        ws_url: str | None = None,
    ) -> None:
        self.symbols = [s.lower() for s in symbols]
        self.intervals = intervals
        self.on_event = on_event
        self.ws_url = ws_url or get_settings().ws_url
        self._task: asyncio.Task | None = None
        self._stop = asyncio.Event()
        self.connected = False
        self.reconnects = 0
        self.last_message_ms = 0

    def streams(self) -> list[str]:
        out: list[str] = []
        for s in self.symbols:
            for iv in self.intervals:
                out.append(f"{s}@kline_{iv}")
            out.append(f"{s}@depth20@100ms")
            out.append(f"{s}@aggTrade")
            out.append(f"{s}@markPrice@1s")
        return out

    async def start(self) -> None:
        if self._task is None or self._task.done():
            self._stop.clear()
            self._task = asyncio.create_task(self._run(), name="binance-ws")

    async def stop(self) -> None:
        self._stop.set()
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass
            self._task = None

    async def _run(self) -> None:
        import websockets

        base = f"{self.ws_url}/stream?streams=" + "/".join(self.streams())
        backoff = 1.0
        while not self._stop.is_set():
            try:
                async with websockets.connect(base, ping_interval=20, ping_timeout=20) as ws:
                    self.connected = True
                    backoff = 1.0
                    log.info("ws connected (%d streams)", len(self.streams()))
                    async for msg in ws:
                        if self._stop.is_set():
                            break
                        try:
                            payload = json.loads(msg)
                        except json.JSONDecodeError:
                            continue
                        self.last_message_ms = int(asyncio.get_running_loop().time() * 1000)
                        await self.dispatch(payload)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                self.connected = False
                self.reconnects += 1
                log.warning("ws error: %s — reconnecting in %.1fs", exc, backoff)
                try:
                    await asyncio.wait_for(self._stop.wait(), timeout=backoff)
                except asyncio.TimeoutError:
                    pass
                backoff = min(backoff * 2, 30.0)
        self.connected = False

    async def dispatch(self, payload: dict) -> None:
        """Route a raw combined-stream message to ``on_event``."""
        if "stream" in payload and "data" in payload:
            payload = payload["data"]
        await self.on_event(payload)
