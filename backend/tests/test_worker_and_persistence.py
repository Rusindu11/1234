"""Tests for 24/7 Engine Worker WebSocket routing and DB restart persistence (SQLite/PostgreSQL)."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import pyotp
import pytest
from fastapi.testclient import TestClient

from trading_system.api.main import create_app
from trading_system.api.state import _default_exchange_info
from trading_system.config import ConfigManager, RiskAndTradingConfig, Settings
from trading_system.db.repository import PersistenceRepository
from trading_system.domain.enums import Regime, SignalDirection, TradingMode
from trading_system.domain.models import ClosedTrade
from trading_system.engine.pipeline import TradingEngine
from trading_system.engine_worker import handle_market_ws_event, handle_user_ws_event
from trading_system.security.audit import AuditLog


@pytest.mark.asyncio
async def test_db_persistence_survives_full_restart_and_preserves_audit_hash_chain(tmp_path: Path) -> None:
    db_url = f"sqlite+aiosqlite:///{tmp_path / 'restart_test.db'}"

    # Boot #1: record config update, audit entries, and a closed trade
    repo1 = PersistenceRepository(db_url)
    await repo1.init()

    cfg1 = ConfigManager(RiskAndTradingConfig(intended_capital_usdt=100.0))
    cfg1.update({"leverage_cap": 2}, changed_by="operator", reason="More conservative", trading_mode=TradingMode.PAPER)

    audit1 = AuditLog()
    audit1.append("operator", "LOGIN", "session", {"ip": "10.0.0.1"})
    audit1.append("operator", "CONFIG_UPDATED", "v2", {"leverage_cap": 2})

    now = datetime.now(timezone.utc)
    trade = ClosedTrade(
        trade_id="tr_restart_001",
        symbol="ETHUSDT",
        side=SignalDirection.LONG,
        entry_price=3000.0,
        exit_price=3060.0,
        quantity=0.1,
        gross_pnl_usdt=6.0,
        fees_usdt=0.3,
        funding_usdt=0.05,
        net_pnl_usdt=5.65,
        r_multiple=1.8,
        mae_usdt=-1.2,
        mfe_usdt=7.0,
        slippage_bps=1.5,
        regime_at_entry=Regime.TRENDING,
        opened_at=now,
        closed_at=now,
        exit_reason="TP_HIT",
        mode=TradingMode.PAPER,
    )

    await repo1.flush_runtime_state(config_manager=cfg1, audit_log=audit1, closed_trades=[trade])
    await repo1.close()

    # Boot #2: brand-new in-memory objects restored from DB
    repo2 = PersistenceRepository(db_url)
    await repo2.init()

    cfg2 = ConfigManager(RiskAndTradingConfig(intended_capital_usdt=100.0))
    audit2 = AuditLog()
    trades2: list[ClosedTrade] = []

    restored = await repo2.restore_runtime_state(
        config_manager=cfg2,
        audit_log=audit2,
        closed_trades=trades2,
    )
    await repo2.close()

    assert restored == {"config_revisions": 2, "audit_entries": 2, "closed_trades": 1}
    assert cfg2.version == 2
    assert cfg2.current.leverage_cap == 2
    assert len(trades2) == 1
    assert trades2[0].trade_id == "tr_restart_001"
    assert trades2[0].net_pnl_usdt == 5.65

    ok, msg = audit2.verify_chain()
    assert ok is True, f"Audit hash-chain broken after DB reload: {msg}"


def test_fastapi_lifespan_persists_state_across_restart(tmp_path: Path) -> None:
    db_url = f"sqlite+aiosqlite:///{tmp_path / 'api_restart.db'}"

    # Instance 1
    s1 = Settings(require_https=False, database_url=db_url)
    app1 = create_app(settings=s1)
    with TestClient(app1) as c1:
        st1 = app1.state.ctx
        totp = pyotp.TOTP(st1.admin_totp_secret).now()
        login = c1.post(
            "/api/v1/auth/login",
            json={"username": st1.admin_username, "password": "ChangeMeStrongPass!2026", "totp_code": totp},
        )
        assert login.status_code == 200
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
        totp2 = pyotp.TOTP(st1.admin_totp_secret).now()
        upd = c1.post(
            "/api/v1/config",
            headers=headers,
            json={"updates": {"leverage_cap": 2}, "reason": "Persist across restart", "totp_code": totp2},
        )
        assert upd.status_code == 200

    # Instance 2 pointing at same DB
    s2 = Settings(require_https=False, database_url=db_url)
    app2 = create_app(settings=s2)
    with TestClient(app2) as c2:
        st2 = app2.state.ctx
        assert st2.config_manager.version == 2
        assert st2.config_manager.current.leverage_cap == 2
        ok, _ = st2.audit_log.verify_chain()
        assert ok is True
        assert len(st2.audit_log.entries()) >= 2


@pytest.mark.asyncio
async def test_engine_worker_ws_market_and_algo_user_routing() -> None:
    cfg_mgr = ConfigManager(RiskAndTradingConfig())
    engine = TradingEngine(config_manager=cfg_mgr, exchange_info=_default_exchange_info())

    # 1. Mark price + funding
    r_mp = await handle_market_ws_event(
        engine, {"e": "markPriceUpdate", "s": "ETHUSDT", "p": "3010.5", "r": "0.00012"}
    )
    assert r_mp == {"handled": "markPriceUpdate", "symbol": "ETHUSDT"}
    assert engine.latest_contexts["ETHUSDT"].mark_price == 3010.5

    # 2. Order book depth -> computes spread_bps
    r_dp = await handle_market_ws_event(
        engine,
        {
            "e": "depthUpdate",
            "s": "ETHUSDT",
            "E": 1700000000000,
            "b": [["3009.5", "10.0"]],
            "a": [["3010.5", "8.0"]],
        },
    )
    assert r_dp == {"handled": "depthUpdate", "symbol": "ETHUSDT"}
    assert engine.latest_contexts["ETHUSDT"].spread_bps > 0

    # 3. aggTrade
    r_tr = await handle_market_ws_event(
        engine,
        {"e": "aggTrade", "s": "ETHUSDT", "p": "3010.0", "q": "2.5", "m": False, "T": 1700000001000},
    )
    assert r_tr == {"handled": "aggTrade", "symbol": "ETHUSDT"}
    assert len(engine.latest_contexts["ETHUSDT"].recent_trades) == 1

    # 4. Open kline (x=False) must be ignored (no lookahead bias)
    r_open = await handle_market_ws_event(
        engine,
        {
            "e": "kline",
            "s": "ETHUSDT",
            "k": {
                "i": "5m",
                "t": 1700000000000,
                "T": 1700000300000,
                "o": "3000",
                "h": "3020",
                "l": "2995",
                "c": "3010",
                "v": "500",
                "x": False,
            },
        },
    )
    assert r_open == {"handled": "kline_open_ignored", "symbol": "ETHUSDT"}
    assert ("ETHUSDT", "5m") not in engine.candle_buffers

    # 5. Closed kline (x=True) buffers cleanly into TradingEngine
    r_closed = await handle_market_ws_event(
        engine,
        {
            "e": "kline",
            "s": "ETHUSDT",
            "k": {
                "i": "5m",
                "t": 1700000000000,
                "T": 1700000300000,
                "o": "3000",
                "h": "3020",
                "l": "2995",
                "c": "3010",
                "v": "500",
                "x": True,
            },
        },
    )
    assert r_closed is not None
    assert r_closed["status"] == "buffered"
    assert len(engine.candle_buffers[("ETHUSDT", "5m")]) == 1

    # 6. User WS ALGO_UPDATE rejection triggers warning alert
    r_algo = await handle_user_ws_event(
        engine, {"e": "ALGO_UPDATE", "o": {"s": "ETHUSDT", "X": "REJECTED", "caid": "sl_001"}}
    )
    assert r_algo == {"handled": "ALGO_UPDATE", "symbol": "ETHUSDT", "status": "REJECTED"}
    assert len(engine.alerts.history) >= 1
