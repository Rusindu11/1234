"""Tests for PatternRecognitionAgent, Portfolio Correlation & Liquidation Monitor, AI Strategy Comparison, Stress/Monte Carlo API, and Encrypted Backup Manager."""

from __future__ import annotations

import math
from decimal import Decimal
from pathlib import Path

import pyotp
import pytest
from fastapi.testclient import TestClient

from trading_system.agents.meta_controller import MetaController
from trading_system.agents.pattern_recognition import PatternRecognitionAgent
from trading_system.api.main import create_app
from trading_system.api.state import _default_exchange_info
from trading_system.backtest.engine import BacktestEngine
from trading_system.backtest.strategy_comparison import compare_ai_strategies
from trading_system.config import RiskAndTradingConfig, Settings
from trading_system.data.features import FeatureSnapshot
from trading_system.domain.enums import PositionSide, Regime, SignalDirection
from trading_system.domain.models import AccountState, Candle, Position
from trading_system.risk.portfolio_monitor import build_ai_performance_report, build_portfolio_monitor
from trading_system.security.backup_manager import BackupManager
from trading_system.security.crypto import SecretBox, generate_master_key


def _make_candles(symbol: str, n: int = 120, scale: float = 1.0) -> list[Candle]:
    candles: list[Candle] = []
    px = 3000.0 * scale
    t0 = 1_750_000_000_000
    for i in range(n):
        drift = 0.003 * math.sin(i / 8.0) + 0.0005
        o = px
        c = max(10.0, px * (1.0 + drift))
        candles.append(
            Candle(
                symbol=symbol,
                interval="1h",
                open_time=t0 + i * 3_600_000,
                close_time=t0 + (i + 1) * 3_600_000 - 1,
                open=round(o, 4),
                high=round(max(o, c) * 1.004, 4),
                low=round(min(o, c) * 0.996, 4),
                close=round(c, 4),
                volume=1200.0,
                is_closed=True,
            )
        )
        px = c
    return candles


def test_pattern_recognition_agent_and_meta_controller_wiring() -> None:
    agent = PatternRecognitionAgent()
    base_kwargs = dict(
        symbol="BTCUSDT",
        close=65000.0,
        atr=650.0,
        atr_pct=0.01,
        ema_fast=65100.0,
        ema_slow=64800.0,
        ema_trend_slope=0.002,
        rsi=60.0,
        adx=25.0,
        bb_zscore=1.0,
        realized_vol=0.01,
        volume_ratio=1.5,
        return_1=0.004,
        return_5=0.01,
        order_book_imbalance=0.1,
        agg_trade_imbalance=0.1,
        vpin=0.25,
        spread_bps=2.0,
        funding_rate=0.0001,
        funding_zscore=0.2,
        oi_delta_pct=0.5,
        long_short_ratio=1.0,
        htf_trend_dir=0.4,
    )

    bull_snap = FeatureSnapshot(**base_kwargs, engulfing_signal=1.0, breakout_signal=1.0, swing_structure_signal=1.0)
    v_bull = agent.vote(bull_snap)
    assert v_bull.direction == SignalDirection.LONG
    assert "BULL_ENGULFING" in v_bull.metadata["patterns"]
    assert "DONCHIAN_UP_BREAKOUT" in v_bull.metadata["patterns"]

    bear_snap = FeatureSnapshot(**base_kwargs, pinbar_signal=-1.0, squeeze_release_signal=-1.0, swing_structure_signal=-1.0)
    v_bear = agent.vote(bear_snap)
    assert v_bear.direction == SignalDirection.SHORT
    assert "BEAR_PINBAR" in v_bear.metadata["patterns"]

    mc = MetaController()
    assert "pattern_recognition" in mc.health
    dec = mc.evaluate(bull_snap, RiskAndTradingConfig())
    assert any(v.agent_name == "pattern_recognition" for v in dec.votes)


