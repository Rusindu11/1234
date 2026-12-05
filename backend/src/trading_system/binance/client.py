"""Async Binance USD-M Futures REST client supporting post-Dec-2025 Algo Order API for conditional orders.

Verified against Binance USD-M Futures API changelog (effective 2025-12-09):
- Regular LIMIT / MARKET orders -> POST/PUT/DELETE/GET /fapi/v1/order, GET /fapi/v1/openOrders, DELETE /fapi/v1/allOpenOrders
- Conditional orders (STOP_MARKET, TAKE_PROFIT_MARKET, STOP, TAKE_PROFIT, TRAILING_STOP_MARKET)
  -> POST/DELETE/GET /fapi/v1/algoOrder (algoType=CONDITIONAL, triggerPrice, clientAlgoId),
     GET /fapi/v1/openAlgoOrders, DELETE /fapi/v1/algoOpenOrders
  Sending conditional orders to /fapi/v1/order fails with -4120 STOP_ORDER_SWITCH_ALGO.
"""

from __future__ import annotations

import hashlib
import hmac
import urllib.parse
from decimal import Decimal
from typing import Any

import httpx

from trading_system.binance.filters import ExchangeInfoCache, OrderValidationError
from trading_system.binance.rate_limiter import BinanceRateLimiter, ClockSyncMonitor
from trading_system.config import HARD_MAX_LEVERAGE, HARD_MAX_RECV_WINDOW_MS
from trading_system.domain.enums import MarginType, OrderType, PositionMode, Side, TradingMode
from trading_system.domain.models import OrderRequest
from trading_system.logging_setup import get_logger

logger = get_logger(__name__)

CONDITIONAL_ORDER_TYPES = {
    OrderType.STOP_MARKET,
    OrderType.TAKE_PROFIT_MARKET,
    OrderType.STOP,
    OrderType.TAKE_PROFIT,
    OrderType.TRAILING_STOP_MARKET,
}


class BinanceAPIError(RuntimeError):
    def __init__(self, status_code: int, code: int | None, message: str) -> None:
        self.status_code = status_code
        self.code = code
        self.message = message
        super().__init__(f"Binance API error HTTP {status_code} (code={code}): {message}")


def build_deterministic_client_order_id(
    prefix: str,
    symbol: str,
    signal_id: str,
    leg: str,
    attempt: int = 0,
) -> str:
    """Generate a deterministic <=36-char Binance clientOrderId / clientAlgoId."""
    digest = hashlib.sha256(f"{prefix}:{symbol}:{signal_id}:{leg}:{attempt}".encode()).hexdigest()[:16]
    clean_sym = symbol.upper()[:8]
    clean_leg = leg.upper()[:4]
    return f"AI_{clean_sym}_{clean_leg}_{digest}"[:36]


