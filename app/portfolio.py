"""AI portfolio: signals → target weights → automatic rebalancing → equity curve."""
from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd

from . import config
from .data_engine import NAMES, SYMBOLS
from .features import FEATURES
from .state import STATE, journal

WEIGHTS0 = {
    "SPX": 0.30, "EAFE": 0.13, "EM": 0.07, "AGG": 0.15, "HYG": 0.08,
    "DBC": 0.05, "REIT": 0.05, "GLD": 0.05, "CASH": 0.12,
}
RISKY = [s for s in SYMBOLS if s != "CASH"]


def state() -> dict:
    if STATE.get("portfolio") is None:
        STATE["portfolio"] = {
            "weights": dict(WEIGHTS0),
            "target": dict(WEIGHTS0),
            "last_rebalance": None,
            "trades": [],
            "signals": [],
        }
    return STATE["portfolio"]


def current_weights() -> dict:
    return dict(state()["weights"])


def track_drift(df: pd.DataFrame) -> None:
    """Let market moves drift actual weights away from last rebalance."""
    pf = state()
    if not pf["last_rebalance"]:
        return
    sub = df[df["date"] > pd.Timestamp(pf["last_rebalance"])]
    if sub.empty:
        return
    rets = (1.0 + sub[SYMBOLS]).prod().to_numpy() - 1.0
    w = np.array([pf["weights"][s] for s in SYMBOLS]) * (1.0 + rets)
    total = w.sum()
    if total > 0:
        w = w / total
        pf["weights"] = {s: float(v) for s, v in zip(SYMBOLS, w)}


def refresh_signals(df: pd.DataFrame, panel: pd.DataFrame, bundle: dict) -> list[dict]:
    """Latest model → per-asset probability of up-day → constrained target weights."""
    pf = state()
    track_drift(df)

    latest = panel[panel["date"] == panel["date"].max()].set_index("symbol")
    clf, reg = bundle["clf"], bundle["reg"]

    probs, vols = {}, {}
    for sym in RISKY:
        x = latest.loc[sym, FEATURES].to_numpy(dtype=float).reshape(1, -1)
        probs[sym] = float(clf.predict_proba(x)[0, 1])
        vols[sym] = max(float(np.expm1(reg.predict(x)[0]) / 100.0), 0.004)

    # risk-adjusted edge, long-only, 90% risky budget + 10% cash buffer
    adj = {s: max((probs[s] - 0.5) * 2.0 / vols[s], 0.0) + 0.06 for s in RISKY}
    total = sum(adj.values()) or 1.0
    tgt = {s: adj[s] / total * 0.90 for s in RISKY}

    # cap single-name at 35%
    for _ in range(3):
        over = [s for s in RISKY if tgt[s] > 0.35]
        if not over:
            break
        excess = sum(tgt[s] - 0.35 for s in over)
        for s in over:
            tgt[s] = 0.35
        rest = [s for s in RISKY if tgt[s] < 0.35]
        rest_adj = sum(adj[s] for s in rest) or 1.0
        for s in rest:
            tgt[s] += excess * adj[s] / rest_adj
    tgt["CASH"] = max(0.05, 1.0 - sum(tgt.values()))
    renorm = sum(tgt.values())
    tgt = {s: v / renorm for s, v in tgt.items()}
    pf["target"] = tgt

    signals = []
    for sym in SYMBOLS:
        cur, tar = pf["weights"][sym], tgt[sym]
        drift = tar - cur
        if sym == "CASH":
            prob, label, action = 1.0, "IDLE YIELD", "HOLD"
        else:
            prob = probs[sym]
            if prob >= 0.560:
                label = "ACCUMULATE"
            elif prob >= 0.525:
                label = "BUY"
            elif prob <= 0.440:
                label = "REDUCE"
            elif prob <= 0.475:
                label = "SELL"
            else:
                label = "HOLD"
            action = ("BUY" if drift > 0.01 else "SELL" if drift < -0.01 else "HOLD")
        signals.append({
            "symbol": sym, "name": NAMES[sym], "p_up": prob,
            "vol_pred": vols.get(sym), "current": cur, "target": tar,
            "drift": drift, "label": label, "action": action,
        })
    pf["signals"] = signals
    buys = sum(1 for s in signals if s["action"] == "BUY")
    sells = sum(1 for s in signals if s["action"] == "SELL")
    journal("portfolio", f"AI signal refresh → {buys} buy / {sells} sell "
                         f"candidates · top conviction {max(RISKY, key=lambda s: probs[s])} "
                         f"({max(probs.values()):.1%} p-up)")
    return signals


def auto_rebalance_if_due(df: pd.DataFrame) -> bool:
    """Rebalance automatically on cadence or when weight drift is excessive."""
    pf = state()
    today = date.today()
    last = date.fromisoformat(pf["last_rebalance"]) if pf["last_rebalance"] else None

    cadence_due = last is None or (today - last).days >= config.REBALANCE_INTERVAL_DAYS
    drift = max(abs(pf["target"][s] - pf["weights"][s]) for s in SYMBOLS)
    if not cadence_due and drift < config.DRIFT_THRESHOLD:
        return False

    trades = []
    for sym in SYMBOLS:
        old, new = pf["weights"][sym], pf["target"][sym]
        if abs(new - old) > 0.002:
            trades.append({
                "date": today.isoformat(), "symbol": sym, "name": NAMES[sym],
                "side": "BUY" if new > old else "SELL",
                "from": round(old, 4), "to": round(new, 4),
                "notional": round(abs(new - old) * config.INITIAL_CAPITAL, 0),
            })
        pf["weights"][sym] = new
    pf["last_rebalance"] = today.isoformat()
    if trades:
        pf["trades"] = (trades + pf["trades"])[:25]
        journal("portfolio", f"auto-rebalance executed: {len(trades)} trades "
                             f"({'cadence' if cadence_due else 'drift-limit'})")
    else:
        journal("portfolio", "auto-rebalance check: weights already on target")
    return True


def equity_curve(df: pd.DataFrame, days: int = 401) -> dict:
    """Simulated AI portfolio vs SPX benchmark (rebalanced every 5 sessions)."""
    pf = state()
    target = np.array([pf["target"][s] for s in SYMBOLS])
    sub = df.tail(days)
    rets = sub[SYMBOLS].to_numpy(dtype=float)
    dates = pd.to_datetime(sub["date"]).dt.strftime("%Y-%m-%d").tolist()

    w = target.copy()
    eq, bench = [1.0], [1.0]
    for i in range(1, len(rets)):
        r = rets[i]
        port = float(w @ r)
        eq.append(eq[-1] * (1.0 + port))
        bench.append(bench[-1] * (1.0 + r[SYMBOLS.index("SPX")]))
        w = w * (1.0 + r)
        w = w / w.sum()
        if i % config.REBALANCE_INTERVAL_DAYS == 0:
            w = target.copy()

    value = config.INITIAL_CAPITAL * eq[-1]
    return {
        "dates": dates,
        "portfolio": [round(v, 4) for v in eq],
        "benchmark": [round(v, 4) for v in bench],
        "portfolio_value": round(value, 0),
        "total_return_pct": round((eq[-1] - 1.0) * 100.0, 2),
        "benchmark_return_pct": round((bench[-1] - 1.0) * 100.0, 2),
    }
