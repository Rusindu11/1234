"""Execution: paper fills, OMS brackets, reconciliation, dead-man switch."""

from __future__ import annotations

import asyncio

import pytest

from futures_ai.execution.binance_client import parse_order_result, parse_position, to_exchange_params
from futures_ai.execution.deadman import DeadManSwitch
from futures_ai.execution.oms import OrderManager
from futures_ai.execution.paper import PaperExchange
from futures_ai.schemas import (
    OrderRequest,
    OrderSide,
    OrderStatus,
    OrderType,
    RiskDecision,
    SizingBreakdown,
    now_ms,
)


def decision(side="LONG", qty=0.1, stop=59_400.0, tps=(61_200.0,), lev=3.0) -> RiskDecision:
    return RiskDecision(
        approved=True, symbol="BTCUSDT", side=side, qty=qty, entry_ref=60_000.0,
        stop_loss=stop, take_profits=list(tps), leverage=lev,
    )


@pytest.fixture
def ex():
    e = PaperExchange(equity=10_000)
    e.set_price("BTCUSDT", 60_000, depth_notional=5_000_000)
    return e


# --------------------------------------------------------------------------- #
# Paper exchange
# --------------------------------------------------------------------------- #
def test_market_buy_pays_taker_fee_and_slippage(ex):
    r = ex.place_order(OrderRequest(symbol="BTCUSDT", side=OrderSide.BUY, type=OrderType.MARKET, qty=0.1))
    assert r.status == OrderStatus.FILLED
    assert r.avg_price > 60_000                      # slippage against us
    assert r.fee > 0
    assert ex.fees_paid == pytest.approx(r.fee)


def test_reduce_only_on_flat_is_rejected(ex):
    r = ex.place_order(OrderRequest(symbol="BTCUSDT", side=OrderSide.SELL, type=OrderType.MARKET, qty=0.1, reduce_only=True))
    assert r.status == OrderStatus.REJECTED


def test_partial_fill_capped_by_depth():
    book = PaperExchange(equity=10_000, depth_cap_fraction=0.1)
    book.set_price("BTCUSDT", 60_000, depth_notional=10_000)
    r = book.place_order(OrderRequest(symbol="BTCUSDT", side=OrderSide.BUY, type=OrderType.MARKET, qty=1.0))
    assert r.status == OrderStatus.PARTIALLY_FILLED
    assert r.qty <= 0.1 * 10_000 / 60_000 + 1e-9


def test_stop_triggers_below_price_with_worse_fill(ex):
    ex.place_order(OrderRequest(symbol="BTCUSDT", side=OrderSide.BUY, type=OrderType.MARKET, qty=0.1))
    ex.place_order(
        OrderRequest(symbol="BTCUSDT", side=OrderSide.SELL, type=OrderType.STOP_MARKET, qty=0.1, stop_price=59_500, close_position=True)
    )
    fired = ex.tick("BTCUSDT", 59_450)
    assert fired and fired[0].status == OrderStatus.FILLED
    assert fired[0].avg_price < 59_500     # gap-through slippage
    assert "BTCUSDT" not in ex.positions


def test_take_profit_triggers_above_price(ex):
    ex.place_order(OrderRequest(symbol="BTCUSDT", side=OrderSide.BUY, type=OrderType.MARKET, qty=0.1))
    ex.place_order(
        OrderRequest(symbol="BTCUSDT", side=OrderSide.SELL, type=OrderType.TAKE_PROFIT_MARKET, qty=0.1, stop_price=61_000, close_position=True)
    )
    fired = ex.tick("BTCUSDT", 61_100)
    assert fired and ex.balance > 10_000


def test_short_stop_mirrors(ex):
    ex.place_order(OrderRequest(symbol="BTCUSDT", side=OrderSide.SELL, type=OrderType.MARKET, qty=0.1))
    ex.place_order(
        OrderRequest(symbol="BTCUSDT", side=OrderSide.BUY, type=OrderType.STOP_MARKET, qty=0.1, stop_price=60_600, close_position=True)
    )
    fired = ex.tick("BTCUSDT", 60_700)
    assert fired and "BTCUSDT" not in ex.positions


