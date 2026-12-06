"""Shared causal feature engine.

The same function computes features in live trading and in backtests.  Two
invariants are enforced by construction:

1. **Closed candles only.**  Input is always a list produced by
   ``MarketStore.view`` which filters on ``close_time + grace <= as_of``.
2. **No forward references.**  Every indicator at index *i* uses only data up
   to and including *i*; there are no centred windows, no ``shift(-1)``, and no
   resampling of the current forming bar.

The engine emits 18 features (see ``schemas.FEATURE_NAMES``) plus a handful of
non-model helpers used for sizing and agent logic.
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np
import pandas as pd

from ..schemas import Candle, FEATURE_NAMES, FeatureSet, MarkPrice, OrderBookSnapshot

EPS = 1e-12


# --------------------------------------------------------------------------- #
# Primitive indicators (vectorised, causal)
# --------------------------------------------------------------------------- #
def _s(x: np.ndarray) -> "pd.Series":
    return pd.Series(np.asarray(x, dtype=float))


def ema(x: np.ndarray, span: int) -> np.ndarray:
    """Exponential moving average (alpha = 2/(n+1)), recursive from bar 0.

    Prefix-stable: the value at index *i* is identical whether the function is
    called on ``x[:i+1]`` or on the full array, which is what lets the live
    engine and the batch trainer share one implementation.
    """
    if len(x) == 0:
        return np.empty(0, dtype=float)
    return _s(x).ewm(span=span, adjust=False).mean().to_numpy(dtype=float)


def sma(x: np.ndarray, n: int) -> np.ndarray:
    if len(x) == 0:
        return np.empty(0, dtype=float)
    if n <= 1:
        return np.asarray(x, dtype=float).copy()
    return _s(x).rolling(n, min_periods=1).mean().to_numpy(dtype=float)


def rolling_std(x: np.ndarray, n: int) -> np.ndarray:
    if len(x) == 0:
        return np.empty(0, dtype=float)
    return (
        _s(x).rolling(max(2, n), min_periods=1).std(ddof=0).fillna(0.0).to_numpy(dtype=float)
    )


def rolling_max(x: np.ndarray, n: int) -> np.ndarray:
    if len(x) == 0:
        return np.empty(0, dtype=float)
    return _s(x).rolling(n, min_periods=1).max().to_numpy(dtype=float)


def rolling_min(x: np.ndarray, n: int) -> np.ndarray:
    if len(x) == 0:
        return np.empty(0, dtype=float)
    return _s(x).rolling(n, min_periods=1).min().to_numpy(dtype=float)


def true_range(high: np.ndarray, low: np.ndarray, close: np.ndarray) -> np.ndarray:
    if len(close) == 0:
        return np.empty(0, dtype=float)
    prev_close = np.concatenate(([close[0]], close[:-1]))
    tr = np.maximum(high - low, np.maximum(np.abs(high - prev_close), np.abs(low - prev_close)))
    tr[0] = float(high[0] - low[0])
    return tr


def atr(high: np.ndarray, low: np.ndarray, close: np.ndarray, n: int = 14) -> np.ndarray:
    """Wilder ATR: recursion ``atr[i] = (atr[i-1]*(n-1) + tr[i]) / n``."""
    tr = true_range(high, low, close)
    if len(tr) == 0:
        return tr
    return (
        pd.Series(tr)
        .ewm(alpha=1.0 / n, adjust=False, min_periods=1)
        .mean()
        .to_numpy(dtype=float)
    )


def rsi(close: np.ndarray, n: int = 14) -> np.ndarray:
    if len(close) == 0:
        return np.empty(0, dtype=float)
    d = np.diff(close, prepend=close[0])
    gain = np.where(d > 0, d, 0.0)
    loss = np.where(d < 0, -d, 0.0)
    ag = pd.Series(gain).ewm(alpha=1.0 / n, adjust=False, min_periods=1).mean()
    al = pd.Series(loss).ewm(alpha=1.0 / n, adjust=False, min_periods=1).mean()
    rs = ag / al.clip(lower=EPS)
    out = (100.0 - 100.0 / (1.0 + rs)).to_numpy(dtype=float)
    return out


def macd(
    close: np.ndarray, fast: int = 12, slow: int = 26, signal: int = 9
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    line = ema(close, fast) - ema(close, slow)
    sig = ema(line, signal)
    return line, sig, line - sig


def bollinger(
    close: np.ndarray, n: int = 20, k: float = 2.0
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    mid = sma(close, n)
    sd = rolling_std(close, n)
    return mid - k * sd, mid, mid + k * sd


def donchian(high: np.ndarray, low: np.ndarray, n: int = 20) -> tuple[np.ndarray, np.ndarray]:
    return rolling_min(low, n), rolling_max(high, n)


def vwap_session(high: np.ndarray, low: np.ndarray, close: np.ndarray, vol: np.ndarray) -> np.ndarray:
    """Cumulative VWAP anchored at the start of the provided window.

    Deliberately *not* session-anchored to UTC midnight in live mode (we do not
    want a discontinuity at 00:00 to leak into the model); it resets only at
    the start of the loaded window, which is identical in backtest and live
    because the window length is fixed (``limit``).
    """
    tp = (high + low + close) / 3.0
    pv = np.cumsum(tp * vol)
    cv = np.cumsum(vol)
    return pv / np.maximum(cv, EPS)


def zscore(x: np.ndarray, n: int) -> np.ndarray:
    m = sma(x, n)
    s = rolling_std(x, n)
    return (x - m) / np.maximum(s, EPS)


# --------------------------------------------------------------------------- #
# The engine
# --------------------------------------------------------------------------- #
class FeatureEngine:
    """Stateless: given candles (+ optional microstructure) returns a FeatureSet."""

    name = "feature_engine_v1"
    min_bars = 60

    def compute(
        self,
        symbol: str,
        interval: str,
        candles: Sequence[Candle],
        orderbook: OrderBookSnapshot | None = None,
        mark: MarkPrice | None = None,
    ) -> FeatureSet:
        if not candles:
            return FeatureSet(symbol=symbol, interval=interval, as_of=0, values={}, ready=False)

        c = sorted(candles, key=lambda x: x.close_time)
        o = np.array([b.open for b in c], dtype=float)
        h = np.array([b.high for b in c], dtype=float)
        lo = np.array([b.low for b in c], dtype=float)
        cl = np.array([b.close for b in c], dtype=float)
        vol = np.array([b.volume for b in c], dtype=float)
        tbv = np.array([b.taker_buy_volume for b in c], dtype=float)
        as_of = int(c[-1].close_time)
        n = len(c)

        atr14 = atr(h, lo, cl, 14)
        last_atr = float(atr14[-1]) if n else 0.0
        atr_pct = last_atr / max(cl[-1], EPS) * 100.0

        ema9 = ema(cl, 9)
        ema21 = ema(cl, 21)
        ema_slope = (ema9[-1] - ema9[-2]) / max(cl[-1], EPS) * 100.0 if n > 1 else 0.0
        ema_spread = (ema9[-1] - ema21[-1]) / max(last_atr, EPS)

        r = rsi(cl, 14)
        _, _, hist = macd(cl)
        hist_norm = float(hist[-1]) / max(last_atr, EPS)
        bl, bm, bu = bollinger(cl, 20, 2.0)
        bb_pos = (cl[-1] - bl[-1]) / max(bu[-1] - bl[-1], EPS)
        bb_width_pct = (bu[-1] - bl[-1]) / max(bm[-1], EPS) * 100.0

        dn, up = donchian(h, lo, 20)
        don_pos = (cl[-1] - dn[-1]) / max(up[-1] - dn[-1], EPS)

        vz = zscore(vol, 30)
        volume_z = float(np.clip(vz[-1], -6, 6))
        tbr = float(tbv[-1] / max(vol[-1], EPS)) if vol[-1] > 0 else 0.5

        ob_imb = float(np.clip(orderbook.imbalance(), -1, 1)) if orderbook else 0.0
        spread_bps = float(np.clip(orderbook.spread_bps, 0, 500)) if orderbook else 0.0
        funding = float(mark.funding_rate) if mark else 0.0

        vw = vwap_session(h, lo, cl, vol)
        vwap_dev = (cl[-1] - vw[-1]) / max(vw[-1], EPS) * 100.0

        logret = np.diff(np.log(np.maximum(cl, EPS)), prepend=np.log(max(cl[0], EPS)))
        realized_vol = float(np.std(logret[-30:])) * 100.0

        ret1 = (cl[-1] / cl[-2] - 1.0) * 100 if n > 1 else 0.0
        ret3 = (cl[-1] / cl[-4] - 1.0) * 100 if n > 3 else 0.0
        ret12 = (cl[-1] / cl[-13] - 1.0) * 100 if n > 12 else 0.0

        values = {
            "ret_1": float(ret1),
            "ret_3": float(ret3),
            "ret_12": float(ret12),
            "ema_slope_9_21": float(np.clip(ema_slope, -5, 5)),
            "ema_spread_atr": float(np.clip(ema_spread, -8, 8)),
            "atr_pct": float(np.clip(atr_pct, 0, 50)),
            "rsi_14": float(np.clip(r[-1], 0, 100)),
            "macd_hist_norm": float(np.clip(hist_norm, -8, 8)),
            "bb_pos": float(np.clip(bb_pos, -1.5, 2.5)),
            "bb_width_pct": float(np.clip(bb_width_pct, 0, 50)),
            "donchian_pos": float(np.clip(don_pos, -0.5, 1.5)),
            "volume_z": float(volume_z),
            "taker_buy_ratio": float(np.clip(tbr, 0, 1)),
            "ob_imbalance": ob_imb,
            "spread_bps": spread_bps,
            "funding_rate": float(np.clip(funding, -0.01, 0.01)),
            "vwap_dev_pct": float(np.clip(vwap_dev, -20, 20)),
            "realized_vol_pct": float(np.clip(realized_vol, 0, 50)),
        }
        # non-model helpers, used by agents for levels and by risk for sizing
        values["_close"] = float(cl[-1])
        values["_high"] = float(h[-1])
        values["_low"] = float(lo[-1])
        values["_atr"] = float(last_atr)
        values["_atr_pct"] = float(atr_pct)
        values["_ema9"] = float(ema9[-1])
        values["_ema21"] = float(ema21[-1])
        values["_don_hi20"] = float(up[-1])
        values["_don_lo20"] = float(dn[-1])
        base_vol = float(np.mean(vol[-31:-1])) if n > 31 else float(np.mean(vol))
        values["_vol_ratio"] = float(np.clip(vol[-1] / max(base_vol, EPS), 0, 20))
        values["_bars"] = float(n)

        assert set(FEATURE_NAMES).issubset(values)

        return FeatureSet(
            symbol=symbol,
            interval=interval,
            as_of=as_of,
            values=values,
            ready=n >= self.min_bars,
            warmup_bars=max(0, self.min_bars - n),
        )

    # ------------------------------------------------------------------ #
    # Batch API for training / backtests (identical maths, no shortcuts)
    # ------------------------------------------------------------------ #
    def matrix(self, candles: Sequence[Candle], orderbook_ref: OrderBookSnapshot | None = None) -> tuple[np.ndarray, np.ndarray, list[int]]:
        """Compute the 18-feature matrix for a history of closed candles.

        Returns ``(X, close_prices, as_of_times)`` where row *i* only uses
        candles at or before *i*.  Computing row-by-row is O(n^2) so we call
        :meth:`compute` on growing prefixes; for a few thousand bars this is
        still fast enough for walk-forward training and keeps one code path.
        """
        X = np.empty((len(candles), len(FEATURE_NAMES)), dtype=float)
        closes = np.empty(len(candles), dtype=float)
        stamps: list[int] = []
        for i in range(len(candles)):
            fs = self.compute("bt", "5m", candles[: i + 1], orderbook_ref if i == len(candles) - 1 else None)
            X[i] = [fs.get(k) for k in FEATURE_NAMES]
            closes[i] = candles[i].close
            stamps.append(candles[i].close_time)
        return X, closes, stamps


ENGINE = FeatureEngine()
