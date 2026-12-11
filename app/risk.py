"""Risk engine: VaR / CVaR / factor exposure / stress scenarios (incl. AI tail)."""
from __future__ import annotations

import numpy as np

from . import config
from .data_engine import ASSETS, FACTORS, IDIO_VOLS, LOADINGS, SYMBOLS

SCENARIOS = [
    {"name": "2008 Global Financial Crisis",
     "factors": {"equity": -0.28, "rates": 0.08, "credit": -0.22,
                 "commodities": -0.30, "fx": 0.06}},
    {"name": "2020 COVID Crash",
     "factors": {"equity": -0.33, "rates": 0.05, "credit": -0.15,
                 "commodities": -0.40, "fx": 0.04}},
    {"name": "2022 Rate Shock",
     "factors": {"equity": -0.18, "rates": -0.14, "credit": -0.10,
                 "commodities": -0.15, "fx": 0.08}},
    {"name": "1970s Stagflation",
     "factors": {"equity": -0.15, "rates": -0.10, "credit": -0.08,
                 "commodities": 0.25, "fx": -0.05}},
]


def _asset_stress(fshock: dict) -> dict[str, float]:
    """Map factor shocks to asset-level price shocks (+ idio cushion for cyclicals)."""
    fvec = np.array([fshock[k] for k in FACTORS])
    out = {}
    for i, (sym, _n, _c, load, _v) in enumerate(ASSETS):
        shock = float(LOADINGS[i] @ fvec)
        if load["equity"] >= 0.3:                     # cyclical risk assets
            shock -= IDIO_VOLS[i] * 8                 # 8-day idio drawdown cushion
        out[sym] = shock
    return out


def stress_table(df, w: np.ndarray, value: float) -> list[dict]:
    rows = []
    for sc in SCENARIOS:
        contrib = _asset_stress(sc["factors"])
        pnl = float(sum(w[i] * contrib[SYMBOLS[i]] for i in range(len(SYMBOLS))))
        driver = min(contrib, key=contrib.get)
        rows.append({
            "name": sc["name"], "pnl_pct": round(pnl * 100.0, 2),
            "pnl_value": round(pnl * value, 0),
            "driver": f"{driver} {contrib[driver] * 100:.1f}%",
            "factors": {k: round(v * 100, 1) for k, v in sc["factors"].items()},
            "breach": pnl < config.RISK_LIMIT_10D,
            "kind": "historical",
        })

    # ---- AI-generated tail scenario (Monte-Carlo, 10-day horizon) -----------
    Fm = df[FACTORS].tail(250).to_numpy(dtype=float)
    mu10 = Fm.mean(axis=0) * 10.0
    cov10 = np.cov(Fm.T) * 10.0
    rng = np.random.default_rng(42)
    paths = rng.multivariate_normal(mu10, cov10, size=6000)
    idio = rng.normal(0.0, 1.0, size=(6000, len(SYMBOLS))) * (IDIO_VOLS * np.sqrt(10.0))
    asset_r = paths @ LOADINGS.T + idio
    port = asset_r @ w
    k = max(1, int(0.05 * len(port)))
    worst = np.argsort(port)[:k]
    tail_f = paths[worst].mean(axis=0)
    tail_pnl = float(port[worst].mean())
    fshock = {f: float(v) for f, v in zip(FACTORS, tail_f)}
    driver = max(fshock, key=lambda f: abs(fshock[f]))
    rows.append({
        "name": "AI Model Tail (10-day, worst 5%)",
        "pnl_pct": round(tail_pnl * 100.0, 2),
        "pnl_value": round(tail_pnl * value, 0),
        "driver": f"{driver} {fshock[driver] * 100:.1f}%",
        "factors": {k2: round(v * 100, 1) for k2, v in fshock.items()},
        "breach": tail_pnl < config.RISK_LIMIT_10D,
        "kind": "ai",
    })
    rows.sort(key=lambda r: r["pnl_pct"])
    return rows


def snapshot(df, w: np.ndarray) -> dict:
    """Core portfolio risk KPIs from the last 250 sessions."""
    rets = df[SYMBOLS].tail(250).to_numpy(dtype=float) @ w
    mu, sd = float(rets.mean()), float(rets.std(ddof=1))
    var95 = -float(np.percentile(rets, 5))
    var99 = -float(np.percentile(rets, 1))
    tail = rets[rets <= np.percentile(rets, 5)]
    cvar95 = -float(tail.mean()) if len(tail) else var95
    vol_ann = sd * np.sqrt(config.TRADING_DAYS_PER_YEAR)
    sharpe = ((mu * config.TRADING_DAYS_PER_YEAR - 0.042) / vol_ann) if vol_ann > 0 else 0.0
    curve = np.cumprod(1.0 + rets)
    maxdd = float((curve / np.maximum.accumulate(curve) - 1.0).min())
    win = float((rets > 0).mean())
    return {
        "var95_pct": round(var95 * 100, 2),
        "var99_pct": round(var99 * 100, 2),
        "cvar95_pct": round(cvar95 * 100, 2),
        "param_var95_pct": round(1.645 * sd * 100, 2),
        "vol_ann_pct": round(vol_ann * 100, 2),
        "sharpe": round(sharpe, 2),
        "maxdd_pct": round(maxdd * 100, 2),
        "win_rate_pct": round(win * 100, 1),
        "ret_10d_pct": round(float(rets[-10:].sum()) * 100, 2),
    }


def factor_exposures(df, w: np.ndarray) -> list[dict]:
    """OLS betas of portfolio returns on the 5 risk factors (last 250 days)."""
    Fm = df[FACTORS].tail(250).to_numpy(dtype=float)
    pret = df[SYMBOLS].tail(250).to_numpy(dtype=float) @ w
    beta, *_ = np.linalg.lstsq(Fm, pret, rcond=None)
    return [{"factor": f, "beta": round(float(b), 3),
             "pct_per_100": round(float(b) * 100.0, 1)}
            for f, b in zip(FACTORS, beta)]


def rolling_var(df, w: np.ndarray, window: int = 60, lookback: int = 180) -> list[dict]:
    rets = df[SYMBOLS].tail(lookback + window).to_numpy(dtype=float) @ w
    dates = df["date"].tail(lookback + window)
    out = []
    for i in range(window, len(rets)):
        seg = rets[i - window:i]
        out.append({
            "date": str(dates.iloc[i])[:10],
            "var95": round(-float(np.percentile(seg, 5)) * 100, 2),
            "ret": round(float(rets[i]) * 100, 2),
        })
    return out
