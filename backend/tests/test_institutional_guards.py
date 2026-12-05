"""Tests for institutional hardening: Stale Data/WS/Clock Guards, Futures Basis/OI Poller, Duplicate & Partial Fill Protection, Alert Settings Wiring, and Rolling Walk-Forward Backtesting."""

from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import httpx
import pytest

from trading_system.agents.mean_reversion import MeanReversionAgent
from trading_system.api.state import _default_exchange_info
from trading_system.backtest.engine import BacktestEngine
from trading_system.backtest.validation import run_walk_forward_backtest
from trading_system.binance.client import BinanceFuturesClient
from trading_system.config import ConfigManager, RiskAndTradingConfig, Settings
from trading_system.data.features import FeatureSnapshot, build_feature_snapshot
from trading_system.domain.enums import Regime, RejectionCode, SignalDirection, TradingMode
from trading_system.domain.models import Candle, MarketContext, TradeSignal
from trading_system.engine.pipeline import TradingEngine
from trading_system.engine_worker import handle_market_ws_event, handle_user_ws_event, poll_derivatives_metrics
from trading_system.execution.binance_executor import BinanceExecutor, DuplicateOrderError
from trading_system.observability.alerts import AlertDispatcher


def _make_candles(n: int = 240, symbol: str = "ETHUSDT") -> list[Candle]:
    candles: list[Candle] = []
    px = 3000.0
    t0 = 1_750_000_000_000
    for i in range(n):
        cycle = (i // 30) % 3
        drift = (0.004 if cycle == 0 else (-0.004 if cycle == 1 else 0.0005)) + 0.0012 * math.sin(i / 4.0)
        o = px
        c = max(50.0, px * (1.0 + drift))
        candles.append(
            Candle(
                symbol=symbol,
                interval="1h",
                open_time=t0 + i * 3_600_000,
                close_time=t0 + (i + 1) * 3_600_000 - 1,
                open=round(o, 4),
                high=round(max(o, c) * 1.0035, 4),
                low=round(min(o, c) * 0.9965, 4),
                close=round(c, 4),
                volume=1200.0,
                is_closed=True,
            )
        )
        px = c
    return candles


@pytest.mark.asyncio
async def test_stale_data_ws_disconnect_and_clock_drift_guards() -> None:
    cfg_mgr = ConfigManager(RiskAndTradingConfig())
    engine = TradingEngine(config_manager=cfg_mgr, exchange_info=_default_exchange_info())
    now = datetime.now(timezone.utc)

    # Fresh context -> not stale
    engine.latest_contexts["ETHUSDT"] = MarketContext(symbol="ETHUSDT", mark_price=3000.0, timestamp=now)
    assert engine.is_market_data_stale("ETHUSDT", now=now) is False

    # Context older than 120s -> stale
    engine.latest_contexts["ETHUSDT"].timestamp = now - timedelta(seconds=180)
    assert engine.is_market_data_stale("ETHUSDT", now=now) is True

    # Reset fresh timestamp, then disconnect WS -> stale + alert dispatched
    engine.latest_contexts["ETHUSDT"].timestamp = now
    await engine.set_ws_disconnected(True, "Socket EOF")
    assert engine.is_market_data_stale("ETHUSDT", now=now) is True
    assert any("WebSocket" in a.title for a in engine.alerts.history)

    # Clock drift > max_drift_ms -> blocks entries + critical alert
    await engine.record_clock_drift(1500.0)
    assert engine.clock_monitor.is_drift_exceeded is True
    assert any("Clock Drift" in a.title for a in engine.alerts.history)

    sig = TradeSignal(
        signal_id="sig_stale_01",
        symbol="ETHUSDT",
        direction=SignalDirection.LONG,
        entry_price=3000.0,
        stop_loss=2940.0,
        take_profit=3150.0,
        atr=30.0,
        confidence=0.80,
        expected_edge_bps=40.0,
        estimated_cost_bps=10.0,
        regime=Regime.TRENDING,
    )
    risk_dec = engine.risk_manager.evaluate_entry(
        sig,
        engine.account,
        engine.positions,
        cfg_mgr.current,
        clock_drift_exceeded=engine.clock_monitor.is_drift_exceeded,
        stale_data=engine.is_market_data_stale("ETHUSDT", now=now),
        now=now,
    )
    assert risk_dec.approved is False
    assert risk_dec.rejection_code in (RejectionCode.CLOCK_DRIFT_EXCEEDED, RejectionCode.STALE_MARKET_DATA)


@pytest.mark.asyncio
async def test_futures_basis_feature_derivatives_poller_and_mean_reversion() -> None:
    cfg_mgr = ConfigManager(RiskAndTradingConfig())
    engine = TradingEngine(config_manager=cfg_mgr, exchange_info=_default_exchange_info())

    # 1. WS markPriceUpdate captures both markPrice (p) and indexPrice (i)
    await handle_market_ws_event(
        engine, {"e": "markPriceUpdate", "s": "BTCUSDT", "p": "65260.0", "i": "65000.0", "r": "0.0004"}
    )
    candles = _make_candles(40, symbol="BTCUSDT")
    snap = build_feature_snapshot(symbol="BTCUSDT", ltf_candles=candles, market_context=engine.latest_contexts["BTCUSDT"])
    # (65260 - 65000) / 65000 * 10000 = +40.0 bps
    assert abs(snap.basis_bps - 40.0) < 0.05

    # 2. MeanReversionAgent incorporates extreme positive contango basis (+40 bps)
    mr = MeanReversionAgent()
    stretched = FeatureSnapshot(
        symbol="BTCUSDT",
        close=65260.0,
        atr=650.0,
        atr_pct=0.01,
        ema_fast=65200.0,
        ema_slow=65000.0,
        ema_trend_slope=0.001,
        rsi=72.0,
        adx=20.0,
        bb_zscore=2.1,
        realized_vol=0.01,
        volume_ratio=1.2,
        return_1=0.003,
        return_5=0.01,
        order_book_imbalance=0.0,
        agg_trade_imbalance=0.0,
        vpin=0.3,
        spread_bps=2.0,
        funding_rate=0.0005,
        funding_zscore=2.0,
        oi_delta_pct=1.0,
        long_short_ratio=1.20,
        htf_trend_dir=0.2,
        basis_bps=40.0,
    )
    vote = mr.vote(stretched)
    assert vote.direction == SignalDirection.SHORT
    assert vote.metadata["basis_bps"] == 40.0

    # 3. REST derivatives poller updates OI, funding, basis, and L/S ratio
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/fapi/v1/openInterest":
            return httpx.Response(200, json={"symbol": "ETHUSDT", "openInterest": "125000.5"})
        if request.url.path == "/fapi/v1/premiumIndex":
            return httpx.Response(
                200, json={"symbol": "ETHUSDT", "markPrice": "3015.0", "indexPrice": "3000.0", "lastFundingRate": "0.0002"}
            )
        if request.url.path == "/futures/data/globalLongShortAccountRatio":
            return httpx.Response(200, json=[{"symbol": "ETHUSDT", "longShortRatio": "1.42"}])
        return httpx.Response(404)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
        client = BinanceFuturesClient(
            base_url="https://testnet.binancefuture.com",
            api_key="test_key_1234567890",
            api_secret="test_secret_1234567890",
            mode=TradingMode.TESTNET,
            exchange_info=_default_exchange_info(),
            http_client=http_client,
        )
        res = await poll_derivatives_metrics(engine, client, ["ETHUSDT"])

    assert res["ETHUSDT"]["open_interest"] == 125000.5
    assert abs(res["ETHUSDT"]["basis_bps"] - 50.0) < 0.05
    assert res["ETHUSDT"]["long_short_ratio"] == 1.42


@pytest.mark.asyncio
async def test_duplicate_order_idempotency_and_partial_fill_sl_tp_protection() -> None:
    placed_paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        placed_paths.append(request.url.path)
        if request.url.path == "/fapi/v1/leverage":
            return httpx.Response(200, json={"leverage": 3})
        if request.url.path == "/fapi/v1/order":
            return httpx.Response(
                200,
                json={"orderId": 1001, "status": "PARTIALLY_FILLED", "executedQty": "0.050", "avgPrice": "3001.0"},
            )
        if request.url.path == "/fapi/v1/algoOrder":
            return httpx.Response(200, json={"algoId": 9001, "status": "NEW"})
        return httpx.Response(200, json={})

    cfg_mgr = ConfigManager(RiskAndTradingConfig())
    ex_info = _default_exchange_info()

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
        client = BinanceFuturesClient(
            base_url="https://testnet.binancefuture.com",
            api_key="test_key_1234567890",
            api_secret="test_secret_1234567890",
            mode=TradingMode.TESTNET,
            exchange_info=ex_info,
            http_client=http_client,
        )
        positions = {}
        executor = BinanceExecutor(client=client, config_manager=cfg_mgr, positions=positions)
        sig = TradeSignal(
            signal_id="sig_dup_001",
            symbol="ETHUSDT",
            direction=SignalDirection.LONG,
            entry_price=3000.0,
            stop_loss=2940.0,
            take_profit=3150.0,
            atr=30.0,
            confidence=0.82,
            expected_edge_bps=45.0,
            estimated_cost_bps=10.0,
            regime=Regime.TRENDING,
        )

        # First call captures immediate partial fill (0.050 out of 0.100) and attaches closePosition=True Algo SL/TP
        pos, records = await executor.open_position(sig, Decimal("0.100"), leverage=3)
        assert pos.quantity == Decimal("0.050")
        assert pos.entry_price == 3001.0
        assert records[0].filled_qty == Decimal("0.050")

        # Duplicate call with same signal_id MUST be blocked locally before calling Binance
        with pytest.raises(DuplicateOrderError):
            await executor.open_position(sig, Decimal("0.100"), leverage=3)

        # Simulate later partial fill WS event where SL was cleared -> auto-reattaches SL via /fapi/v1/algoOrder
        pos.sl_client_order_id = None
        engine = TradingEngine(config_manager=cfg_mgr, exchange_info=ex_info, executor=executor)
        ws_res = await handle_user_ws_event(
            engine,
            {
                "e": "ORDER_TRADE_UPDATE",
                "o": {"s": "ETHUSDT", "X": "PARTIALLY_FILLED", "z": "0.080", "ap": "3002.5", "R": False, "c": "ent_1"},
            },
        )
        assert ws_res is not None
        assert ws_res["sync"]["synced"] is True
        assert pos.quantity == Decimal("0.080")
        assert pos.sl_client_order_id is not None
        assert "SL" in ws_res["sync"]["attached"]


def test_alert_dispatcher_wired_from_settings() -> None:
    s = Settings(
        telegram_bot_token="123:test_bot_token",
        telegram_chat_id="-100999",
        discord_webhook_url="https://discord.example/hook",
        fcm_server_key="fcm_key",
        fcm_device_tokens="tok_a, tok_b",
    )
    disp = AlertDispatcher.from_settings(s)
    assert disp.telegram_bot_token == "123:test_bot_token"
    assert disp.telegram_chat_id == "-100999"
    assert disp.discord_webhook_url == "https://discord.example/hook"
    assert disp.fcm_tokens == ["tok_a", "tok_b"]


@pytest.mark.asyncio
async def test_rolling_walk_forward_backtest_with_fees_funding_and_slippage() -> None:
    cfg = RiskAndTradingConfig()
    bt = BacktestEngine(exchange_info=_default_exchange_info(), config=cfg)
    candles = _make_candles(280, symbol="ETHUSDT")

    summary = await run_walk_forward_backtest(
        bt,
        "ETHUSDT",
        candles,
        cfg,
        n_folds=3,
        embargo_bars=5,
        initial_equity=10_000.0,
    )
    assert summary.n_folds == 3
    assert len(summary.folds) == 3
    assert summary.final_equity > 0
    assert all(f.train_bars >= 100 and f.test_bars > 0 for f in summary.folds)
