"""Phase 8 tests: Observability, p95 slippage auto-disable, self-anomaly, alert deduplication, Dead-Man's Switch, Chaos tests."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import httpx
import pytest

from trading_system.binance.filters import ExchangeInfoCache
from trading_system.config import ConfigManager, RiskAndTradingConfig
from trading_system.domain.enums import AlertSeverity, Regime, RejectionCode, SignalDirection
from trading_system.domain.models import AccountState, TradeSignal
from trading_system.engine.pipeline import TradingEngine
from trading_system.observability.alerts import AlertDispatcher
from trading_system.observability.metrics import SlippageAndDecayMonitor, TradingMetrics


def _load_deadman_module():
    path = Path(__file__).resolve().parents[2] / "deadmans_switch" / "app.py"
    spec = importlib.util.spec_from_file_location("deadman_app", path)
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)
    return mod


def test_slippage_p95_autodisable_decay_and_self_anomaly() -> None:
    mon = SlippageAndDecayMonitor(p95_slippage_limit_bps=15.0, min_slippage_samples=10, max_orders_per_minute=5, agent_stuck_seconds=60.0)

    # 9 low slippage + 1 high -> p95 exceeds 15 bps on 10th sample
    disabled = False
    for val in [2.0, 3.0, 2.5, 4.0, 5.0, 3.0, 4.0, 6.0, 12.0, 25.0]:
        disabled, p95 = mon.record_slippage("SOLUSDT", val)
    assert disabled is True
    assert p95 > 15.0

    # Live vs backtest decay
    decayed, msg = mon.check_live_vs_backtest_decay(
        live_sharpe=0.7, backtest_sharpe=1.5, live_win_rate=0.52, backtest_win_rate=0.55
    )
    assert decayed is True
    assert "Sharpe" in msg

    # Runaway orders self-anomaly
    alert = None
    for i in range(6):
        alert = mon.record_order_submission(now_epoch=1000.0 + i)
    assert alert is not None and alert.anomaly_type == "RUNAWAY_ORDERS"

    # Stuck agent detection
    mon.record_agent_heartbeat("trend", now_epoch=1000.0)
    stuck = mon.check_stuck_agents(now_epoch=1120.0)
    assert len(stuck) == 1 and stuck[0].anomaly_type == "STUCK_AGENT"

    # Prometheus metrics exposition
    m = TradingMetrics()
    m.equity_gauge.set(12345.0)
    raw = m.render_prometheus().decode("utf-8")
    assert "trader_equity_usdt 12345.0" in raw


@pytest.mark.asyncio
async def test_alert_deduplication() -> None:
    disp = AlertDispatcher(dedupe_window_sec=60.0)
    e1 = await disp.send(AlertSeverity.WARN, "WS Drop", "Disconnected", dedupe_key="ws_drop", now_epoch=1000.0)
    e2 = await disp.send(AlertSeverity.WARN, "WS Drop", "Disconnected", dedupe_key="ws_drop", now_epoch=1020.0)
    e3 = await disp.send(AlertSeverity.WARN, "WS Drop", "Disconnected", dedupe_key="ws_drop", now_epoch=1065.0)
    assert e1 is not None
    assert e2 is None  # Deduplicated within 60s
    assert e3 is not None


@pytest.mark.asyncio
async def test_external_deadmans_switch_cancels_regular_and_algo_and_flattens() -> None:
    mod = _load_deadman_module()
    calls: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path))
        if request.url.path == "/fapi/v3/positionRisk":
            return httpx.Response(200, json=[{"symbol": "ETHUSDT", "positionAmt": "0.25"}])
        return httpx.Response(200, json={"status": "OK"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as hc:
        dms = mod.DeadManSwitchMonitor(
            auth_token="tok",
            heartbeat_interval_sec=30.0,
            max_misses=3,
            emergency_api_key="EMERG_TRADE_ONLY_KEY",
            emergency_api_secret="EMERG_SECRET",
            http_client=hc,
        )
        dms.record_heartbeat(mod.HeartbeatPayload(symbols=["BTCUSDT", "ETHUSDT"]), now_epoch=1000.0)
        # 2 misses (60s) -> should NOT fire yet
        assert await dms.check_once(now_epoch=1060.0) is None
        # 3 misses (90s) -> MUST fire!
        report = await dms.check_once(now_epoch=1095.0)
        assert report is not None and report["executed"] is True
        assert ("DELETE", "/fapi/v1/allOpenOrders") in calls
        assert ("DELETE", "/fapi/v1/algoOpenOrders") in calls
        assert ("POST", "/fapi/v1/order") in calls
        assert len(report["closed_positions"]) == 1


@pytest.mark.asyncio
async def test_chaos_clock_drift_outage_and_graceful_shutdown_no_autoflatten(
    exchange_info_cache: ExchangeInfoCache,
) -> None:
    cfg_mgr = ConfigManager(RiskAndTradingConfig())
    engine = TradingEngine(config_manager=cfg_mgr, exchange_info=exchange_info_cache)
    sig = TradeSignal(
        signal_id="chaos_sig",
        symbol="ETHUSDT",
        direction=SignalDirection.LONG,
        entry_price=3000.0,
        stop_loss=2940.0,
        take_profit=3150.0,
        atr=30.0,
        confidence=0.85,
        expected_edge_bps=50.0,
        estimated_cost_bps=11.0,
        regime=Regime.TRENDING,
    )

    # 1. Clock drift > 500ms blocks new entries
    engine.clock_monitor.update(server_time_ms=1000800, local_time_ms=1000000)
    dec_drift = engine.risk_manager.evaluate_entry(
        sig,
        engine.account,
        engine.positions,
        cfg_mgr.current,
        clock_drift_exceeded=engine.clock_monitor.is_drift_exceeded,
    )
    assert not dec_drift.approved
    assert dec_drift.rejection_code == RejectionCode.CLOCK_DRIFT_EXCEEDED

    # 2. Exchange outage blocks new entries without closing positions blindly
    dec_outage = engine.risk_manager.evaluate_entry(
        sig,
        engine.account,
        engine.positions,
        cfg_mgr.current,
        exchange_outage=True,
    )
    assert not dec_outage.approved
    assert dec_outage.rejection_code == RejectionCode.EXCHANGE_OUTAGE

    # 3. Graceful shutdown stops new signals and preserves open positions (does NOT auto-flatten)
    await engine.executor.open_position(sig, quantity=0.1, leverage=3)
    assert len(engine.positions) == 1
    shut = await engine.graceful_shutdown()
    assert shut["accepting_new_signals"] is False
    assert shut["auto_flattened"] is False
    assert shut["open_positions_preserved"] == 1
    assert len(engine.positions) == 1