class BinanceFuturesClient:
    """Async USD-M Futures REST client with filters, deterministic IDs, timeout recovery, and Algo API routing."""

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str = "",
        api_secret: str = "",
        mode: TradingMode = TradingMode.TESTNET,
        recv_window_ms: int = 5000,
        rate_limiter: BinanceRateLimiter | None = None,
        clock_monitor: ClockSyncMonitor | None = None,
        exchange_info: ExchangeInfoCache | None = None,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        if recv_window_ms > HARD_MAX_RECV_WINDOW_MS:
            raise ValueError(f"recvWindow must be <= {HARD_MAX_RECV_WINDOW_MS}ms")
        self.base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._api_secret = api_secret
        self.mode = mode
        self.recv_window_ms = recv_window_ms
        self.rate_limiter = rate_limiter or BinanceRateLimiter()
        self.clock_monitor = clock_monitor or ClockSyncMonitor()
        self.exchange_info = exchange_info or ExchangeInfoCache()
        self._client = http_client or httpx.AsyncClient(base_url=self.base_url, timeout=10.0)
        self._owns_client = http_client is None
        self.exchange_outage_detected = False

    async def close(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    def _sign_params(self, params: dict[str, Any]) -> str:
        clean = {k: v for k, v in params.items() if v is not None}
        clean["timestamp"] = self.clock_monitor.synced_timestamp_ms()
        clean["recvWindow"] = self.recv_window_ms
        query = urllib.parse.urlencode(clean)
        signature = hmac.new(
            self._api_secret.encode("utf-8"),
            query.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        return f"{query}&signature={signature}"

    async def _request(
        self,
        method: str,
        path: str,
        params: dict[str, Any] | None = None,
        *,
        signed: bool = False,
        weight: int = 1,
        is_order: bool = False,
        base_url_override: str | None = None,
    ) -> Any:
        await self.rate_limiter.acquire(weight=weight, is_order=is_order)
        headers: dict[str, str] = {}
        if self._api_key:
            headers["X-MBX-APIKEY"] = self._api_key

        host = (base_url_override or self.base_url).rstrip("/")
        url = f"{host}{path}"
        req_params = dict(params or {})
        if signed:
            query = self._sign_params(req_params)
            url = f"{host}{path}?{query}"
            req_params = None

        try:
            resp = await self._client.request(method, url, params=req_params, headers=headers)
        except (httpx.TimeoutException, httpx.NetworkError) as exc:
            self.exchange_outage_detected = True
            logger.error("binance_network_error", method=method, path=path, error=str(exc))
            raise

        self.rate_limiter.update_from_headers(dict(resp.headers))

        if resp.status_code in (429, 418):
            wait = self.rate_limiter.record_http_error(resp.status_code, resp.headers.get("Retry-After"))
            logger.warning("binance_rate_limit_hit", status=resp.status_code, wait_sec=wait)
            raise BinanceAPIError(resp.status_code, None, f"Rate limited; backoff {wait}s")

        if resp.status_code >= 500:
            self.exchange_outage_detected = True
            raise BinanceAPIError(resp.status_code, None, resp.text)

        self.exchange_outage_detected = False

        if resp.status_code >= 400:
            code = None
            msg = resp.text
            try:
                data = resp.json()
                code = data.get("code")
                msg = data.get("msg", resp.text)
            except Exception:
                pass
            raise BinanceAPIError(resp.status_code, code, msg)

        return resp.json()

    # --- Market & Metadata Endpoints ---

    async def sync_clock(self) -> int:
        data = await self._request("GET", "/fapi/v1/time", weight=1)
        drift = self.clock_monitor.update(int(data["serverTime"]))
        if self.clock_monitor.is_drift_exceeded:
            logger.warning("clock_drift_exceeded", drift_ms=drift)
        return drift

    async def refresh_exchange_info(self, allowlist: list[str] | None = None) -> int:
        data = await self._request("GET", "/fapi/v1/exchangeInfo", weight=1)
        return self.exchange_info.load_from_exchange_info(data, allowlist=allowlist)

    async def get_commission_rate(self, symbol: str) -> dict[str, float]:
        """Fetch USD-M Futures commission rate from /fapi/v1/commissionRate (NOT spot endpoint)."""
        data = await self._request(
            "GET",
            "/fapi/v1/commissionRate",
            {"symbol": symbol.upper()},
            signed=True,
            weight=20,
        )
        return {
            "maker": float(data["makerCommissionRate"]),
            "taker": float(data["takerCommissionRate"]),
        }

    async def get_klines(
        self,
        symbol: str,
        interval: str,
        limit: int = 500,
        start_time: int | None = None,
        end_time: int | None = None,
    ) -> list[list[Any]]:
        params: dict[str, Any] = {"symbol": symbol.upper(), "interval": interval, "limit": limit}
        if start_time is not None:
            params["startTime"] = start_time
        if end_time is not None:
            params["endTime"] = end_time
        return await self._request("GET", "/fapi/v1/klines", params, weight=5)

    async def get_mark_price(self, symbol: str) -> dict[str, Any]:
        return await self._request("GET", "/fapi/v1/premiumIndex", {"symbol": symbol.upper()}, weight=1)

    async def get_open_interest(self, symbol: str) -> dict[str, Any]:
        return await self._request("GET", "/fapi/v1/openInterest", {"symbol": symbol.upper()}, weight=1)

    # --- Account & Boot Configuration ---

    async def set_margin_type(self, symbol: str, margin_type: MarginType = MarginType.ISOLATED) -> dict[str, Any]:
        try:
            return await self._request(
                "POST",
                "/fapi/v1/marginType",
                {"symbol": symbol.upper(), "marginType": margin_type.value},
                signed=True,
                weight=1,
            )
        except BinanceAPIError as exc:
            # -4046: No need to change margin type (already ISOLATED)
            if exc.code == -4046:
                return {"msg": "already_set"}
            raise

    async def set_leverage(self, symbol: str, leverage: int, leverage_cap: int) -> dict[str, Any]:
        effective = min(leverage, leverage_cap, HARD_MAX_LEVERAGE)
        if effective < 1:
            raise ValueError("Leverage must be >= 1")
        return await self._request(
            "POST",
            "/fapi/v1/leverage",
            {"symbol": symbol.upper(), "leverage": effective},
            signed=True,
            weight=1,
        )

    async def set_position_mode(self, mode: PositionMode) -> dict[str, Any]:
        dual = "true" if mode == PositionMode.HEDGE else "false"
        try:
            return await self._request(
                "POST",
                "/fapi/v1/positionSide/dual",
                {"dualSidePosition": dual},
                signed=True,
                weight=1,
            )
        except BinanceAPIError as exc:
            # -4059: No need to change position side
            if exc.code == -4059:
                return {"msg": "already_set"}
            raise

    async def bootstrap_symbols(
        self,
        allowlist: list[str],
        leverage_cap: int,
        position_mode: PositionMode = PositionMode.ONE_WAY,
    ) -> dict[str, Any]:
        """Boot sequence: sync clock, load exchangeInfo, set position mode, ISOLATED margin, and leverage cap."""
        drift = await self.sync_clock()
        count = await self.refresh_exchange_info(allowlist=allowlist)
        await self.set_position_mode(position_mode)
        configured: list[str] = []
        for sym in allowlist:
            if not self.exchange_info.is_tradeable(sym, allowlist):
                continue
            await self.set_margin_type(sym, MarginType.ISOLATED)
            await self.set_leverage(sym, leverage_cap, leverage_cap)
            configured.append(sym)
        return {"clock_drift_ms": drift, "loaded_symbols": count, "configured": configured}

    async def get_positions(self, symbol: str | None = None) -> list[dict[str, Any]]:
        params = {"symbol": symbol.upper()} if symbol else {}
        return await self._request("GET", "/fapi/v3/positionRisk", params, signed=True, weight=5)

    async def get_account(self) -> dict[str, Any]:
        return await self._request("GET", "/fapi/v3/account", {}, signed=True, weight=5)

    async def check_api_key_permissions(self) -> dict[str, Any]:
        """Verify API key safety for LIVE via https://api.binance.com/sapi/v1/account/apiRestrictions."""
        sapi_host = "https://api.binance.com" if self.mode == TradingMode.LIVE else self.base_url
        data = await self._request(
            "GET",
            "/sapi/v1/account/apiRestrictions",
            {},
            signed=True,
            weight=1,
            base_url_override=sapi_host,
        )
        withdraw_on = bool(data.get("enableWithdrawals", True))
        ip_restricted = bool(data.get("ipRestrict", False))
        futures_on = bool(data.get("enableFutures", False))
        safe = (not withdraw_on) and ip_restricted and futures_on
        return {
            "safe_for_live": safe,
            "enableWithdrawals": withdraw_on,
            "ipRestrict": ip_restricted,
            "enableFutures": futures_on,
        }

    # --- User Data Stream ListenKey ---

    async def create_listen_key(self) -> str:
        data = await self._request("POST", "/fapi/v1/listenKey", {}, signed=False, weight=1)
        return str(data["listenKey"])

    async def keepalive_listen_key(self) -> None:
        await self._request("PUT", "/fapi/v1/listenKey", {}, signed=False, weight=1)

    # --- Orders: Regular (/fapi/v1/order) + Conditional Algo (/fapi/v1/algoOrder) ---

    @staticmethod
    def is_conditional_order(order_type: OrderType) -> bool:
        return order_type in CONDITIONAL_ORDER_TYPES

    async def place_order(
        self,
        order: OrderRequest,
        *,
        allowlist: list[str],
        position_mode: PositionMode = PositionMode.ONE_WAY,
        reference_price: Decimal | None = None,
    ) -> dict[str, Any]:
        """Validate locally, route LIMIT/MARKET to /fapi/v1/order and conditionals to /fapi/v1/algoOrder.

        On timeout or 5xx, queries by clientOrderId / clientAlgoId before deciding whether to resend.
        """
        norm = self.exchange_info.normalize_and_validate_order(
            order,
            allowlist=allowlist,
            position_mode=position_mode,
            reference_price=reference_price,
        )

        is_algo = self.is_conditional_order(norm.order_type)
        if is_algo:
            path = "/fapi/v1/algoOrder"
            params: dict[str, Any] = {
                "algoType": "CONDITIONAL",
                "symbol": norm.symbol,
                "side": norm.side.value,
                "type": norm.order_type.value,
                "clientAlgoId": norm.client_order_id,
                "workingType": norm.working_type,
                "priceProtect": "true" if norm.price_protect else "false",
            }
            if position_mode == PositionMode.HEDGE:
                params["positionSide"] = norm.position_side.value
            if norm.trigger_price is not None:
                params["triggerPrice"] = str(norm.trigger_price)
            if norm.price is not None:
                params["price"] = str(norm.price)
            if norm.close_position:
                params["closePosition"] = "true"
            else:
                params["quantity"] = str(norm.quantity)
                if norm.reduce_only and position_mode == PositionMode.ONE_WAY:
                    params["reduceOnly"] = "true"
        else:
            path = "/fapi/v1/order"
            params = {
                "symbol": norm.symbol,
                "side": norm.side.value,
                "type": norm.order_type.value,
                "quantity": str(norm.quantity),
                "newClientOrderId": norm.client_order_id,
                "newOrderRespType": "RESULT",
            }
            if position_mode == PositionMode.HEDGE:
                params["positionSide"] = norm.position_side.value
            if norm.price is not None:
                params["price"] = str(norm.price)
            if norm.time_in_force is not None:
                params["timeInForce"] = norm.time_in_force.value
            if norm.reduce_only and position_mode == PositionMode.ONE_WAY:
                params["reduceOnly"] = "true"

        try:
            result = await self._request("POST", path, params, signed=True, weight=1, is_order=True)
            return {**result, "_is_algo": is_algo}
        except (httpx.TimeoutException, BinanceAPIError) as exc:
            is_retryable = isinstance(exc, httpx.TimeoutException) or (
                isinstance(exc, BinanceAPIError) and exc.status_code >= 500
            )
            if not is_retryable:
                raise
            # Query by deterministic clientOrderId / clientAlgoId before ever resending
            existing = await self.query_order_by_client_id(norm.symbol, norm.client_order_id, is_algo=is_algo)
            if existing is not None:
                logger.info(
                    "order_recovered_after_timeout",
                    symbol=norm.symbol,
                    client_order_id=norm.client_order_id,
                    is_algo=is_algo,
                )
                return {**existing, "_is_algo": is_algo}
            # Not found on exchange -> safe to resend once with same deterministic clientOrderId
            result = await self._request("POST", path, params, signed=True, weight=1, is_order=True)
            return {**result, "_is_algo": is_algo}

    async def amend_limit_order(
        self,
        *,
        symbol: str,
        side: Side,
        client_order_id: str,
        new_price: Decimal,
        new_qty: Decimal,
        allowlist: list[str],
    ) -> dict[str, Any]:
        """PUT /fapi/v1/order amends LIMIT orders ONLY."""
        sf = self.exchange_info.get(symbol)
        if not self.exchange_info.is_tradeable(symbol, allowlist):
            raise OrderValidationError(f"Symbol {symbol} not tradeable")
        params = {
            "symbol": symbol.upper(),
            "side": side.value,
            "origClientOrderId": client_order_id,
            "price": str(new_price),
            "quantity": str(new_qty),
        }
        # Local validation via tick/step checks
        from trading_system.binance.filters import floor_qty, round_price

        params["price"] = str(round_price(new_price, sf.tick_size))
        params["quantity"] = str(floor_qty(new_qty, sf.step_size))
        return await self._request("PUT", "/fapi/v1/order", params, signed=True, weight=1, is_order=True)

    async def query_order_by_client_id(
        self,
        symbol: str,
        client_order_id: str,
        *,
        is_algo: bool = False,
    ) -> dict[str, Any] | None:
        try:
            if is_algo:
                return await self._request(
                    "GET",
                    "/fapi/v1/algoOrder",
                    {"symbol": symbol.upper(), "clientAlgoId": client_order_id},
                    signed=True,
                    weight=1,
                )
            return await self._request(
                "GET",
                "/fapi/v1/order",
                {"symbol": symbol.upper(), "origClientOrderId": client_order_id},
                signed=True,
                weight=1,
            )
        except BinanceAPIError as exc:
            if exc.code in (-2013, -4003, -4118):  # Order does not exist
                return None
            raise

    async def cancel_order(
        self,
        symbol: str,
        client_order_id: str,
        *,
        is_algo: bool = False,
    ) -> dict[str, Any]:
        if is_algo:
            return await self._request(
                "DELETE",
                "/fapi/v1/algoOrder",
                {"symbol": symbol.upper(), "clientAlgoId": client_order_id},
                signed=True,
                weight=1,
            )
        return await self._request(
            "DELETE",
            "/fapi/v1/order",
            {"symbol": symbol.upper(), "origClientOrderId": client_order_id},
            signed=True,
            weight=1,
        )

    async def cancel_all_open_orders(self, symbol: str) -> dict[str, Any]:
        """Cancel BOTH regular open orders (/fapi/v1/allOpenOrders) AND conditional algo orders (/fapi/v1/algoOpenOrders)."""
        sym = symbol.upper()
        reg = await self._request("DELETE", "/fapi/v1/allOpenOrders", {"symbol": sym}, signed=True, weight=1)
        algo = await self._request("DELETE", "/fapi/v1/algoOpenOrders", {"symbol": sym}, signed=True, weight=1)
        return {"regular": reg, "algo": algo}

    async def get_open_orders(self, symbol: str | None = None) -> list[dict[str, Any]]:
        params = {"symbol": symbol.upper()} if symbol else {}
        return await self._request("GET", "/fapi/v1/openOrders", params, signed=True, weight=5)

    async def get_open_algo_orders(self, symbol: str | None = None) -> list[dict[str, Any]]:
        params = {"symbol": symbol.upper()} if symbol else {}
        return await self._request("GET", "/fapi/v1/openAlgoOrders", params, signed=True, weight=5)

    async def get_open_interest(self, symbol: str) -> dict[str, Any]:
        """Fetch live Open Interest for a USD-M Futures perpetual contract."""
        return await self._request("GET", "/fapi/v1/openInterest", {"symbol": symbol.upper()}, signed=False, weight=1)

    async def get_premium_index(self, symbol: str) -> dict[str, Any]:
        """Fetch live markPrice, indexPrice, and lastFundingRate (used for Futures Basis)."""
        return await self._request("GET", "/fapi/v1/premiumIndex", {"symbol": symbol.upper()}, signed=False, weight=1)

    async def get_long_short_ratio(self, symbol: str, period: str = "5m") -> list[dict[str, Any]]:
        """Fetch global Long/Short account ratio for positioning analysis."""
        return await self._request(
            "GET",
            "/futures/data/globalLongShortAccountRatio",
            {"symbol": symbol.upper(), "period": period, "limit": 1},
            signed=False,
            weight=1,
        )
