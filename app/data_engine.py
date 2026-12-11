"""Synthetic multi-asset market data engine (auto-extending, deterministic).

A regime-switching 5-factor model drives 9 assets. Every calendar day gets its
own seed, so history is stable across restarts: `ensure_data()` simply appends
any missing trading days up to *today* — the data layer grows by itself.
"""
from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pandas as pd

from . import config
from .state import STATE, journal

# --------------------------------------------------------------------------- #
# factors                                                                      #
# --------------------------------------------------------------------------- #
FACTORS = ["equity", "rates", "credit", "commodities", "fx"]

REGIME_PARAMS = {
    0: {  # calm / expansion
        "name": "CALM",
        "p_stay": 0.985,
        "mu": {"equity": 0.00042, "rates": 0.00015, "credit": 0.00026,
               "commodities": 0.00020, "fx": 0.00004},
        "sig": {"equity": 0.0080, "rates": 0.0035, "credit": 0.0042,
                "commodities": 0.0120, "fx": 0.0040},
    },
    1: {  # stress / crisis
        "name": "STRESS",
        "p_stay": 0.90,
        "mu": {"equity": -0.0045, "rates": 0.00060, "credit": -0.0060,
               "commodities": -0.0030, "fx": 0.00080},
        "sig": {"equity": 0.0300, "rates": 0.0100, "credit": 0.0280,
                "commodities": 0.0300, "fx": 0.0100},
    },
}

CORR = np.array([
    [1.00, -0.15, 0.55, 0.35, -0.10],
    [-0.15, 1.00, 0.25, 0.05, 0.10],
    [0.55, 0.25, 1.00, 0.30, -0.15],
    [0.35, 0.05, 0.30, 1.00, -0.20],
    [-0.10, 0.10, -0.15, -0.20, 1.00],
])
_CHOL = np.linalg.cholesky(CORR)

# --------------------------------------------------------------------------- #
# assets: symbol, name, class, factor loadings, idiosyncratic daily vol         #
# --------------------------------------------------------------------------- #
ASSETS = [
    ("SPX",  "US Large Cap",     "Equity",
     {"equity": 1.00, "rates": 0.00, "credit": -0.10, "commodities": 0.00, "fx": 0.00}, 0.0070),
    ("EAFE", "Intl Developed",   "Equity",
     {"equity": 0.85, "rates": 0.00, "credit": -0.05, "commodities": 0.00, "fx": -0.45}, 0.0080),
    ("EM",   "Emerging Markets", "Equity",
     {"equity": 0.75, "rates": 0.00, "credit": 0.10, "commodities": 0.15, "fx": -0.50}, 0.0110),
    ("AGG",  "US Aggregate Bond", "Rates",
     {"equity": 0.05, "rates": 1.00, "credit": -0.15, "commodities": 0.00, "fx": 0.00}, 0.0025),
    ("HYG",  "High Yield Credit", "Credit",
     {"equity": 0.45, "rates": -0.10, "credit": 1.00, "commodities": 0.00, "fx": 0.00}, 0.0060),
    ("DBC",  "Commodities",      "Commodity",
     {"equity": 0.20, "rates": 0.00, "credit": 0.00, "commodities": 1.00, "fx": -0.10}, 0.0120),
    ("REIT", "Global REITs",     "Real Estate",
     {"equity": 0.60, "rates": -0.35, "credit": 0.15, "commodities": 0.00, "fx": 0.00}, 0.0100),
    ("GLD",  "Gold",             "Commodity",
     {"equity": 0.00, "rates": 0.25, "credit": 0.00, "commodities": 0.55, "fx": -0.35}, 0.0090),
    ("CASH", "Cash / T-Bills",   "Cash",
     {"equity": 0.00, "rates": 0.00, "credit": 0.00, "commodities": 0.00, "fx": 0.00}, 0.0002),
]
SYMBOLS = [a[0] for a in ASSETS]
NAMES = {a[0]: a[1] for a in ASSETS}
CLASSES = {a[0]: a[2] for a in ASSETS}
LOADINGS = np.array([[a[3][k] for k in FACTORS] for a in ASSETS])   # (n_assets, 5)
IDIO_VOLS = np.array([a[4] for a in ASSETS])

CSV_PATH = config.DATA_DIR / "market_history.csv"


def _rng(d: date, salt: int = 0) -> np.random.Generator:
    return np.random.default_rng(config.BASE_SEED * 100003 + d.toordinal() * 7 + salt)


