"""End-to-end engine: full cycle, risk gating, kill switch, arm flow, backtest parity."""

from __future__ import annotations

import asyncio

import pytest

from futures_ai.audit.log import MemoryAuditLog
from futures_ai.backtest.engine import BacktestConfig, Backtester
from futures_ai.backtest.synth import SynthConfig, synthetic_candles
from futures_ai.config import Settings, override_settings
from futures_ai.execution.paper import PaperExchange
from futures_ai.runtime.engine import TradingEngine
from futures_ai.runtime.feeds import SyntheticConfig, SyntheticFeed


@pytest.mark.asyncio
async def test_full_cycle_produces_explainable_decision():
    eng = TradingEngine(symbols=("BTCUSDT",), audit=MemoryAuditLog())
    eng.feed = SyntheticFeed(
        eng.store, eng.symbols, intervals=eng.intervals, on_candle=eng.on_candle,
        cfg=SyntheticConfig(bars_per_symbol=700, seconds_per_bar=5.0, seed=5),
    )
    await eng.start()
    try:
        res = await eng.run_cycle("BTCUSDT", reason="test")
        assert res.features is not None and res.features.ready
        assert res.decision is not None
        assert res.decision.action in ("enter", "hold", "block", "exit")
        assert res.decision.explain
        assert len(res.decision.signals) == 7
        # every cycle is audited
        assert eng.audit.query(stage="meta")
    finally:
        await eng.stop()


@pytest.mark.asyncio
async def test_kill_switch_blocks_and_flattens():
    ex = PaperExchange(equity=10_000)
    ex.set_price("BTCUSDT", 60_000, depth_notional=5_000_000)
    eng = TradingEngine(symbols=("BTCUSDT",), audit=MemoryAuditLog(), exchange=ex)
    eng.feed = SyntheticFeed(
        eng.store, eng.symbols, intervals=eng.intervals, on_candle=eng.on_candle,
        cfg=SyntheticConfig(bars_per_symbol=200, seconds_per_bar=5.0),
    )
    await eng.start()
    try:
        # force a position in via the OMS
        from futures_ai.schemas import OrderRequest, OrderSide, OrderType

        ex.place_order(OrderRequest(symbol="BTCUSDT", side=OrderSide.BUY, type=OrderType.MARKET, qty=0.1))
        out = await eng.kill("drill", "tester")
        assert out["killed"] and out["positions_closed"] >= 0
        assert eng.risk.state.killed
        assert ex.positions == {}
        res = await eng.run_cycle("BTCUSDT")
        # risk rejects everything while latched
        assert res.risk is None or not res.risk.approved
    finally:
        await eng.stop()


@pytest.mark.asyncio
async def test_arm_requires_gate():
    eng = TradingEngine(symbols=("BTCUSDT",), audit=MemoryAuditLog())
    eng.feed = SyntheticFeed(eng.store, eng.symbols, intervals=eng.intervals, on_candle=eng.on_candle,
                             cfg=SyntheticConfig(bars_per_symbol=200, seconds_per_bar=5.0))
    await eng.start()
    try:
        res = await eng.arm("tester")
        assert res["armed"] is False
        assert res["gate"]["passed"] is False
    finally:
        await eng.stop()


@pytest.mark.asyncio
async def test_live_mode_never_executes_unless_armed():
    override_settings(Settings(mode="live", symbols=("BTCUSDT",)))
    ex = PaperExchange(equity=10_000)
    ex.set_price("BTCUSDT", 60_000, depth_notional=5_000_000)
    eng = TradingEngine(symbols=("BTCUSDT",), audit=MemoryAuditLog(), exchange=ex)
    eng.feed = SyntheticFeed(eng.store, eng.symbols, intervals=eng.intervals, on_candle=eng.on_candle,
                             cfg=SyntheticConfig(bars_per_symbol=700, seconds_per_bar=5.0))
    await eng.start()
    try:
        for _ in range(3):
            res = await eng.run_cycle("BTCUSDT")
            assert res.skipped.startswith("engine not armed")
            assert not eng.oms.positions if eng.oms else True
    finally:
        await eng.stop()


@pytest.mark.asyncio
async def test_feed_pushes_bars_and_engine_stays_healthy():
    eng = TradingEngine(symbols=("BTCUSDT", "ETHUSDT"), audit=MemoryAuditLog())
    eng.feed = SyntheticFeed(eng.store, eng.symbols, intervals=eng.intervals, on_candle=eng.on_candle,
                             cfg=SyntheticConfig(bars_per_symbol=200, seconds_per_bar=0.05))
    await eng.start()
    try:
        await asyncio.sleep(0.8)
        h = eng.health()
        assert h.ok
        assert h.feeds["market"]["healthy"]
        assert eng.feed_stats.get("BTCUSDT", 0) >= 1
    finally:
        await eng.stop()


def test_backtest_runs_and_reports_metrics():
    candles = synthetic_candles(SynthConfig(bars=900, seed=9))
    res = Backtester(BacktestConfig(symbols=("BTCUSDT",), warmup_bars=100)).run({"BTCUSDT": candles})
    m = res.metrics()
    assert m["signals_evaluated"] > 0
    assert m["trades"] >= 0
    assert 0 <= m["max_drawdown_pct"] <= 100
    assert m["final_equity"] > 0
    d = res.to_dict()
    assert set(d) == {"config", "metrics", "trades", "equity_curve"}


def test_backtest_equity_curve_and_trades_are_consistent():
    candles = synthetic_candles(SynthConfig(bars=1200, seed=4))
    res = Backtester(BacktestConfig(symbols=("BTCUSDT",), warmup_bars=100)).run({"BTCUSDT": candles})
    for t in res.trades:
        assert t.exit_ts >= t.entry_ts
        assert t.bars_held >= 0
        assert t.reason in ("stop", "take_profit", "time_stop")


def test_backtest_is_deterministic():
    candles = synthetic_candles(SynthConfig(bars=800, seed=2))
    a = Backtester(BacktestConfig(symbols=("BTCUSDT",))).run({"BTCUSDT": candles}).metrics()
    b = Backtester(BacktestConfig(symbols=("BTCUSDT",))).run({"BTCUSDT": candles}).metrics()
    assert a == b