def test_funding_charged_on_notional(ex):
    ex.place_order(OrderRequest(symbol="BTCUSDT", side=OrderSide.BUY, type=OrderType.MARKET, qty=0.1))
    bal = ex.balance
    paid = ex.apply_funding("BTCUSDT", 0.0001)
    assert paid > 0 and ex.balance < bal


def test_flatten_clears_positions(ex):
    ex.place_order(OrderRequest(symbol="BTCUSDT", side=OrderSide.BUY, type=OrderType.MARKET, qty=0.1))
    ex.flatten()
    assert ex.positions == {}


# --------------------------------------------------------------------------- #
# OMS
# --------------------------------------------------------------------------- #
@pytest.mark.asyncio
async def test_execute_places_entry_and_bracket(ex):
    om = OrderManager(ex)
    rep = await om.execute(decision(), mark_price=60_000, atr=400)
    assert rep.ok and rep.entry and rep.entry.status == OrderStatus.FILLED
    assert len(rep.protective) == 2  # stop + tp
    assert "BTCUSDT" in om.positions
    orders = ex.open_orders("BTCUSDT")
    assert {o["type"] for o in orders} == {"STOP_MARKET", "TAKE_PROFIT_MARKET"}


@pytest.mark.asyncio
async def test_execute_refuses_unapproved():
    om = OrderManager(PaperExchange())
    rep = await om.execute(RiskDecision(approved=False, symbol="BTCUSDT"), 60_000, 400)
    assert not rep.ok and rep.entry is None


class _BrokenBracket(PaperExchange):
    def place_order(self, req):
        if req.type in (OrderType.STOP_MARKET, OrderType.TAKE_PROFIT_MARKET):
            raise RuntimeError("exchange down")
        return super().place_order(req)


@pytest.mark.asyncio
async def test_bracket_failure_flattens_position():
    ex = _BrokenBracket(equity=10_000)
    ex.set_price("BTCUSDT", 60_000, depth_notional=5_000_000)
    om = OrderManager(ex)
    rep = await om.execute(decision(), 60_000, 400)
    assert not rep.ok and "bracket" in rep.error
    assert not om.positions, "a naked position must never survive a bracket failure"


@pytest.mark.asyncio
async def test_exit_closes_and_clears(ex):
    om = OrderManager(ex)
    await om.execute(decision(), 60_000, 400)
    res = await om.exit("BTCUSDT", "test")
    assert res is not None
    assert "BTCUSDT" not in om.positions


@pytest.mark.asyncio
async def test_stop_move_cancels_and_replaces(ex):
    om = OrderManager(ex)
    await om.execute(decision(), 60_000, 400)
    ok = await om.update_stop("BTCUSDT", 59_800)
    assert ok
    assert om.positions["BTCUSDT"].stop_loss == 59_800
    stops = [o for o in ex.open_orders("BTCUSDT") if o["type"] == "STOP_MARKET"]
    assert stops and stops[0]["stopPrice"] == 59_800


@pytest.mark.asyncio
async def test_reconcile_reports_and_trusts_exchange(ex):
    om = OrderManager(ex)
    om.positions["BTCUSDT"] = type("P", (), {"symbol": "BTCUSDT", "side": "LONG", "qty": 0.1})()  # phantom local
    out = await om.reconcile()
    assert out["ok"]
    assert any(d["kind"] == "orphan_local" for d in out["drift"])
    assert "BTCUSDT" not in om.positions


# --------------------------------------------------------------------------- #
# Dead-man switch
# --------------------------------------------------------------------------- #
@pytest.mark.asyncio
async def test_deadman_fires_after_missed_heartbeats():
    clock = {"t": 1_000_000}
    calls = []

    async def flatten(reason):
        calls.append(reason)
        return []

    dms = DeadManSwitch(flatten, heartbeat_s=10, miss_limit=3, now_fn=lambda: clock["t"])
    dms.beat()
    clock["t"] += 35_000
    assert dms.check()
    await dms.trigger("no heartbeat")
    assert calls and dms.fired


