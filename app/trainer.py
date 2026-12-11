"""Daily training pipeline: data → features → models → evaluation → promote.

Runs automatically:
  * once at startup when no model exists (bootstrap)
  * every day at config.TRAIN_HOUR:TRAIN_MINUTE (scheduler)
  * manually via POST /api/train
"""
from __future__ import annotations

import json
import shutil
import time
from datetime import datetime

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier, HistGradientBoostingRegressor
from sklearn.inspection import permutation_importance
from sklearn.metrics import (accuracy_score, brier_score_loss, mean_absolute_error,
                             roc_auc_score)

from . import config, data_engine
from .features import FEATURES
from .state import STATE, journal

HOLDOUT_DAYS = 63


def _append_jsonl(path, obj) -> None:
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(obj) + "\n")


def hydrate_from_disk() -> None:
    """Pick up artifacts from previous runs after a server restart."""
    champ_json = config.MODEL_DIR / "champion.json"
    if champ_json.exists():
        try:
            champ = json.loads(champ_json.read_text())
            STATE["model_version"] = max(int(STATE["model_version"] or 0),
                                         int(champ.get("version") or 0))
            STATE["champion_version"] = champ.get("version")
            STATE["champion_auc"] = champ.get("metrics", {}).get("auc")
            STATE["last_training"] = champ.get("trained_at")
            STATE["last_training_date"] = (champ.get("trained_at") or "")[:10] or None
            journal("train", f"restored champion v{champ.get('version')} "
                             f"(AUC {champ.get('metrics', {}).get('auc', 0):.4f}) "
                             f"from disk")
        except Exception as exc:  # noqa: BLE001
            journal("train", f"could not restore champion state: {exc}", "error")


