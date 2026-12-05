"""Phase 1 tests: Binance filters (property-based), Algo Order API routing, timeout recovery, rate limiter, reconciler."""

from __future__ import annotations

from decimal import Decimal
import httpx
import pytest
from hypothesis import given, strategies as st

from conftest import sample_exchange_info_payload
from trading_system.binance.client import BinanceFuturesClient, build_deterministic_client_order_id
from trading_system.binance.filters import (
    ExchangeInfoCache,
    OrderValidationError,
    floor_qty,
    round_price,
)
from trading_system.binance.rate_limiter import BinanceRateLimiter, ClockSyncMonitor, RateLimitBlockedError
from trading_system.binance.reconciler import ExchangeReconciler
from trading_system.binance.streams import compute_backoff_seconds
from trading_system.domain.enums import OrderType, PositionMode, PositionSide, Side, SignalDirection, TimeInForce
from trading_system.domain.models import OrderRequest, Position


# --- Property-Based Precision Tests ---


@given(
    price=st.decimals(min_value=Decimal("0.01"), max_value=Decimal("500000"), places=6, allow_nan=False, allow_infinity=False),
    tick=st.sampled_from([Decimal("0.001"), Decimal("0.01"), Decimal("0.1"), Decimal("0.5"), Decimal("1")]),
)
def test_round_price_always_exact_tick_multiple(price: Decimal, tick: Decimal) -> None:
    rounded = round_price(price, tick)
    assert rounded % tick == 0
    assert abs(rounded - price) <= tick / 2 + Decimal("1e-9")


@given(
    qty=st.decimals(min_value=Decimal("0.00001"), max_value=Decimal("10000"), places=6, allow_nan=False, allow_infinity=False),
    step=st.sampled_from([Decimal("0.001"), Decimal("0.01"), Decimal("0.1"), Decimal("1")]),
)
def test_floor_qty_never_exceeds_input_and_exact_step(qty: Decimal, step: Decimal) -> None:
    floored = floor_qty(qty, step)
    assert floored <= qty
    assert floored % step == 0
    assert qty - floored < step


# --- Local Order Filter Validation ---


def test_filter_rejects_close_position_with_quantity(exchange_info_cache: ExchangeInfoCache) -> None:
    req = OrderRequest(
        symbol="BTCUSDT",
        side=Side.SELL,
        order_type=OrderType.STOP_MARKET,
        quantity=Decimal("0.01"),
        trigger_price=Decimal("60000"),
        close_position=True,
        client_order_id="test_sl_1",
    )
    with pytest.raises(OrderValidationError, match="closePosition"):
        exchange_info_cache.normalize_and_validate_order(req, allowlist=["BTCUSDT"])


def test_filter_rejects_non_perpetual_and_non_allowlist(exchange_info_cache: ExchangeInfoCache) -> None:
    assert exchange_info_cache.is_tradeable("BTCUSDT", ["BTCUSDT", "ETHUSDT"])
    assert not exchange_info_cache.is_tradeable("BTCUSDT_261225", ["BTCUSDT_261225"])
    assert not exchange_info_cache.is_tradeable("DOGEUSDT", ["BTCUSDT"])


def test_filter_enforces_hedge_mode_position_side(exchange_info_cache: ExchangeInfoCache) -> None:
    req = OrderRequest(
        symbol="ETHUSDT",
        side=Side.BUY,
        order_type=OrderType.LIMIT,
        quantity=Decimal("0.1"),
        price=Decimal("3000.00"),
        time_in_force=TimeInForce.GTX,
        position_side=PositionSide.BOTH,
        client_order_id="test_hedge",
    )
    with pytest.raises(OrderValidationError, match="Hedge mode"):
        exchange_info_cache.normalize_and_validate_order(
            req, allowlist=["ETHUSDT"], position_mode=PositionMode.HEDGE
        )


def test_filter_rejects_below_min_notional(exchange_info_cache: ExchangeInfoCache) -> None:
    req = OrderRequest(
        symbol="BTCUSDT",
        side=Side.BUY,
        order_type=OrderType.LIMIT,
        quantity=Decimal("0.001"),
        price=Decimal("50000.0"),  # notional 50 < 100
        time_in_force=TimeInForce.GTX,
        client_order_id="test_min_notional",
    )
    with pytest.raises(OrderValidationError, match="minNotional"):
        exchange_info_cache.normalize_and_validate_order(req, allowlist=["BTCUSDT"])


# --- REST Client: Post-Dec-2025 Algo Order Routing + Timeout Query Before Resend ---


