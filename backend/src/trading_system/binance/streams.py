"""Binance USD-M Futures WebSocket stream manager with exponential backoff (1s-30s), listenKey keepalive, and reconnect reconciliation."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Awaitable, Callable
from typing import Any

import websockets

from trading_system.binance.client import BinanceFuturesClient
from trading_system.logging_setup import get_logger

logger = get_logger(__name__)

StreamHandler = Callable[[dict[str, Any]], Awaitable[None]]


def compute_backoff_seconds(attempt: int, base: float = 1.0, cap: float = 30.0) -> float:
    """Exponential backoff 1s -> 2s -> 4s -> 8s -> 16s -> 30s cap."""
    return min(cap, base * (2 ** max(0, attempt)))


class BinanceStreamManager:
    """Manages combined market streams (kline, aggTrade, depth, markPrice) and user data stream (incl. ALGO_UPDATE)."""

    def __init__(
        self,
        *,
        ws_base_url: str,
        client: BinanceFuturesClient,
        symbols: list[str],
        on_market_event: StreamHandler,
        on_user_event: StreamHandler,
        on_reconnected: Callable[[], Awaitable[None]] | None = None,
        on_disconnected: Callable[[str], Awaitable[None]] | None = None,
        listen_key_keepalive_sec: int = 1800,  # 30 minutes
    ) -> None:
        self.ws_base_url = ws_base_url.rstrip("/")
        self.client = client
        self.symbols = [s.lower() for s in symbols]
        self.on_market_event = on_market_event
        self.on_user_event = on_user_event
        self.on_reconnected = on_reconnected
        self.on_disconnected = on_disconnected
        self.listen_key_keepalive_sec = listen_key_keepalive_sec
        self._running = False
        self._tasks: list[asyncio.Task] = []
        self.reconnect_count = 0

    def build_market_stream_url(self) -> str:
        streams: list[str] = []
        for sym in self.symbols:
            streams.extend(
                [
                    f"{sym}@kline_1m",
                    f"{sym}@kline_5m",
                    f"{sym}@kline_15m",
                    f"{sym}@kline_1h",
                    f"{sym}@aggTrade",
                    f"{sym}@depth20@100ms",
                    f"{sym}@markPrice@1s",
                ]
            )
        return f"{self.ws_base_url}/stream?streams={'/'.join(streams)}"

    async def start(self) -> None:
        if self._running:
            return
        self._running = True
        self._tasks = [
            asyncio.create_task(self._run_market_stream(), name="binance-market-ws"),
            asyncio.create_task(self._run_user_stream(), name="binance-user-ws"),
        ]

    async def stop(self) -> None:
        self._running = False
        for t in self._tasks:
            t.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks.clear()

    async def _run_market_stream(self) -> None:
        attempt = 0
        url = self.build_market_stream_url()
        while self._running:
            try:
                async with websockets.connect(url, ping_interval=20, ping_timeout=20) as ws:
                    if attempt > 0:
                        self.reconnect_count += 1
                        logger.info("market_ws_reconnected", attempt=attempt)
                        if self.on_reconnected:
                            await self.on_reconnected()
                    attempt = 0
                    async for raw in ws:
                        if not self._running:
                            break
                        payload = json.loads(raw)
                        data = payload.get("data", payload)
                        await self.on_market_event(data)
            except asyncio.CancelledError:
                break
            except Exception as exc:
                delay = compute_backoff_seconds(attempt)
                attempt += 1
                logger.warning("market_ws_disconnected", error=str(exc), backoff_sec=delay)
                if self.on_disconnected:
                    await self.on_disconnected(f"Market WebSocket disconnected: {exc}")
                await asyncio.sleep(delay)

    async def _keepalive_loop(self) -> None:
        while self._running:
            await asyncio.sleep(self.listen_key_keepalive_sec)
            try:
                await self.client.keepalive_listen_key()
                logger.info("listen_key_keepalive_ok")
            except Exception as exc:
                logger.error("listen_key_keepalive_failed", error=str(exc))

    async def _run_user_stream(self) -> None:
        attempt = 0
        while self._running:
            keepalive_task: asyncio.Task | None = None
            try:
                listen_key = await self.client.create_listen_key()
                url = f"{self.ws_base_url}/ws/{listen_key}"
                keepalive_task = asyncio.create_task(self._keepalive_loop())
                async with websockets.connect(url, ping_interval=20, ping_timeout=20) as ws:
                    if attempt > 0:
                        self.reconnect_count += 1
                        logger.info("user_ws_reconnected", attempt=attempt)
                        if self.on_reconnected:
                            await self.on_reconnected()
                    attempt = 0
                    async for raw in ws:
                        if not self._running:
                            break
                        event = json.loads(raw)
                        # Supports ORDER_TRADE_UPDATE, ACCOUNT_UPDATE, and post-Dec-2025 ALGO_UPDATE
                        await self.on_user_event(event)
            except asyncio.CancelledError:
                break
            except Exception as exc:
                delay = compute_backoff_seconds(attempt)
                attempt += 1
                logger.warning("user_ws_disconnected", error=str(exc), backoff_sec=delay)
                await asyncio.sleep(delay)
            finally:
                if keepalive_task is not None:
                    keepalive_task.cancel()
                    await asyncio.gather(keepalive_task, return_exceptions=True)