@pytest.mark.asyncio
async def test_deadman_silent_while_beating():
    clock = {"t": 1_000_000}

    async def flatten(reason):
        return []

    dms = DeadManSwitch(flatten, heartbeat_s=10, miss_limit=3, now_fn=lambda: clock["t"])
    for _ in range(5):
        clock["t"] += 5_000
        dms.beat()
        assert not dms.check()


@pytest.mark.asyncio
async def test_deadman_calls_kill_callback():
    clock = {"t": 0}
    reasons = []

    async def flatten(reason):
        return []

    dms = DeadManSwitch(flatten, on_dead=reasons.append, heartbeat_s=5, miss_limit=2, now_fn=lambda: clock["t"])
    clock["t"] = 20_000
    await dms.trigger("x")
    assert reasons == ["x"]


# --------------------------------------------------------------------------- #
# Binance translation
# --------------------------------------------------------------------------- #
def test_to_exchange_params_market():
    p = to_exchange_params(OrderRequest(symbol="BTCUSDT", side=OrderSide.BUY, type=OrderType.MARKET, qty=0.1))
    assert p["type"] == "MARKET" and p["quantity"] == "0.1" and "price" not in p


def test_to_exchange_params_stop_market_uses_close_position():
    p = to_exchange_params(
        OrderRequest(symbol="BTCUSDT", side=OrderSide.SELL, type=OrderType.STOP_MARKET, qty=0.1, stop_price=59000, close_position=True, reduce_only=True)
    )
    assert p["closePosition"] == "true"
    assert "reduceOnly" not in p
    assert p["stopPrice"] == "59000"
    assert p["workingType"] == "MARK_PRICE"


def test_parse_order_result_averages_fills():
    raw = {
        "orderId": 7, "clientOrderId": "c1", "side": "BUY", "type": "MARKET", "status": "FILLED",
        "executedQty": "0.2", "fills": [
            {"price": "60000", "qty": "0.1", "commission": "1"},
            {"price": "60100", "qty": "0.1", "commission": "1"},
        ],
    }
    req = OrderRequest(symbol="BTCUSDT", side=OrderSide.BUY, type=OrderType.MARKET, qty=0.2)
    r = parse_order_result("BTCUSDT", raw, req)
    assert r.avg_price == pytest.approx(60050)
    assert r.fee == 2
    assert r.status == OrderStatus.FILLED


def test_parse_position_ignores_flat():
    assert parse_position({"symbol": "BTCUSDT", "positionAmt": "0"}) is None
    p = parse_position({"symbol": "BTCUSDT", "positionAmt": "-0.5", "entryPrice": "60000", "markPrice": "59000"})
    assert p and p.side == "SHORT" and p.qty == 0.5


# --------------------------------------------------------------------------- #
# bracket sanity
# --------------------------------------------------------------------------- #
@pytest.mark.asyncio
async def test_long_with_stop_above_fill_is_unwound(ex):
    """An inverted stop must never be registered as protection."""
    bad = decision(side="LONG", qty=0.1, stop=61_500.0)   # stop ABOVE entry
    om = OrderManager(ex)
    rep = await om.execute(bad, mark_price=60_000, atr=400)
    assert not rep.ok
    assert "invalid stop" in rep.error
    assert not ex.positions, "position must be unwound"
    assert not om.positions


@pytest.mark.asyncio
async def test_short_with_stop_below_fill_is_unwound(ex):
    bad = decision(side="SHORT", qty=0.1, stop=58_000.0, tps=(57_000.0,))
    om = OrderManager(ex)
    rep = await om.execute(bad, mark_price=60_000, atr=400)
    assert not rep.ok and "invalid stop" in rep.error
    assert not ex.positions
