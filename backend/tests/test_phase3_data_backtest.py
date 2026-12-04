"""Phase 3 tests: MarketDataValidator, shared features, Triple-Barrier, Purged K-Fold, BacktestEngine, Monte Carlo & Stress Tests."""

from __future__ import annotations

import math
from datetime import datetime, timezone

import numpy as np
import pandas as pd
import pytest

from trading_system.backtest.engine import BacktestEngine
from trading_system.backtest.labeling import ConfidenceCalibrator, PurgedKFold, triple_barrier_labels
from trading_system.backtest.validation import run_block_bootstrap_monte_carlo, run_stress_tests
from trading_system.binance.filters import ExchangeInfoCache
from trading_system.config import RiskAndTradingConfig
from trading_system.data.features import (
    FeatureSnapshot,
    build_feature_snapshot,
    compute_agg_trade_flow_and_vpin,
    compute_order_book_imbalance,
)
from trading_system.data.validator import MarketDataValidator
from trading_system.domain.enums import Regime, SignalDirection
from trading_system.domain.models import AggTrade, Candle, MarketContext, OrderBookSnapshot, TradeSignal


def generate_synthetic_candles(symbol: str = "ETHUSDT", count: int = 160, interval: str = "1h") -> list[Candle]:
    step_ms = 3_600_000 if interval == "1h" else 300_000
    t0 = 1_750_000_000_000
    price = 3000.0
    candles: list[Candle] = []
    for i in range(count):
        drift = 4.0 * math.sin(i / 12.0) + 1.5
        o = price
        c = max(100.0, o + drift)
        h = max(o, c) + 12.0
        lo = min(o, c) - 10.0
        candles.append(
            Candle(
                symbol=symbol,
                interval=interval,
                open_time=t0 + i * step_ms,
                close_time=t0 + (i + 1) * step_ms - 1,
                open=o,
                high=h,
                low=lo,
                close=c,
                volume=1000.0 + (i % 10) * 50.0,
                is_closed=True,
            )
        )
        price = c
    return candles


def test_data_validator_malformed_gaps_and_staleness() -> None:
    v = MarketDataValidator(stale_multiplier=2.0)

    # Unclosed candle rejected
    unclosed = Candle(
        symbol="BTCUSDT", interval="1m", open_time=0, close_time=59_999,
        open=100, high=101, low=99, close=100, volume=10, is_closed=False,
    )
    assert not v.ingest_and_check_gap(unclosed, require_closed=True).valid

    # NaN / bad OHLC rejected
    bad_ohlc = Candle(
        symbol="BTCUSDT", interval="1m", open_time=0, close_time=59_999,
        open=100, high=95, low=99, close=100, volume=10, is_closed=True,
    )
    assert not v.ingest_and_check_gap(bad_ohlc).valid

    # Valid candle followed by gap of 5 minutes
    c1 = Candle(
        symbol="BTCUSDT", interval="1m", open_time=1_700_000_000_000, close_time=1_700_000_059_999,
        open=100, high=102, low=99, close=101, volume=50, is_closed=True,
    )
    r1 = v.ingest_and_check_gap(c1)
    assert r1.valid and r1.missing_bars == 0

    c_gap = Candle(
        symbol="BTCUSDT", interval="1m", open_time=1_700_000_360_000, close_time=1_700_000_419_999,
        open=101, high=103, low=100, close=102, volume=50, is_closed=True,
    )
    r2 = v.ingest_and_check_gap(c_gap)
    assert r2.valid and r2.missing_bars >= 4 and r2.gap_start_ms is not None

    # Staleness check
    fresh_now = datetime.fromtimestamp((1_700_000_419_999 + 30_000) / 1000.0, tz=timezone.utc)
    stale_now = datetime.fromtimestamp((1_700_000_419_999 + 300_000) / 1000.0, tz=timezone.utc)
    assert not v.is_stale("BTCUSDT", "1m", now=fresh_now)
    assert v.is_stale("BTCUSDT", "1m", now=stale_now)