@pytest.mark.asyncio
async def test_client_routes_limit_vs_conditional_algo_order(exchange_info_cache: ExchangeInfoCache) -> None:
    seen_requests: list[tuple[str, str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_requests.append((request.method, request.url.path, str(request.url.query)))
        if request.url.path == "/fapi/v1/order":
            return httpx.Response(200, json={"orderId": 1001, "clientOrderId": "entry_1", "status": "NEW"})
        if request.url.path == "/fapi/v1/algoOrder":
            return httpx.Response(200, json={"algoId": 2001, "clientAlgoId": "sl_1", "algoStatus": "NEW"})
        if request.url.path == "/fapi/v1/commissionRate":
            return httpx.Response(200, json={"makerCommissionRate": "0.0002", "takerCommissionRate": "0.0005"})
        return httpx.Response(200, json={})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="https://testnet.binancefuture.com") as hc:
        client = BinanceFuturesClient(
            base_url="https://testnet.binancefuture.com",
            api_key="testkey",
            api_secret="testsecret",
            exchange_info=exchange_info_cache,
            http_client=hc,
        )

        # 1. LIMIT entry -> /fapi/v1/order
        entry_req = OrderRequest(
            symbol="ETHUSDT",
            side=Side.BUY,
            order_type=OrderType.LIMIT,
            quantity=Decimal("0.05"),
            price=Decimal("3000.126"),
            time_in_force=TimeInForce.GTX,
            client_order_id="entry_1",
        )
        res_entry = await client.place_order(entry_req, allowlist=["ETHUSDT"])
        assert res_entry["_is_algo"] is False
        assert seen_requests[-1][1] == "/fapi/v1/order"
        assert "timeInForce=GTX" in seen_requests[-1][2]

        # 2. STOP_MARKET SL -> POST /fapi/v1/algoOrder with algoType=CONDITIONAL & triggerPrice & closePosition=true
        sl_req = OrderRequest(
            symbol="ETHUSDT",
            side=Side.SELL,
            order_type=OrderType.STOP_MARKET,
            trigger_price=Decimal("2950.00"),
            close_position=True,
            client_order_id="sl_1",
        )
        res_sl = await client.place_order(sl_req, allowlist=["ETHUSDT"])
        assert res_sl["_is_algo"] is True
        assert seen_requests[-1][1] == "/fapi/v1/algoOrder"
        assert "algoType=CONDITIONAL" in seen_requests[-1][2]
        assert "closePosition=true" in seen_requests[-1][2]
        assert "quantity=" not in seen_requests[-1][2]

        # 3. Commission rate uses /fapi/v1/commissionRate (NOT spot)
        fees = await client.get_commission_rate("ETHUSDT")
        assert fees["maker"] == pytest.approx(0.0002)
        assert fees["taker"] == pytest.approx(0.0005)
        assert seen_requests[-1][1] == "/fapi/v1/commissionRate"


@pytest.mark.asyncio
async def test_client_queries_by_client_order_id_on_5xx_before_resending(
    exchange_info_cache: ExchangeInfoCache,
) -> None:
    calls: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path))
        if request.method == "POST" and request.url.path == "/fapi/v1/order":
            return httpx.Response(503, text="Service Unavailable")
        if request.method == "GET" and request.url.path == "/fapi/v1/order":
            # Order actually landed on exchange before 503!
            return httpx.Response(200, json={"orderId": 999, "clientOrderId": "det_cid_1", "status": "NEW"})
        return httpx.Response(200, json={})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="https://testnet.binancefuture.com") as hc:
        client = BinanceFuturesClient(
            base_url="https://testnet.binancefuture.com",
            api_key="k",
            api_secret="s",
            exchange_info=exchange_info_cache,
            http_client=hc,
        )
        req = OrderRequest(
            symbol="ETHUSDT",
            side=Side.BUY,
            order_type=OrderType.LIMIT,
            quantity=Decimal("0.05"),
            price=Decimal("3000"),
            time_in_force=TimeInForce.GTX,
            client_order_id="det_cid_1",
        )
        res = await client.place_order(req, allowlist=["ETHUSDT"])
        assert res["orderId"] == 999
        # Must NOT have posted a duplicate second order!
        assert calls == [("POST", "/fapi/v1/order"), ("GET", "/fapi/v1/order")]


# --- Rate Limiter & Clock Drift ---


@pytest.mark.asyncio
async def test_rate_limiter_headroom_and_429_418() -> None:
    rl = BinanceRateLimiter(max_weight_1m=100, headroom_ratio=0.30)  # effective limit 70
    rl.update_from_headers({"X-MBX-USED-WEIGHT-1M": "69"})
    await rl.acquire(weight=1)
    with pytest.raises(RateLimitBlockedError):
        await rl.acquire(weight=1)

    wait_429 = rl.record_http_error(429, "10")
    assert wait_429 == 10.0
    ok, _ = rl.can_send(1)
    assert not ok

    wait_418 = rl.record_http_error(418)
    assert wait_418 >= 120.0


