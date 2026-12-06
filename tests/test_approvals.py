"""60-second manual approval interlock."""

from __future__ import annotations

import pytest

from futures_ai.audit.log import MemoryAuditLog
from futures_ai.config import Settings, override_settings
from futures_ai.execution.paper import PaperExchange
from futures_ai.runtime.approvals import ApprovalQueue
from futures_ai.runtime.engine import TradingEngine
from futures_ai.runtime.feeds import SyntheticConfig, SyntheticFeed
from futures_ai.schemas import RiskDecision, SizingBreakdown, now_ms


def rd(qty=0.1, entry=60_000.0, stop=59_400.0) -> RiskDecision:
    return RiskDecision(
        approved=True, symbol="BTCUSDT", side="LONG", qty=qty, entry_ref=entry,
        stop_loss=stop, take_profits=[entry + 2 * (entry - stop)], leverage=3.0,
        sizing=SizingBreakdown(
            stop_distance=entry - stop, stop_distance_pct=1.0, risk_amount=50.0,
            notional=qty * entry, qty=qty, leverage=3.0, margin_required=qty * entry / 3, r_multiple_target=2.0,
        ),
    )


def test_propose_and_resolve():
    q = ApprovalQueue(ttl_s=60)
    item, why = q.propose("BTCUSDT", "LONG", rd(), 0.5)
    assert item is not None and not why
    assert item.remaining_s() in (59, 60)
    assert len(q.list_pending()) == 1
    resolved, why = q.resolve(item.id, True, "operator")
    assert resolved.status == "approved" and resolved.operator == "operator"
    assert q.list_pending() == []


def test_one_pending_per_symbol():
    q = ApprovalQueue()
    q.propose("BTCUSDT", "LONG", rd(), 0.5)
    item, why = q.propose("BTCUSDT", "LONG", rd(), 0.6)
    assert item is None and "already pending" in why


def test_queue_capacity():
    q = ApprovalQueue(max_pending=1)
    q.propose("BTCUSDT", "LONG", rd(), 0.5)
    item, why = q.propose("ETHUSDT", "SHORT", rd(), 0.5)
    assert item is None and "full" in why


def test_expiry_on_read(monkeypatch):
    q = ApprovalQueue(ttl_s=1)
    item, _ = q.propose("BTCUSDT", "LONG", rd(), 0.5)
    # simulate the clock passing the TTL by rewriting the creation time
    item.created_ms -= 5_000
    assert q.get(item.id) is None
    assert q.list_pending() == []


def test_resolve_expired_is_refused():
    q = ApprovalQueue(ttl_s=1)
    item, _ = q.propose("BTCUSDT", "LONG", rd(), 0.5)
    item.created_ms -= 5_000
    resolved, why = q.resolve(item.id, True, "operator")
    assert resolved is None or resolved.status == "expired"
    assert why


def test_to_dict_exposes_full_order_spec():
    q = ApprovalQueue()
    item, _ = q.propose("BTCUSDT", "LONG", rd(), 0.42)
    d = item.to_dict()
    for key in ("id", "symbol", "side", "qty", "entry_ref", "stop_loss", "take_profits", "leverage", "remaining_s"):
        assert key in d
    assert d["qty"] == 0.1 and d["stop_loss"] < d["entry_ref"]


# --------------------------------------------------------------------------- #
@pytest.mark.asyncio
async def test_engine_live_defers_execution_to_approval():
    override_settings(Settings(mode="live", symbols=("BTCUSDT",)))
    ex = PaperExchange(equity=10_000)
    ex.set_price("BTCUSDT", 60_000, depth_notional=5_000_000)
    eng = TradingEngine(symbols=("BTCUSDT",), audit=MemoryAuditLog(), exchange=ex)
    eng.feed = SyntheticFeed(eng.store, eng.symbols, intervals=eng.intervals, on_candle=eng.on_candle,
                             cfg=SyntheticConfig(bars_per_symbol=800, seconds_per_bar=5.0))
    await eng.start()
    try:
        assert eng.manual_approval is True
        eng.armed = True          # bypass the gate so the cycle reaches the approval step
        res = await eng.run_cycle("BTCUSDT")
        if res.risk is not None and res.risk.approved:
            assert res.execution is None
            assert "awaiting manual approval" in res.skipped
            pending = eng.pending_approvals()
            assert len(pending) == 1
            out = await eng.reject(pending[0]["id"], "tester", "not now")
            assert out["ok"]
            assert eng.pending_approvals() == []
        else:  # desk held/blocked this bar - approval path not exercised
            assert res.execution is None
    finally:
        await eng.stop()


@pytest.mark.asyncio
async def test_approve_reevaluates_risk():
    ex = PaperExchange(equity=10_000)
    ex.set_price("BTCUSDT", 60_000, depth_notional=5_000_000)
    eng = TradingEngine(symbols=("BTCUSDT",), audit=MemoryAuditLog(), exchange=ex)
    eng.feed = SyntheticFeed(eng.store, eng.symbols, intervals=eng.intervals, on_candle=eng.on_candle,
                             cfg=SyntheticConfig(bars_per_symbol=800, seconds_per_bar=5.0))
    await eng.start()
    try:
        item, _ = eng.approvals.propose("BTCUSDT", "LONG", rd(), 0.5)
        eng.risk.kill("drill")                       # state changes between request and approval
        out = await eng.approve(item.id, "tester")
        assert out["ok"] is False
        assert "risk" in out["reason"]
        assert not ex.positions
    finally:
        await eng.stop()
