"""Feature engine: causality, prefix stability, value sanity."""

from __future__ import annotations

import numpy as np
import pytest

from conftest import make_candles, make_book
from futures_ai.features.engine import ENGINE, atr, ema, rsi, true_range
from futures_ai.schemas import FEATURE_NAMES


def test_18_features_declared():
    assert len(FEATURE_NAMES) == 18


def test_features_are_finite_and_bounded():
    candles = make_candles(400)
    fs = ENGINE.compute("BTCUSDT", "15m", candles, orderbook=make_book())
    assert fs.ready
    for name in FEATURE_NAMES:
        v = fs.values[name]
        assert np.isfinite(v), name
    assert 0 <= fs.values["taker_buy_ratio"] <= 1
    assert -1 <= fs.values["ob_imbalance"] <= 1
    assert fs.values["atr_pct"] > 0


def test_prefix_stability_every_feature():
    """Live values must equal batch values at the same bar.

    ``ENGINE.compute`` on a prefix is the live path; ``ENGINE.matrix`` is the
    training path.  If row *i* of the matrix differs from a fresh compute on
    ``candles[:i+1]``, then training saw information the live desk never had.
    """
    candles = make_candles(160)
    X, closes, _ = ENGINE.matrix(candles)
    for i in (80, 120, 159):
        live = ENGINE.compute("BTCUSDT", "15m", candles[: i + 1])
        for j, name in enumerate(FEATURE_NAMES):
            assert np.isclose(live.values[name], X[i][j], atol=1e-9), (i, name)
        assert np.isclose(closes[i], candles[i].close)


def test_no_lookahead_future_bars_do_not_change_past_features():
    """Appending future candles must not alter any earlier feature row."""
    candles = make_candles(220)
    cut = 200
    X_short, _, _ = ENGINE.matrix(candles[:cut])
    X_full, _, _ = ENGINE.matrix(candles)
    assert np.allclose(X_short, X_full[:cut], atol=1e-9)
    # and the value at the cut bar is identical whichever prefix we pass
    live = ENGINE.compute("BTCUSDT", "15m", candles[:cut])
    assert np.isclose(live.values["rsi_14"], X_full[cut - 1][FEATURE_NAMES.index("rsi_14")], atol=1e-9)


def test_ema_matches_recursive_definition():
    x = np.array([1.0, 2.0, 3.0, 4.0, 5.0])
    span = 3
    alpha = 2 / (span + 1)
    expected = [1.0]
    for v in x[1:]:
        expected.append(alpha * v + (1 - alpha) * expected[-1])
    assert np.allclose(ema(x, span), expected)


def test_atr_wilder_recursion():
    h = np.array([10.0, 11, 12, 13, 14, 15])
    l = np.array([9.0, 9.5, 10, 11, 12, 12.5])
    c = np.array([9.5, 10.5, 11, 12, 13, 14.5])
    tr = true_range(h, l, c)
    a = atr(h, l, c, 3)
    # recursion: a[i] = (a[i-1]*(n-1) + tr[i]) / n
    assert np.isclose(a[5], (a[4] * 2 + tr[5]) / 3)


def test_rsi_bounds():
    candles = make_candles(200, seed=8)
    closes = np.array([c.close for c in candles])
    r = rsi(closes, 14)
    assert np.all(r >= 0) and np.all(r <= 100)


def test_empty_input_is_not_ready():
    fs = ENGINE.compute("BTCUSDT", "15m", [])
    assert fs.ready is False
    assert fs.values == {}


def test_warmup_flag():
    fs = ENGINE.compute("BTCUSDT", "15m", make_candles(10))
    assert fs.ready is False
    assert fs.warmup_bars > 0
