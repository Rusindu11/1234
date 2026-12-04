"""Standalone External Dead-Man's Switch Monitor.

Runs on an independent host/provider from the trading VPS.
- Trading engine sends POST /heartbeat every 30s.
- After 3 consecutive misses (90s without heartbeat), triggers emergency_flatten():
  uses a RESTRICTED emergency API key (trade-only, NO withdrawals, IP-whitelisted)
  to cancel ALL regular orders (/fapi/v1/allOpenOrders) AND conditional algo orders
  (/fapi/v1/algoOpenOrders) per symbol, then flattens any open USD-M positions.
- Note: A read-only key CANNOT perform emergency cancellations or position flattening.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import os
import time
import urllib.parse
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import Any

import httpx
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel


class HeartbeatPayload(BaseModel):
    mode: str = "TESTNET"
    symbols: list[str] = ["BTCUSDT", "ETHUSDT", "SOLUSDT"]
    open_positions: int = 0
    timestamp: str = ""


class DeadManSwitchMonitor:
    def __init__(
        self,
        *,
        auth_token: str,
        heartbeat_interval_sec: float = 30.0,
        max_misses: int = 3,
        binance_base_url: str = "https://testnet.binancefuture.com",
        emergency_api_key: str = "",
        emergency_api_secret: str = "",
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self.auth_token = auth_token
        self.heartbeat_interval_sec = heartbeat_interval_sec
        self.max_misses = max_misses
        self.binance_base_url = binance_base_url.rstrip("/")
        self.emergency_api_key = emergency_api_key
        self.emergency_api_secret = emergency_api_secret
        self._client = http_client

        self.armed: bool = False
        self.last_heartbeat_epoch: float | None = None
        self.tracked_symbols: list[str] = ["BTCUSDT", "ETHUSDT", "SOLUSDT"]
        self.triggered_count: int = 0
        self.last_trigger_report: dict[str, Any] | None = None

    def record_heartbeat(self, payload: HeartbeatPayload, now_epoch: float | None = None) -> dict[str, Any]:
        self.armed = True
        self.last_heartbeat_epoch = now_epoch if now_epoch is not None else time.time()
        if payload.symbols:
            self.tracked_symbols = [s.upper() for s in payload.symbols]
        return {
            "status": "ok",
            "armed": self.armed,
            "received_at": datetime.now(timezone.utc).isoformat(),
            "deadline_sec": self.heartbeat_interval_sec * self.max_misses,
        }

    def missed_heartbeats(self, now_epoch: float | None = None) -> int:
        if not self.armed or self.last_heartbeat_epoch is None:
            return 0
        now = now_epoch if now_epoch is not None else time.time()
        elapsed = max(0.0, now - self.last_heartbeat_epoch)
        return int(elapsed // self.heartbeat_interval_sec)

    def _sign(self, params: dict[str, Any]) -> str:
        clean = {k: v for k, v in params.items() if v is not None}
        clean["timestamp"] = int(time.time() * 1000)
        clean["recvWindow"] = 5000
        query = urllib.parse.urlencode(clean)
        sig = hmac.new(self.emergency_api_secret.encode(), query.encode(), hashlib.sha256).hexdigest()
        return f"{query}&signature={sig}"

    async def _signed_req(self, client: httpx.AsyncClient, method: str, path: str, params: dict[str, Any]) -> Any:
        url = f"{self.binance_base_url}{path}?{self._sign(params)}"
        resp = await client.request(method, url, headers={"X-MBX-APIKEY": self.emergency_api_key})
        resp.raise_for_status()
        return resp.json()

    async def trigger_emergency_flatten(self) -> dict[str, Any]:
        """Cancel regular + algo orders per symbol and close all open positions with reduce-only MARKET orders."""
        if not self.emergency_api_key or not self.emergency_api_secret:
            report = {"executed": False, "error": "Emergency trade-only API key not configured"}
            self.last_trigger_report = report
            return report

        owns = self._client is None
        client = self._client or httpx.AsyncClient(timeout=10.0)
        canceled_symbols: list[str] = []
        closed_positions: list[dict[str, Any]] = []
        errors: list[str] = []
        try:
            # 1. Cancel all regular open orders AND conditional algo open orders per symbol
            for sym in self.tracked_symbols:
                try:
                    await self._signed_req(client, "DELETE", "/fapi/v1/allOpenOrders", {"symbol": sym})
                    await self._signed_req(client, "DELETE", "/fapi/v1/algoOpenOrders", {"symbol": sym})
                    canceled_symbols.append(sym)
                except Exception as exc:
                    errors.append(f"cancel {sym}: {exc}")

            # 2. Fetch open positions and close each with reduceOnly MARKET
            positions = await self._signed_req(client, "GET", "/fapi/v3/positionRisk", {})
            for pos in positions:
                amt = float(pos.get("positionAmt", 0))
                if amt == 0:
                    continue
                sym = str(pos["symbol"]).upper()
                side = "SELL" if amt > 0 else "BUY"
                try:
                    await self._signed_req(
                        client,
                        "POST",
                        "/fapi/v1/order",
                        {
                            "symbol": sym,
                            "side": side,
                            "type": "MARKET",
                            "quantity": str(abs(amt)),
                            "reduceOnly": "true",
                        },
                    )
                    closed_positions.append({"symbol": sym, "side": side, "qty": abs(amt)})
                except Exception as exc:
                    errors.append(f"close {sym}: {exc}")

            self.triggered_count += 1
            self.armed = False  # Disarm after firing until engine recovers and sends new heartbeats
            report = {
                "executed": True,
                "canceled_symbols": canceled_symbols,
                "closed_positions": closed_positions,
                "errors": errors,
                "triggered_at": datetime.now(timezone.utc).isoformat(),
            }
            self.last_trigger_report = report
            return report
        finally:
            if owns:
                await client.aclose()

    async def check_once(self, now_epoch: float | None = None) -> dict[str, Any] | None:
        if self.missed_heartbeats(now_epoch=now_epoch) >= self.max_misses:
            return await self.trigger_emergency_flatten()
        return None


monitor = DeadManSwitchMonitor(
    auth_token=os.getenv("DEADMAN_AUTH_TOKEN", "dev-deadman-token"),
    heartbeat_interval_sec=float(os.getenv("DEADMAN_HEARTBEAT_INTERVAL_SEC", "30")),
    max_misses=int(os.getenv("DEADMAN_MAX_MISSES", "3")),
    binance_base_url=os.getenv("BINANCE_EMERGENCY_BASE_URL", "https://testnet.binancefuture.com"),
    emergency_api_key=os.getenv("BINANCE_EMERGENCY_API_KEY", ""),
    emergency_api_secret=os.getenv("BINANCE_EMERGENCY_API_SECRET", ""),
)


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    async def loop() -> None:
        while True:
            await asyncio.sleep(5.0)
            await monitor.check_once()

    task = asyncio.create_task(loop())
    try:
        yield
    finally:
        task.cancel()


app = FastAPI(title="External Dead-Man's Switch", version="1.0.0", lifespan=_lifespan)


@app.post("/heartbeat")
async def receive_heartbeat(payload: HeartbeatPayload, authorization: str | None = Header(default=None)) -> dict[str, Any]:
    if authorization != f"Bearer {monitor.auth_token}":
        raise HTTPException(status_code=401, detail="Unauthorized heartbeat")
    return monitor.record_heartbeat(payload)


@app.get("/status")
async def status() -> dict[str, Any]:
    return {
        "armed": monitor.armed,
        "missed_heartbeats": monitor.missed_heartbeats(),
        "max_misses": monitor.max_misses,
        "triggered_count": monitor.triggered_count,
        "last_trigger_report": monitor.last_trigger_report,
    }
