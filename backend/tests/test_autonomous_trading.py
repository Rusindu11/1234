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
