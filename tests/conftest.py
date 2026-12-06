from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from futures_ai.backtest.synth import SynthConfig, synthetic_candles  # noqa: E402
from futures_ai.config import Settings, override_settings  # noqa: E402
from futures_ai.schemas import (  # noqa: E402
    Candle,
    FeatureSet,
    MarkPrice,
    OrderBookLevel,
    OrderBookSnapshot,
    Regime,
    RegimeAssessment,
    now_ms,
)


@pytest.fixture(autouse=True)
def paper_settings(tmp_path, monkeypatch):
    """Every test runs against isolated, deterministic settings and data dirs."""
    monkeypatch.setenv("FAI_DATA", str(tmp_path / "runtime"))
    import futures_ai.config as cfg

    monkeypatch.setattr(cfg, "DATA_DIR", tmp_path / "runtime")
    monkeypatch.setattr(cfg, "MODEL_DIR", tmp_path / "runtime" / "models")
    monkeypatch.setattr(cfg, "AUDIT_DIR", tmp_path / "runtime" / "audit")
    s = Settings(mode="paper", jwt_secret="test-secret", require_2fa=False)
    override_settings(s)
    yield s
    override_settings(Settings(mode="paper"))


def make_candles(n: int = 300, seed: int = 3, symbol: str = "BTCUSDT", interval: str = "15m") -> list[Candle]:
    return synthetic_candles(SynthConfig(symbol=symbol, bars=n, seed=seed, interval=interval))


def make_book(mid: float = 60_000.0, spread_bps: float = 2.0, depth: float = 500_000.0, imbalance: float = 0.0) -> OrderBookSnapshot:
    bids, asks = [], []
    for i in range(10):
        q = depth / 10 / mid * (1 + imbalance)
        qa = depth / 10 / mid * (1 - imbalance)
        bids.append(OrderBookLevel(price=mid * (1 - spread_bps / 20_000 * (1 + 0.1 * i)), qty=q))
        asks.append(OrderBookLevel(price=mid * (1 + spread_bps / 20_000 * (1 + 0.1 * i)), qty=qa))
    return OrderBookSnapshot(symbol="BTCUSDT", ts=now_ms(), bids=bids, asks=asks)


def make_mark(mid: float = 60_000.0, funding: float = 0.00005) -> MarkPrice:
    return MarkPrice(symbol="BTCUSDT", ts=now_ms(), mark_price=mid, index_price=mid, funding_rate=funding, next_funding_time=0)


def make_features(**over) -> FeatureSet:
    base = {
        "ret_1": 0.05, "ret_3": 0.2, "ret_12": 0.5,
        "ema_slope_9_21": 0.12, "ema_spread_atr": 0.8, "atr_pct": 0.7,
        "rsi_14": 62.0, "macd_hist_norm": 0.4, "bb_pos": 0.6, "bb_width_pct": 3.2,
        "donchian_pos": 0.75, "volume_z": 0.4, "taker_buy_ratio": 0.55,
        "ob_imbalance": 0.1, "spread_bps": 2.0, "funding_rate": 0.00005,
        "vwap_dev_pct": 0.15, "realized_vol_pct": 1.1,
        "_close": 60_000.0, "_high": 60_300.0, "_low": 59_700.0,
        "_atr": 420.0, "_atr_pct": 0.7, "_ema9": 59_950.0, "_ema21": 59_700.0,
        "_don_hi20": 60_400.0, "_don_lo20": 58_500.0, "_vol_ratio": 1.1, "_bars": 200.0,
    }
    base.update(over)
    return FeatureSet(symbol="BTCUSDT", interval="15m", as_of=now_ms(), values=base, ready=True)


def make_regime(regime=Regime.TREND_UP, trendiness: float = 0.6, conf: float = 0.8) -> RegimeAssessment:
    return RegimeAssessment(regime=regime, confidence=conf, trendiness=trendiness, vol_z=0.0, symbol="BTCUSDT")
