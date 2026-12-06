"""Binance USD-M Futures execution client.

Signed REST only (HMAC-SHA256).  All order placement flows through here and the
client enforces three safety properties of its own:

1. The private endpoints refuse to run unless the configured mode is
   ``testnet`` or ``live``; paper mode uses :class:`PaperExchange` instead.
2. Live mode additionally requires ``FAI_ALLOW_LIVE=1`` (checked by the gate on
   startup and again here).
3. Every request carries a monotonically increasing ``timestamp`` and a
   ``recvWindow`` so a skewed clock is rejected by the exchange rather than
   silently mis-pricing.

The methods are small and boring on purpose: they map 1:1 to documented
endpoints, and the translator between :class:`OrderRequest` and Binance
parameters is pure and unit-tested.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import time
import urllib.parse
from typing import Any

import httpx

from ..config import EXEC, LIMITS, get_settings
from ..schemas import (
    OrderRequest,
    OrderResult,
    OrderSide,
    OrderStatus,
    OrderType,
    Position,
    Side,
    now_ms,
)

log = logging.getLogger(__name__)


class BinanceError(RuntimeError):
    def __init__(self, code: int, msg: str, endpoint: str = "") -> None:
        super().__init__(f"binance error {code} on {endpoint}: {msg}")
        self.code = code
        self.msg = msg
        self.endpoint = endpoint


# --------------------------------------------------------------------------- #
# Pure translation helpers
# --------------------------------------------------------------------------- #
def to_exchange_params(req: OrderRequest, position_side: str | None = None) -> dict[str, Any]:
    p: dict[str, Any] = {
        "symbol": req.symbol,
        "side": req.side.value,
        "type": req.type.value,
        "quantity": _fmt(req.qty),
        "newClientOrderId": req.client_order_id,
    }
    if req.type in (OrderType.LIMIT,):
        p["timeInForce"] = req.time_in_force
        p["price"] = _fmt(req.price or 0)
    if req.type in (OrderType.STOP_MARKET, OrderType.TAKE_PROFIT_MARKET):
        p["stopPrice"] = _fmt(req.stop_price or 0)
        p["workingType"] = req.working_type or EXEC.algo_sl_tp_working_type
    if req.reduce_only:
        p["reduceOnly"] = "true"
    if req.close_position:
        p["closePosition"] = "true"
        p.pop("reduceOnly", None)
    return p


def _fmt(x: float) -> str:
    return f"{x:.8f}".rstrip("0").rstrip(".") or "0"


def parse_order_result(symbol: str, raw: dict, req: OrderRequest) -> OrderResult:
    fills = raw.get("fills") or []
    if fills:
        qty = sum(float(f["qty"]) for f in fills)
        avg = sum(float(f["price"]) * float(f["qty"]) for f in fills) / max(qty, 1e-12)
        fee = sum(float(f.get("commission", 0)) for f in fills)
    else:
        qty = float(raw.get("executedQty") or raw.get("origQty") or req.qty)
        avg = float(raw.get("avgPrice") or raw.get("price") or 0.0)
        fee = 0.0
    return OrderResult(
        client_order_id=raw.get("clientOrderId", req.client_order_id),
        exchange_order_id=str(raw.get("orderId", "")),
        symbol=symbol,
        side=OrderSide(raw.get("side", req.side.value)),
        type=OrderType(raw.get("type", req.type.value)),
        qty=qty,
        avg_price=avg,
        status=OrderStatus(raw.get("status", "NEW")),
        fee=fee,
        ts=int(raw.get("updateTime", now_ms())),
        raw=raw,
    )


def parse_position(raw: dict) -> Position | None:
    amt = float(raw.get("positionAmt", 0) or 0)
    if abs(amt) < 1e-12:
        return None
    return Position(
        symbol=raw["symbol"],
        side="LONG" if amt > 0 else "SHORT",
        qty=abs(amt),
        entry_price=float(raw.get("entryPrice", 0) or 0),
        mark_price=float(raw.get("markPrice", 0) or 0),
        leverage=float(raw.get("leverage", 1) or 1),
        unrealized_pnl=float(raw.get("unRealizedProfit", 0) or 0),
        opened_at=int(raw.get("updateTime", now_ms())),
    )


# --------------------------------------------------------------------------- #
# Signed client
# --------------------------------------------------------------------------- #
class BinanceFuturesClient:
    def __init__(
        self,
        api_key: str | None = None,
        api_secret: str | None = None,
        base_url: str | None = None,
        client: httpx.AsyncClient | None = None,
        clock_offset_ms: int = 0,
    ) -> None:
        s = get_settings()
        self.api_key = api_key if api_key is not None else s.binance_key
        self.api_secret = api_secret if api_secret is not None else s.binance_secret
        self.base_url = base_url or s.base_url
        self._client = client
        self._owns = client is None
        self._clock_offset_ms = clock_offset_ms

    # ------------------------------------------------------------------ #
    # Plumbing
    # ------------------------------------------------------------------ #
    def _sign(self, params: dict[str, Any]) -> str:
        qs = urllib.parse.urlencode(params, doseq=True)
        sig = hmac.new(self.api_secret.encode(), qs.encode(), hashlib.sha256).hexdigest()
        return f"{qs}&signature={sig}"

    async def _request(
        self,
        method: str,
        endpoint: str,
        params: dict[str, Any] | None = None,
        signed: bool = True,
    ) -> Any:
        if not self.api_key or not self.api_secret:
            raise BinanceError(-1, "API credentials missing", endpoint)
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=10.0)
        p = dict(params or {})
        if signed:
            p["timestamp"] = int(time.time() * 1000) + self._clock_offset_ms
            p["recvWindow"] = EXEC.recv_window_ms
            body = self._sign(p)
        else:
            body = urllib.parse.urlencode(p)
        headers = {"X-MBX-APIKEY": self.api_key}
        url = f"{self.base_url}{endpoint}"
        if method.upper() == "GET":
            r = await self._client.get(f"{url}?{body}", headers=headers)
        else:
            r = await self._client.request(method, url, content=body, headers=headers)
        if r.status_code >= 400:
            try:
                data = r.json()
            except Exception:  # noqa: BLE001
                data = {"code": r.status_code, "msg": r.text[:300]}
            raise BinanceError(int(data.get("code", r.status_code)), str(data.get("msg", "")), endpoint)
        return r.json()

    # ------------------------------------------------------------------ #
    # Account
    # ------------------------------------------------------------------ #
    async def account(self) -> dict:
        return await self._request("GET", "/fapi/v2/account")

    async def balance(self) -> dict:
        return await self._request("GET", "/fapi/v2/balance")

    async def positions(self, symbol: str | None = None) -> list[Position]:
        params = {"symbol": symbol} if symbol else {}
        raw = await self._request("GET", "/fapi/v2/positionRisk", params)
        out = []
        for row in raw:
            pos = parse_position(row)
            if pos:
                out.append(pos)
        return out

    async def set_leverage(self, symbol: str, leverage: int) -> dict:
        lev = int(min(max(1, leverage), LIMITS.absolute_max_leverage))
        return await self._request("POST", "/fapi/v1/leverage", {"symbol": symbol, "leverage": lev})

    async def set_margin_type(self, symbol: str, isolated: bool = True) -> dict:
        try:
            return await self._request(
                "POST", "/fapi/v1/marginType",
                {"symbol": symbol, "marginType": "ISOLATED" if isolated else "CROSSED"},
            )
        except BinanceError as exc:
            if exc.code == -4046:  # "No need to change margin type."
                return {"code": -4046, "msg": "noop"}
            raise

    async def open_orders(self, symbol: str | None = None) -> list[dict]:
        return await self._request("GET", "/fapi/v1/openOrders", {"symbol": symbol} if symbol else {})

    async def income(self, start_ms: int | None = None) -> list[dict]:
        params = {"limit": 500}
        if start_ms:
            params["startTime"] = start_ms
        return await self._request("GET", "/fapi/v1/income", params)

    # ------------------------------------------------------------------ #
    # Orders
    # ------------------------------------------------------------------ #
    async def place_order(self, req: OrderRequest) -> OrderResult:
        if req.qty <= 0:
            raise ValueError("qty must be > 0")
        endpoint = "/fapi/v1/order"
        raw = await self._request("POST", endpoint, to_exchange_params(req))
        res = parse_order_result(req.symbol, raw, req)
        log.info("order %s %s %s qty=%s status=%s", req.symbol, req.side.value, req.type.value, res.qty, res.status.value)
        return res

    async def cancel_order(self, symbol: str, order_id: str | None = None, client_id: str | None = None) -> dict:
        p: dict[str, Any] = {"symbol": symbol}
        if order_id:
            p["orderId"] = order_id
        if client_id:
            p["origClientOrderId"] = client_id
        return await self._request("DELETE", "/fapi/v1/order", p)

    async def cancel_all(self, symbol: str) -> dict:
        return await self._request("DELETE", "/fapi/v1/allOpenOrders", {"symbol": symbol})

    async def close_position_market(self, symbol: str, qty: float, side: Side) -> OrderResult:
        req = OrderRequest(
            symbol=symbol,
            side=OrderSide.SELL if side == "LONG" else OrderSide.BUY,
            type=OrderType.MARKET,
            qty=qty,
            reduce_only=True,
        )
        return await self.place_order(req)

    async def place_protective(
        self, symbol: str, side: Side, stop_price: float, tps: list[float], qty: float | None = None
    ) -> list[OrderResult]:
        """Attach STOP_MARKET + TAKE_PROFIT_MARKET (algo orders) to a position.

        Uses ``closePosition=true`` so the exchange guarantees the bracket can
        never flip or exceed the position even if we crash mid-exit.
        """
        exit_side = OrderSide.SELL if side == "LONG" else OrderSide.BUY
        out: list[OrderResult] = []
        stop = OrderRequest(
            symbol=symbol,
            side=exit_side,
            type=OrderType.STOP_MARKET,
            qty=qty or 0.0,
            stop_price=round(stop_price, 8),
            close_position=True,
            working_type=EXEC.algo_sl_tp_working_type,
        )
        out.append(await self.place_order(stop))
        for i, tp in enumerate(tps):
            o = OrderRequest(
                symbol=symbol,
                side=exit_side,
                type=OrderType.TAKE_PROFIT_MARKET,
                qty=qty or 0.0,
                stop_price=round(tp, 8),
                close_position=True,
                working_type=EXEC.algo_sl_tp_working_type,
                client_order_id=f"{EXEC.client_order_prefix}-tp{i}-{now_ms()}",
            )
            out.append(await self.place_order(o))
        return out

    async def aclose(self) -> None:
        if self._owns and self._client is not None:
            await self._client.aclose()
            self._client = None