def run_training(reason: str = "daily") -> dict:
    if STATE["is_training"]:
        return {"ok": False, "error": "a training run is already in progress"}

    STATE["is_training"] = True
    STATE["training_started_at"] = datetime.now().isoformat(timespec="seconds")
    STATE["current_step"] = "initialising"
    STATE["last_attempt"] = datetime.now().isoformat(timespec="seconds")
    started = time.time()
    attempt = int(STATE.get("attempt_count") or 0) + 1
    STATE["attempt_count"] = attempt
    journal("train", f"▶ training run #{attempt} started (reason: {reason})")

    try:
        # 1 — data ------------------------------------------------------------
        STATE["current_step"] = "Auto-extending market data to today"
        df = data_engine.ensure_data()
        data_engine.invalidate_cache()

        # 2 — features --------------------------------------------------------
        STATE["current_step"] = "Building feature matrix (17 features × 9 assets)"
        panel = _build(df)

        uniq = np.sort(panel["date"].unique())
        test_start = uniq[-HOLDOUT_DAYS]
        test_mask = panel["date"].values >= test_start
        train_mask = ~test_mask

        X = panel[FEATURES].to_numpy(dtype=float)
        y = panel["y_dir"].to_numpy(dtype=int)
        yv = panel["y_vol"].to_numpy(dtype=float)
        X_tr, y_tr, yv_tr = X[train_mask], y[train_mask], yv[train_mask]
        X_te, y_te, yv_te = X[test_mask], y[test_mask], yv[test_mask]
        if len(np.unique(y_tr)) < 2 or len(np.unique(y_te)) < 2:
            raise RuntimeError("degenerate label distribution in train/test split")

        # 3 — direction model -------------------------------------------------
        STATE["current_step"] = f"Fitting direction model on {len(X_tr):,} samples"
        clf = HistGradientBoostingClassifier(
            max_iter=250, learning_rate=0.07, max_depth=6, l2_regularization=1.0,
            early_stopping=True, validation_fraction=0.15, random_state=42)
        clf.fit(X_tr, y_tr)

        # 4 — volatility model ------------------------------------------------
        STATE["current_step"] = f"Fitting volatility model on {len(X_tr):,} samples"
        reg = HistGradientBoostingRegressor(
            max_iter=250, learning_rate=0.07, max_depth=6, l2_regularization=1.0,
            early_stopping=True, validation_fraction=0.15, random_state=42)
        reg.fit(X_tr, yv_tr)

        # 5 — evaluation ------------------------------------------------------
        STATE["current_step"] = "Evaluating on 63-day holdout"
        p = clf.predict_proba(X_te)[:, 1]
        auc = float(roc_auc_score(y_te, p))
        acc = float(accuracy_score(y_te, p >= 0.5))
        baseline = float(accuracy_score(y_te, X_te[:, FEATURES.index("ret5")] > 0))
        brier = float(brier_score_loss(y_te, p))
        v_pred = reg.predict(X_te)
        vol_mae = float(mean_absolute_error(yv_te, v_pred))
        vol_corr = (float(np.corrcoef(v_pred, yv_te)[0, 1])
                    if np.std(v_pred) > 1e-9 and np.std(yv_te) > 1e-9 else 0.0)

        # 6 — feature importance ----------------------------------------------
        STATE["current_step"] = "Ranking feature importance (permutation)"
        perm = permutation_importance(clf, X_te, y_te, n_repeats=5,
                                      random_state=42, scoring="roc_auc")
        importance = sorted(
            ([n, float(v)] for n, v in zip(FEATURES, perm.importances_mean)),
            key=lambda t: -t[1])

        # 7 — champion comparison ---------------------------------------------
        STATE["current_step"] = "Comparing with champion model"
        champ_json = config.MODEL_DIR / "champion.json"
        prev = json.loads(champ_json.read_text()) if champ_json.exists() else None
        prev_auc = prev["metrics"]["auc"] if prev else None
        promoted = prev is None or auc >= prev_auc - 0.003

        metrics = {"auc": auc, "acc": acc, "baseline_acc": baseline, "brier": brier,
                   "vol_mae": vol_mae, "vol_corr": vol_corr}
        trained_at = datetime.now().isoformat(timespec="seconds")
        version = int(STATE["model_version"] or 0) + 1

        # 8 — persist ---------------------------------------------------------
        STATE["current_step"] = "Saving model artifacts"
        bundle = {"clf": clf, "reg": reg, "features": FEATURES,
                  "importance": importance, "metrics": metrics,
                  "trained_at": trained_at, "version": version,
                  "n_train": int(train_mask.sum()), "n_test": int(test_mask.sum())}
        model_path = config.MODEL_DIR / f"model_v{version}.joblib"
        joblib.dump(bundle, model_path, compress=3)
        if promoted:
            shutil.copyfile(model_path, config.MODEL_DIR / "champion.joblib")
            champ_json.write_text(json.dumps({
                "version": version, "features": FEATURES, "metrics": metrics,
                "importance": importance, "trained_at": trained_at,
                "n_train": bundle["n_train"], "n_test": bundle["n_test"],
                "reason": reason,
            }, indent=2))
            STATE["champion_version"] = version
            STATE["champion_auc"] = auc

        # 9 — forecast series for the dashboard --------------------------------
        recent = panel[panel["date"].values >= uniq[-120]].copy()
        recent["forecast"] = (np.expm1(reg.predict(recent[FEATURES].to_numpy(float)))
                              / 100.0)
        vol_fc = recent.groupby("date", as_index=False).agg(
            forecast=("forecast", "mean"), realized=("vol20", "mean"))
        vol_fc["date"] = pd.to_datetime(vol_fc["date"]).dt.strftime("%Y-%m-%d")
        vol_fc.to_csv(config.MODEL_DIR / "vol_forecast.csv", index=False)

        entry = {"run": attempt, "version": version, "date": datetime.now().date().isoformat(),
                 "reason": reason, **metrics, "promoted": promoted,
                 "prev_auc": prev_auc, "n_train": bundle["n_train"],
                 "n_test": bundle["n_test"], "duration_s": round(time.time() - started, 1),
                 "finished_at": trained_at}
        _append_jsonl(config.MODEL_DIR / "metrics_history.jsonl", entry)
        STATE["last_training_summary"] = entry
        STATE["model_version"] = version
        STATE["last_training"] = trained_at
        STATE["last_training_date"] = entry["date"]

        # 10 — downstream automation -------------------------------------------
        STATE["current_step"] = "Generating AI trade signals"
        from . import portfolio
        portfolio.refresh_signals(df, panel, bundle)
        STATE["current_step"] = "Checking auto-rebalance rules"
        portfolio.auto_rebalance_if_due(df)

        verdict = ("★ promoted to champion" if promoted
                   else f"champion held (prev AUC {prev_auc:.4f})")
        journal("train", f"✔ run #{attempt} finished in {entry['duration_s']}s — "
                         f"AUC {auc:.4f} · acc {acc:.3f} (baseline {baseline:.3f}) "
                         f"· vol-ρ {vol_corr:.2f} → {verdict}")
        return {"ok": True, **entry}

    except Exception as exc:  # noqa: BLE001 — surfaced to the journal/UI
        journal("train", f"✘ training failed: {exc}", "error")
        raise
    finally:
        STATE["is_training"] = False
        STATE["current_step"] = ""
        STATE["training_started_at"] = None


def _build(df):
    from .features import build_panel
    return build_panel(df)