def _gen_day(d: date, regime: int) -> tuple[dict, int]:
    """One trading day of factor returns + regime transition."""
    p = REGIME_PARAMS[regime]
    rng = _rng(d, salt=0)
    if rng.random() > p["p_stay"]:
        regime = 1 - regime
        p = REGIME_PARAMS[regime]
    z = _CHOL @ rng.standard_normal(len(FACTORS))
    f = {k: p["mu"][k] + p["sig"][k] * z[i] for i, k in enumerate(FACTORS)}
    return f, regime


def _gen_assets(d: date, f: dict, regime: int) -> dict:
    rng = _rng(d, salt=1)
    out = {}
    for sym, _name, _cls, load, idio in ASSETS:
        if sym == "CASH":
            out[sym] = 0.00012 + float(rng.normal(0.0, 0.0001))   # ~3% yield
            continue
        mu = sum(load[k] * f[k] for k in FACTORS)
        vol = idio * (1.7 if regime == 1 else 1.0)                # stress fattens tails
        out[sym] = mu + float(rng.normal(0.0, vol))
    return out


def _gen_macro(d: date, f: dict, prev: dict) -> dict:
    rng = _rng(d, salt=2)
    vix_target = (13.0 + 480.0 * max(0.0, -f["equity"])
                  + 900.0 * max(0.0, -f["credit"])
                  + (8.0 if f else 0.0))
    vix = float(np.clip(prev["vix"] + 0.25 * (vix_target - prev["vix"])
                        + rng.normal(0, 0.7), 9.0, 95.0))
    oas = float(np.clip(prev["oas"] - 2400.0 * f["credit"]
                        + rng.normal(0, 3.0), 150.0, 2200.0))
    yld = float(np.clip(prev["yld"] - 45.0 * f["rates"]
                        + rng.normal(0, 0.012), 0.15, 9.5))
    return {"vix": vix, "oas": oas, "yld": yld}


def ensure_data() -> pd.DataFrame:
    """Append missing trading days up to today (no-op when already current)."""
    if CSV_PATH.exists():
        df = pd.read_csv(CSV_PATH, parse_dates=["date"])
        last = df["date"].iloc[-1].date()
        prev = {"vix": float(df["vix"].iloc[-1]),
                "oas": float(df["oas"].iloc[-1]),
                "yld": float(df["yld"].iloc[-1])}
        regime = int(df["regime"].iloc[-1])
        start = last + timedelta(days=1)
    else:
        df = None
        prev = {"vix": 19.0, "oas": 380.0, "yld": 1.10}
        regime = 0
        start = date.fromisoformat(config.HISTORY_START)

    today = date.today()
    rows = []
    d = start
    while d <= today:
        if d.weekday() < 5:                       # weekdays only
            f, regime = _gen_day(d, regime)
            row = {"date": d.isoformat()}
            row.update({k: f[k] for k in FACTORS})
            row.update(_gen_assets(d, f, regime))
            row.update(_gen_macro(d, f, prev))
            row["regime"] = regime
            rows.append(row)
            prev = {"vix": row["vix"], "oas": row["oas"], "yld": row["yld"]}
        d += timedelta(days=1)

    if rows:
        new_df = pd.DataFrame(rows)
        new_df["date"] = pd.to_datetime(new_df["date"])
        df = new_df if df is None else pd.concat([df, new_df], ignore_index=True)
        df.to_csv(CSV_PATH, index=False)
        journal("data", f"market data auto-extended +{len(rows)} trading days → "
                        f"{str(df['date'].iloc[-1])[:10]}")
    elif df is None:
        raise RuntimeError("could not build market history")

    STATE["data_asof"] = str(df["date"].iloc[-1])[:10]
    STATE["data_rows"] = int(len(df))
    STATE["last_data_refresh"] = pd.Timestamp.now().isoformat(timespec="seconds")
    STATE["market_regime_model"] = REGIME_PARAMS[int(df["regime"].iloc[-1])]["name"]
    return df


def load() -> pd.DataFrame:
    """Lightweight read (no journaling) with mtime cache — used by the API."""
    global _CACHE, _CACHE_MTIME
    try:
        mtime = CSV_PATH.stat().st_mtime
    except FileNotFoundError:
        return ensure_data()
    if _CACHE is None or _CACHE_MTIME != mtime:
        _CACHE = pd.read_csv(CSV_PATH, parse_dates=["date"])
        _CACHE_MTIME = mtime
        STATE["data_asof"] = str(_CACHE["date"].iloc[-1])[:10]
        STATE["data_rows"] = int(len(_CACHE))
    return _CACHE


_CACHE: pd.DataFrame | None = None
_CACHE_MTIME: float = -1.0


def invalidate_cache() -> None:
    global _CACHE, _CACHE_MTIME
    _CACHE, _CACHE_MTIME = None, -1.0