def test_shared_features_and_microstructure() -> None:
    candles = generate_synthetic_candles("ETHUSDT", count=50)
    ob = OrderBookSnapshot(
        symbol="ETHUSDT",
        timestamp_ms=candles[-1].close_time,
        bids=[(3000.0, 20.0), (2999.5, 15.0)],
        asks=[(3000.5, 5.0), (3001.0, 5.0)],
    )
    trades = [
        AggTrade(symbol="ETHUSDT", timestamp_ms=1, price=3000.5, quantity=10.0, is_buyer_maker=False),
        AggTrade(symbol="ETHUSDT", timestamp_ms=2, price=3000.6, quantity=8.0, is_buyer_maker=False),
        AggTrade(symbol="ETHUSDT", timestamp_ms=3, price=3000.4, quantity=2.0, is_buyer_maker=True),
    ]
    obi = compute_order_book_imbalance(ob)
    flow, vpin = compute_agg_trade_flow_and_vpin(trades, num_buckets=3)
    assert obi > 0.5
    assert flow > 0.5
    assert 0.0 <= vpin <= 1.0

    ctx = MarketContext(
        symbol="ETHUSDT",
        mark_price=candles[-1].close,
        funding_rate=0.0005,
        open_interest=105_000.0,
        open_interest_prev=100_000.0,
        long_short_ratio=1.3,
        spread_bps=1.2,
        order_book=ob,
        recent_trades=trades,
    )
    snap = build_feature_snapshot(symbol="ETHUSDT", ltf_candles=candles, market_context=ctx)
    assert snap.atr > 0
    assert snap.oi_delta_pct == pytest.approx(5.0)
    assert snap.order_book_imbalance == pytest.approx(obi)


def test_triple_barrier_purged_kfold_and_calibration() -> None:
    candles = generate_synthetic_candles("ETHUSDT", count=120)
    close = pd.Series([c.close for c in candles])
    atr = pd.Series([20.0] * len(candles))
    tb = triple_barrier_labels(close, atr, pt_mult=1.5, sl_mult=1.5, max_holding_bars=8)
    assert set(tb.labels.unique()).issubset({-1, 0, 1})

    pkf = PurgedKFold(n_splits=4, embargo_pct=0.05)
    for train_idx, test_idx in pkf.split(len(candles), tb.t1_indices):
        test_start, test_end = int(test_idx[0]), int(test_idx[-1])
        # No training sample before test_start may have t1 >= test_start (purged!)
        for tr in train_idx:
            assert tr not in set(test_idx)
            if tr < test_start:
                assert tb.t1_indices.iloc[tr] < test_start
            if tr > test_end:
                assert tr >= test_end + max(1, int(len(candles) * 0.05))

    rng = np.random.default_rng(7)
    raw = rng.uniform(0.1, 0.9, size=100)
    outcomes = (raw + rng.normal(0, 0.15, size=100) > 0.5).astype(int)
    cal = ConfidenceCalibrator("platt").fit(raw, outcomes)
    assert cal.calibrate(0.85) > cal.calibrate(0.15)


@pytest.mark.asyncio
async def test_backtest_engine_monte_carlo_and_stress_tests(exchange_info_cache: ExchangeInfoCache) -> None:
    candles = generate_synthetic_candles("ETHUSDT", count=140, interval="1h")
    cfg = RiskAndTradingConfig(symbol_allowlist=["ETHUSDT"], risk_per_trade_pct=0.5, leverage_cap=3)
    engine = BacktestEngine(exchange_info=exchange_info_cache, config=cfg)

    def simple_trend_producer(feat: FeatureSnapshot, c: Candle) -> TradeSignal | None:
        if feat.ema_trend_slope > 0.001 and feat.rsi < 70:
            return TradeSignal(
                signal_id=f"bt_{c.open_time}",
                symbol=feat.symbol,
                direction=SignalDirection.LONG,
                entry_price=feat.close,
                stop_loss=feat.close - 2.0 * feat.atr,
                take_profit=feat.close + 4.0 * feat.atr,
                atr=feat.atr,
                confidence=0.75,
                expected_edge_bps=35.0,
                estimated_cost_bps=12.0,
                regime=Regime.TRENDING,
            )
        return None

    metrics = await engine.run("ETHUSDT", candles, simple_trend_producer, initial_equity=10_000.0)
    assert metrics.total_trades >= 1
    assert len(metrics.equity_curve) > 50
    assert metrics.total_fees_usdt > 0

    trade_rets = [t.net_pnl_usdt / 10_000.0 for t in metrics.trades]
    mc = run_block_bootstrap_monte_carlo(trade_rets, initial_equity=10_000.0, iterations=300, block_size=3)
    assert mc.p5_equity_ratio > 0.85
    assert mc.passed

    stress_results = await run_stress_tests(engine, "ETHUSDT", candles, simple_trend_producer, initial_equity=10_000.0)
    assert len(stress_results) == 3
    assert all(s.passed for s in stress_results)
