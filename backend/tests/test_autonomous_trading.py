"""End-to-end tests for AutonomousTrader: auto history bootstrap, auto ML training, 24/7 auto execution, and API controls."""

from __future__ import annotations

from pathlib import Path

import pyotp
import pytest
from fastapi.testclient import TestClient

from trading_system.api.main import create_app
from trading_system.api.state import _default_exchange_info
from trading_system.config import ConfigManager, Settings
from trading_system.domain.enums import ExecutionMode, TradingMode
from trading_system.engine.autonomous import AutonomousTrader
from trading_system.engine.pipeline import TradingEngine


@pytest.mark.asyncio
async def test_autonomous_bootstrap_ml_train_and_auto_scan_cycle() -> None:
    engine = TradingEngine(config_manager=ConfigManager(), exchange_info=_default_exchange_info())
    auto = AutonomousTrader(engine, paper_tick_seconds=60.0)

    boot = await auto.bootstrap_history_and_train_ml()
    assert set(boot["symbols"]) == {"BTCUSDT", "ETHUSDT", "SOLUSDT"}
    assert len(engine.candle_buffers[("ETHUSDT", "15m")]) >= 200
    assert boot["trained_models"]

    engine.account.execution_mode = ExecutionMode.AUTO
    cycle = await auto.step_paper_once()
    assert len(cycle) == 3
    assert auto.status()["ticks_processed"] == 3

    # KillSwitch immediately halts autonomous trading
    engine.kill_switch.trigger_manual("operator", "emergency_test")
    cycle_halted = await auto.step_paper_once()
    assert cycle_halted == []
    assert "Kill Switch" in auto.status()["last_action"]


def test_auto_trading_api_start_status_stop_and_live_guard(tmp_path: Path) -> None:
    settings = Settings(
        require_https=False,
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'auto.db'}",
        apk_storage_dir=str(tmp_path / "apks"),
    )
    app = create_app(settings=settings)
    with TestClient(app) as client:
        st = app.state.ctx
        totp = pyotp.TOTP(st.admin_totp_secret).now()
        login = client.post(
            "/api/v1/auth/login",
            json={"username": st.admin_username, "password": "ChangeMeStrongPass!2026", "totp_code": totp},
        )
        assert login.status_code == 200
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

        # Start 100% auto trading in PAPER mode (1 click, no Go-Live Gate blocker)
        r_start = client.post("/api/v1/auto-trading/start", headers=headers, json={})
        assert r_start.status_code == 200
        data = r_start.json()
        assert data["running"] is True
        assert data["execution_mode"] == "AUTO"
        assert data["bootstrapped"] is True

        # Dashboard reflects auto_trading status
        dash = client.get("/api/v1/dashboard", headers=headers).json()
        assert dash["auto_trading"]["running"] is True

        # Stop auto trading cleanly
        r_stop = client.post("/api/v1/auto-trading/stop", headers=headers)
        assert r_stop.status_code == 200
        assert r_stop.json()["running"] is False
        assert r_stop.json()["execution_mode"] == "MANUAL_APPROVAL"

        # Safety invariant: LIVE mode STILL cannot enable AUTO without Go-Live Gate + 2FA
        st.engine.account.mode = TradingMode.LIVE
        r_live_denied = client.post("/api/v1/auto-trading/start", headers=headers, json={"totp_code": totp})
        assert r_live_denied.status_code == 403