def test_clock_sync_and_backoff() -> None:
    cm = ClockSyncMonitor(max_drift_ms=500)
    cm.update(server_time_ms=1000200, local_time_ms=1000000)
    assert not cm.is_drift_exceeded
    cm.update(server_time_ms=1000800, local_time_ms=1000000)
    assert cm.is_drift_exceeded

    assert compute_backoff_seconds(0) == 1.0
    assert compute_backoff_seconds(1) == 2.0
    assert compute_backoff_seconds(4) == 16.0
    assert compute_backoff_seconds(5) == 30.0
    assert compute_backoff_seconds(10) == 30.0


def test_deterministic_client_order_id() -> None:
    cid1 = build_deterministic_client_order_id("EXEC", "BTCUSDT", "sig-42", "ENTRY")
    cid2 = build_deterministic_client_order_id("EXEC", "BTCUSDT", "sig-42", "ENTRY")
    cid3 = build_deterministic_client_order_id("EXEC", "BTCUSDT", "sig-42", "SL")
    assert cid1 == cid2
    assert cid1 != cid3
    assert len(cid1) <= 36


# --- Reconciler Tests ---


@pytest.mark.asyncio
async def test_reconciler_fixes_ghost_orphan_and_missing_sl(exchange_info_cache: ExchangeInfoCache) -> None:
    placed_algo_orders: list[str] = []
    canceled_orders: list[tuple[str, bool]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/fapi/v3/positionRisk":
            # Exchange has ETHUSDT open (orphan, no SL), BTCUSDT is flat (ghost locally)
            return httpx.Response(
                200,
                json=[
                    {
                        "symbol": "ETHUSDT",
                        "positionAmt": "0.500",
                        "entryPrice": "3000.0",
                        "markPrice": "3010.0",
                        "liquidationPrice": "2100.0",
                        "leverage": "3",
                        "isolatedMargin": "500.0",
                    }
                ],
            )
        if path == "/fapi/v1/openOrders":
            return httpx.Response(200, json=[{"symbol": "ETHUSDT", "clientOrderId": "stray_ord_1"}])
        if path == "/fapi/v1/openAlgoOrders":
            # No SL for ETHUSDT, plus a dangling algo order for flat SOLUSDT
            return httpx.Response(
                200,
                json=[{"symbol": "SOLUSDT", "clientAlgoId": "dangling_sl_sol", "type": "STOP_MARKET", "closePosition": "true"}],
            )
        if request.method == "POST" and path == "/fapi/v1/algoOrder":
            placed_algo_orders.append(str(request.url.query))
            return httpx.Response(200, json={"algoId": 777, "algoStatus": "NEW"})
        if request.method == "DELETE" and path == "/fapi/v1/order":
            canceled_orders.append(("order", False))
            return httpx.Response(200, json={"status": "CANCELED"})
        if request.method == "DELETE" and path == "/fapi/v1/algoOrder":
            canceled_orders.append(("algoOrder", True))
            return httpx.Response(200, json={"algoStatus": "CANCELED"})
        return httpx.Response(200, json={})

    alerts: list[tuple] = []
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="https://testnet.binancefuture.com") as hc:
        client = BinanceFuturesClient(
            base_url="https://testnet.binancefuture.com",
            api_key="k",
            api_secret="s",
            exchange_info=exchange_info_cache,
            http_client=hc,
        )
        reconciler = ExchangeReconciler(
            client=client,
            allowlist=["BTCUSDT", "ETHUSDT", "SOLUSDT"],
            alert_callback=lambda sev, title, msg: alerts.append((sev, title, msg)),
        )
        local_positions = {
            "BTCUSDT": Position(
                position_id="ghost_btc",
                symbol="BTCUSDT",
                side=SignalDirection.LONG,
                quantity=Decimal("0.01"),
                initial_quantity=Decimal("0.01"),
                entry_price=65000.0,
                mark_price=65000.0,
                liquidation_price=45000.0,
                leverage=3,
                isolated_margin=216.0,
                stop_loss=63500.0,
                take_profit=68000.0,
            )
        }
        known_ids: set[str] = set()
        report = await reconciler.reconcile(local_positions, known_ids)

        assert report.ghost_local_positions == ["BTCUSDT"]
        assert "BTCUSDT" not in local_positions
        assert report.orphan_exchange_positions == ["ETHUSDT"]
        assert "ETHUSDT" in local_positions
        assert report.missing_sl_repaired == ["ETHUSDT"]
        assert len(placed_algo_orders) == 1
        assert "type=STOP_MARKET" in placed_algo_orders[0]
        assert "closePosition=true" in placed_algo_orders[0]
        assert set(report.orphan_exchange_orders) == {"stray_ord_1", "dangling_sl_sol"}
        assert len(canceled_orders) == 2
        assert len(alerts) >= 4