def test_portfolio_correlation_matrix_and_liquidation_danger_monitor() -> None:
    account = AccountState(
        equity_usdt=1000.0,
        available_balance_usdt=600.0,
        day_start_equity_usdt=1000.0,
        peak_equity_usdt=1000.0,
        margin_ratio=0.35,
    )
    # Position very close to liquidation (mark=3000, liq=2850 -> 5% away -> DANGER!)
    pos = Position(
        position_id="pos_liq_1",
        symbol="ETHUSDT",
        side=SignalDirection.LONG,
        position_side=PositionSide.BOTH,
        quantity=Decimal("0.5"),
        initial_quantity=Decimal("0.5"),
        entry_price=3100.0,
        mark_price=3000.0,
        liquidation_price=2850.0,
        leverage=3,
        isolated_margin=500.0,
        stop_loss=2940.0,
        take_profit=3300.0,
        atr_at_entry=30.0,
        regime_at_entry=Regime.TRENDING,
    )
    # Identical return patterns for BTC & ETH -> Pearson correlation ~ 1.0
    buffers = {
        ("BTCUSDT", "1h"): _make_candles("BTCUSDT", n=60, scale=20.0),
        ("ETHUSDT", "1h"): _make_candles("ETHUSDT", n=60, scale=1.0),
    }

    mon = build_portfolio_monitor(account, {"ETHUSDT": pos}, buffers, ["BTCUSDT", "ETHUSDT"])
    assert "ETHUSDT" in mon.danger_positions
    assert mon.liquidation_statuses[0].severity == "DANGER"
    assert mon.correlation_matrix["BTCUSDT"]["ETHUSDT"] > 0.95
    assert len(mon.high_correlation_pairs) == 1


@pytest.mark.asyncio
async def test_ai_strategy_comparison_ranks_all_strategies() -> None:
    cfg = RiskAndTradingConfig()
    bt = BacktestEngine(exchange_info=_default_exchange_info(), config=cfg)
    candles = _make_candles("ETHUSDT", n=140)
    res = await compare_ai_strategies(bt, "ETHUSDT", candles, cfg, initial_equity=10_000.0)
    names = {r["strategy_name"] for r in res["ranking"]}
    assert names == {
        "full_multi_agent_ensemble",
        "trend_only",
        "pattern_only",
        "scalping_only",
        "mean_reversion_only",
    }
    assert res["best_strategy"] in names


def test_encrypted_backup_and_tamper_detection(tmp_path: Path) -> None:
    box = SecretBox(generate_master_key())
    mgr = BackupManager(box, backup_dir=tmp_path / "backups")

    payload = {"config_version": 3, "trades": [{"id": "t1", "net_pnl": 12.5}]}
    meta = mgr.create_encrypted_backup(payload, label="nightly")
    restored = mgr.verify_and_restore_backup(meta["path"], expected_sha256=meta["sha256"])
    assert restored == payload

    # Tamper with encrypted file -> SHA-256 mismatch must fail cleanly
    p = Path(meta["path"])
    p.write_text(p.read_text(encoding="utf-8") + "X", encoding="utf-8")
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        mgr.verify_and_restore_backup(p)


def test_ai_performance_monitor_and_new_api_endpoints(tmp_path: Path) -> None:
    settings = Settings(
        require_https=False,
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'suite.db'}",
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

        # Trip one agent circuit breaker -> AI performance monitor flags retrain_recommended
        for _ in range(8):
            st.engine.meta_controller.record_agent_outcome("pattern_recognition", -20.0)
        perf = client.get("/api/v1/ai/performance", headers=headers)
        assert perf.status_code == 200
        assert perf.json()["retrain_recommended"] is True

        # Portfolio monitor
        pm = client.get("/api/v1/risk/portfolio-monitor", headers=headers)
        assert pm.status_code == 200
        assert "correlation_matrix" in pm.json()

        # Strategy comparison
        cmp_r = client.post(
            "/api/v1/backtest/compare-strategies",
            headers=headers,
            json={"symbol": "ETHUSDT", "bars": 120, "initial_equity": 10000.0},
        )
        assert cmp_r.status_code == 200
        assert len(cmp_r.json()["ranking"]) == 5

        # Stress tests + Monte Carlo
        sm = client.post(
            "/api/v1/backtest/stress-and-monte-carlo",
            headers=headers,
            json={"symbol": "ETHUSDT", "bars": 120, "initial_equity": 10000.0},
        )
        assert sm.status_code == 200
        assert len(sm.json()["stress_tests"]) == 3
        assert sm.json()["monte_carlo"]["iterations"] == 500

        # Encrypted Backup + Automated Restore Check (2FA)
        totp2 = pyotp.TOTP(st.admin_totp_secret).now()
        bk = client.post(
            "/api/v1/system/backup",
            headers=headers,
            json={"label": "operator_test", "totp_code": totp2},
        )
        assert bk.status_code == 200
        assert bk.json()["restore_verified"] is True
        assert len(bk.json()["sha256"]) == 64