@pytest.mark.asyncio
async def test_ai_actively_takes_profit_on_peak_exhaustion_and_locks_breakeven() -> None:
    from decimal import Decimal
    from trading_system.domain.enums import Regime, SignalDirection
    from trading_system.domain.models import Candle, TradeSignal

    engine = TradingEngine(config_manager=ConfigManager(), exchange_info=_default_exchange_info())
    engine.account.execution_mode = ExecutionMode.AUTO

    # Seed 25 rising candles so RSI > 75 (peak exhaustion!)
    px = 3000.0
    t0 = 1_750_000_000_000
    for i in range(25):
        o = px
        c = px * 1.004
        engine.candle_buffers.setdefault(("ETHUSDT", "15m"), []).append(
            Candle(
                symbol="ETHUSDT",
                interval="15m",
                open_time=t0 + i * 900_000,
                close_time=t0 + (i + 1) * 900_000 - 1,
                open=round(o, 4),
                high=round(c * 1.001, 4),
                low=round(o * 0.999, 4),
                close=round(c, 4),
                volume=1200.0,
                is_closed=True,
            )
        )
        px = c

    # Open a LONG position below current price so it's strongly in profit
    entry_px = round(px * 0.985, 4)
    sig = TradeSignal(
        signal_id="profit_test_1",
        symbol="ETHUSDT",
        direction=SignalDirection.LONG,
        entry_price=entry_px,
        stop_loss=round(entry_px * 0.98, 4),
        take_profit=round(entry_px * 1.05, 4),
        atr=20.0,
        confidence=0.80,
        expected_edge_bps=40.0,
        estimated_cost_bps=10.0,
        regime=Regime.TRENDING,
    )
    pos, _ = await engine.executor.open_position(sig, Decimal("0.1"), leverage=3)
    engine.positions["ETHUSDT"] = pos

    # Feed next strong upward candle -> AI MUST take profit automatically!
    next_o = px
    next_c = round(px * 1.005, 4)
    res = await engine.process_candle(
        Candle(
            symbol="ETHUSDT",
            interval="15m",
            open_time=t0 + 25 * 900_000,
            close_time=t0 + 26 * 900_000 - 1,
            open=round(next_o, 4),
            high=round(next_c * 1.001, 4),
            low=round(next_o * 0.999, 4),
            close=next_c,
            volume=1500.0,
            is_closed=True,
        )
    )
    assert res["status"] == "ai_profit_taken"
    assert res["net_pnl_usdt"] > 0.0
    assert "ETHUSDT" not in engine.positions
    assert len(engine.closed_trades) == 1
    assert engine.closed_trades[0].net_pnl_usdt > 0.0


@pytest.mark.asyncio
async def test_no_position_overwrite_margin_leak_and_healthy_auto_win_rate() -> None:
    """Verify SimulatedExecutor merges scale-ins cleanly (no margin leak/overwrite) and autonomous AI trades profitably without tripping kill switch."""
    from decimal import Decimal
    from trading_system.api.state import AppState
    from trading_system.domain.enums import ExecutionMode, Regime, SignalDirection
    from trading_system.domain.models import TradeSignal

    st = AppState()

    # 1. Verify SimulatedExecutor merges same-side scale-in instead of overwriting & leaking margin
    sig1 = TradeSignal(
        signal_id="s1",
        symbol="ETHUSDT",
        direction=SignalDirection.LONG,
        entry_price=3000.0,
        stop_loss=2940.0,
        take_profit=3120.0,
        atr=30.0,
        confidence=0.80,
        expected_edge_bps=40.0,
        estimated_cost_bps=10.0,
        regime=Regime.TRENDING,
    )
    sig2 = sig1.model_copy(update={"signal_id": "s2", "entry_price": 3060.0, "stop_loss": 2980.0})
    p1, _ = await st.paper_executor.open_position(sig1, Decimal("0.100"), leverage=3)
    p2, _ = await st.paper_executor.open_position(sig2, Decimal("0.100"), leverage=3)
    assert p1.position_id == p2.position_id
    assert p2.quantity == Decimal("0.200")
    assert p2.entry_price == pytest.approx(3030.0)
    assert p2.stop_loss == 2980.0
    assert st.engine.account.used_margin_usdt == pytest.approx(p2.isolated_margin, rel=1e-5)
    await st.paper_executor.close_position(p2, reason="TEST_CLEANUP")
    assert st.engine.account.used_margin_usdt == pytest.approx(0.0, abs=1e-6)

    # 2. Verify continuous autonomous trading does not leak margin or spam runaway kill switch
    st2 = AppState()
    await st2.autonomous.bootstrap_history_and_train_ml()
    st2.engine.account.execution_mode = ExecutionMode.AUTO
    for step in range(90):
        if step % 30 == 0:
            st2.engine.monitor._order_timestamps.clear()
        await st2.autonomous.step_paper_once()

    assert not st2.engine.kill_switch.status().active
    expected_margin = sum(p.isolated_margin for p in st2.engine.positions.values())
    assert st2.engine.account.used_margin_usdt == pytest.approx(expected_margin, abs=1e-4)
    assert len(st2.engine.closed_trades) >= 3
    wins = sum(1 for t in st2.engine.closed_trades if t.net_pnl_usdt > 0)
    assert wins / len(st2.engine.closed_trades) >= 0.50

