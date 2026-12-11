"""AladdinAI — FastAPI app: REST API + dashboard + auto-scheduler bootstrap."""
from __future__ import annotations

import threading
import time
from contextlib import asynccontextmanager
from datetime import datetime

import numpy as np
from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import config, data_engine, portfolio, risk, scheduler, trainer
from .data_engine import FACTORS, SYMBOLS
from .state import STATE, journal, journal_tail

_cache: dict = {"ts": 0.0, "payload": None}
_train_lock = threading.Lock()


def _status_payload() -> dict:
    return {
        "now": datetime.now().isoformat(timespec="seconds"),
        "is_training": STATE["is_training"],
        "current_step": STATE["current_step"],
        "training_started_at": STATE["training_started_at"],
        "last_training": STATE["last_training"],
        "last_training_date": STATE["last_training_date"],
        "last_training_summary": STATE["last_training_summary"],
        "next_training": scheduler.next_run_time().isoformat(timespec="seconds"),
        "train_time": f"{config.TRAIN_HOUR:02d}:{config.TRAIN_MINUTE:02d}",
        "model_version": STATE["model_version"],
        "champion_version": STATE["champion_version"],
        "champion_auc": STATE["champion_auc"],
        "scheduler_alive": STATE["scheduler_alive"],
        "data_asof": STATE["data_asof"],
        "data_rows": STATE["data_rows"],
        "journal": journal_tail(50),
    }


def _build_dashboard() -> dict:
    df = data_engine.load()
    pf = portfolio.state()
    w_now = np.array([pf["weights"][s] for s in SYMBOLS])
    w_tgt = np.array([pf["target"][s] for s in SYMBOLS])

    equity = portfolio.equity_curve(df)
    snap = risk.snapshot(df, w_now)
    value = equity["portfolio_value"]

    # regime read-out: where is 20d market vol right now?
    mret = df[["SPX", "EAFE", "EM", "HYG", "REIT"]].mean(axis=1)
    v20 = mret.rolling(20).std().dropna()
    pct = float((v20 <= v20.iloc[-1]).mean())
    regime_label = "RISK-OFF" if pct > 0.75 else "RISK-ON" if pct < 0.25 else "NEUTRAL"

    # metrics history
    metrics_hist = []
    try:
        with open(config.MODEL_DIR / "metrics_history.jsonl", encoding="utf-8") as fh:
            metrics_hist = [__import__("json").loads(line) for line in fh if line.strip()]
        metrics_hist = metrics_hist[-40:]
    except FileNotFoundError:
        pass

    # champion metadata
    champ = {}
    try:
        import json as _json
        champ = _json.loads((config.MODEL_DIR / "champion.json").read_text())
    except Exception:  # noqa: BLE001
        pass

    # volatility forecast series
    vol_fc = []
    try:
        import pandas as _pd
        vf = _pd.read_csv(config.MODEL_DIR / "vol_forecast.csv")
        vol_fc = [{"date": r["date"], "forecast": round(float(r["forecast"]) * 100, 3),
                   "realized": round(float(r["realized"]) * 100, 3)}
                  for _, r in vf.iterrows()]
    except FileNotFoundError:
        pass

    last = df.iloc[-1]
    payload = {
        "kpi": {
            **snap,
            "port_value": value,
            "total_return_pct": equity["total_return_pct"],
            "benchmark_return_pct": equity["benchmark_return_pct"],
            "auc": champ.get("metrics", {}).get("auc"),
            "acc": champ.get("metrics", {}).get("acc"),
            "baseline_acc": champ.get("metrics", {}).get("baseline_acc"),
            "vol_corr": champ.get("metrics", {}).get("vol_corr"),
            "vix": round(float(last["vix"]), 1),
            "oas": round(float(last["oas"]), 0),
            "yld": round(float(last["yld"]), 2),
            "regime": regime_label,
            "regime_pct": round(pct, 3),
        },
        "equity": equity,
        "vol_forecast": vol_fc,
        "rolling_var": risk.rolling_var(df, w_now),
        "metrics": metrics_hist,
        "importance": champ.get("importance", [])[:10],
        "exposures": risk.factor_exposures(df, w_now),
        "allocation": {
            "symbols": SYMBOLS,
            "current": [round(v, 4) for v in w_now],
            "target": [round(v, 4) for v in w_tgt],
        },
        "stress": risk.stress_table(df, w_now, value),
        "signals": pf["signals"],
        "trades": pf["trades"],
        "last_rebalance": pf["last_rebalance"],
        "risk_limit_pct": round(config.RISK_LIMIT_10D * 100, 1),
        "champion": {k: champ.get(k) for k in
                     ("version", "trained_at", "n_train", "n_test", "reason")},
    }
    return payload


def _dashboard() -> dict:
    now = time.time()
    if _cache["payload"] is not None and now - _cache["ts"] < config.DASHBOARD_CACHE_TTL:
        payload = dict(_cache["payload"])
    else:
        payload = _build_dashboard()
        _cache["payload"] = payload
        _cache["ts"] = now
    payload = dict(payload)
    payload["status"] = _status_payload()
    return payload


def _safe_train(reason: str) -> None:
    try:
        trainer.run_training(reason)
    except Exception:  # noqa: BLE001 — already journaled
        pass


@asynccontextmanager
async def lifespan(_app: FastAPI):
    trainer.hydrate_from_disk()
    threading.Thread(target=scheduler.start_scheduler, daemon=True,
                     name="aladdinai-scheduler").start()
    yield


app = FastAPI(title="AladdinAI — Auto-Training Risk Intelligence", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=str(config.STATIC_DIR)), name="static")


@app.get("/")
def index() -> FileResponse:
    return FileResponse(config.STATIC_DIR / "index.html")


@app.get("/api/status")
def status() -> dict:
    return _status_payload()


@app.get("/api/dashboard")
def dashboard() -> dict:
    return _dashboard()


@app.post("/api/train")
def trigger_train() -> JSONResponse:
    if STATE["is_training"]:
        return JSONResponse({"ok": False, "error": "training already in progress"},
                            status_code=409)
    with _train_lock:
        threading.Thread(target=_safe_train, args=("manual",), daemon=True).start()
    journal("api", "manual training triggered from dashboard")
    return JSONResponse({"ok": True, "message": "manual training started"})
