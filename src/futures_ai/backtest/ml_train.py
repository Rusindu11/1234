"""ML quant training with walk-forward validation.

Anti-leakage protocol
---------------------
For a horizon ``h`` (bars ahead):

1. Labels: ``y[i] = 1 if close[i+h] / close[i] - 1 > +theta`` else ``0`` if
   ``< -theta``; neutral bars (inside the theta band) are **dropped** from
   training, which denoises the signal and avoids forcing the model to predict
   noise.  ``theta`` defaults to 0.15x ATR so labels scale with volatility.
2. Purging: the final ``h`` rows of every training fold are removed, because
   their labels read prices inside the validation fold.
3. Walk-forward: fold *k* trains on ``[:t_k - h]`` and validates on
   ``[t_k : t_{k+1} - h]``; folds never overlap in the validation window.
4. Metrics reported: accuracy, log-loss and — most importantly — the
   **out-of-sample directional hit-rate after costs** (fee+slippage bps), which
   is the only number that matters for profitability.

The model is a ``HistGradientBoostingClassifier`` (matches the design doc
"ML Quant (HistGBDT)"), which handles non-linearities and missing values.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone

import numpy as np

from ..config import EXEC, MODEL_DIR
from ..features.engine import ENGINE
from ..schemas import Candle, FEATURE_NAMES

log = logging.getLogger(__name__)


@dataclass
class TrainResult:
    model: object
    meta: dict
    folds: list[dict] = field(default_factory=list)
    feature_importance: dict[str, float] = field(default_factory=dict)

    def summary(self) -> str:
        m = self.meta
        return (
            f"valid_acc={m['valid_accuracy']:.3f} hit_after_cost={m['hit_after_cost']:.3f} "
            f"logloss={m['valid_logloss']:.3f} n_train={m['n_train']} h={m['horizon']}"
        )


def make_labels(closes: np.ndarray, atr_pct: np.ndarray, horizon: int, atr_mult: float = 0.15) -> tuple[np.ndarray, np.ndarray]:
    """Return ``(labels, valid_mask, horizon)``.

    ``labels``: 1 up, 0 down, -1 neutral (masked out of training).
    """
    n = len(closes)
    labels = np.full(n, -1, dtype=int)
    mask = np.zeros(n, dtype=bool)
    for i in range(n - horizon):
        fwd = closes[i + horizon] / max(closes[i], 1e-12) - 1.0
        theta = max(1e-6, atr_pct[i] / 100.0 * atr_mult)
        if fwd > theta:
            labels[i] = 1
            mask[i] = True
        elif fwd < -theta:
            labels[i] = 0
            mask[i] = True
    return labels, mask


def _new_model(**kw):
    from sklearn.ensemble import HistGradientBoostingClassifier

    params = dict(
        max_depth=4,
        max_iter=260,
        learning_rate=0.045,
        min_samples_leaf=80,
        l2_regularization=1.0,
        early_stopping=False,
        random_state=42,
    )
    params.update(kw)
    return HistGradientBoostingClassifier(**params)


def train(
    candles: list[Candle],
    horizon: int = 3,
    folds: int = 4,
    fee_bps: float | None = None,
    slippage_bps: float | None = None,
    min_rows: int = 150,
) -> TrainResult:
    """Walk-forward train + validate; returns the final model fit on all data."""
    from sklearn.metrics import accuracy_score, log_loss

    fee = EXEC.taker_fee_bps if fee_bps is None else fee_bps
    slip = EXEC.slippage_bps if slippage_bps is None else slippage_bps
    cost_bps = 2 * (fee + slip)

    X, closes, _ = ENGINE.matrix(candles)
    atr_pct = X[:, FEATURE_NAMES.index("atr_pct")]
    y, mask = make_labels(closes, atr_pct, horizon)

    # drop warmup rows and label-less tail
    valid_rows = np.array([i for i in range(len(X)) if mask[i] and X[i, FEATURE_NAMES.index("realized_vol_pct")] > 0])
    if len(valid_rows) < min_rows:
        raise ValueError(f"not enough rows: {len(valid_rows)} < {min_rows}")
    Xv, yv, cv = X[valid_rows], y[valid_rows], closes[valid_rows]
    n = len(valid_rows)

    fold_edges = np.linspace(0, n, folds + 2, dtype=int)
    results = []
    oos_pred = np.full(n, -1)
    for k in range(folds):
        tr_end = fold_edges[k + 1]
        va_start, va_end = fold_edges[k + 1], fold_edges[k + 2]
        # purge: remove the last `horizon` rows of train (labels overlap valid)
        tr_end_purged = max(0, tr_end - horizon)
        if tr_end_purged < min_rows // 2 or va_end <= va_start:
            continue
        model = _new_model()
        model.fit(Xv[:tr_end_purged], yv[:tr_end_purged])
        p = model.predict_proba(Xv[va_start:va_end])[:, 1]
        pred = (p > 0.5).astype(int)
        oos_pred[va_start:va_end] = pred
        acc = accuracy_score(yv[va_start:va_end], pred)
        try:
            ll = log_loss(yv[va_start:va_end], p, labels=[0, 1])
        except ValueError:
            ll = float("nan")
        results.append({"fold": k, "n_train": int(tr_end_purged), "n_valid": int(va_end - va_start), "accuracy": float(acc), "logloss": float(ll), "p_up_mean": float(np.mean(p))})

    # ---- economic metric: hit rate after costs ---- #
    scored = oos_pred >= 0
    if scored.sum() > 0:
        idx = np.where(scored)[0]
        fwd_ret_bps = np.array(
            [(cv[i + horizon] / cv[i] - 1.0) * 10_000 if i + horizon < n else 0.0 for i in idx]
        )
        signed = np.where(oos_pred[idx] == 1, fwd_ret_bps, -fwd_ret_bps)
        net = signed - cost_bps
        hit_after_cost = float(np.mean(net > 0))
        avg_net = float(np.mean(net))
    else:
        hit_after_cost = 0.0
        avg_net = 0.0

    accs = [r["accuracy"] for r in results] or [0.5]
    final = _new_model()
    fit_mask = np.ones(n, dtype=bool)
    fit_mask[-horizon:] = False
    final.fit(Xv[fit_mask], yv[fit_mask])

    imp = _permutation_importance(final, Xv[fit_mask], yv[fit_mask])
    meta = {
        "trained_at": datetime.now(timezone.utc).isoformat(),
        "horizon": horizon,
        "n_train": int(fit_mask.sum()),
        "n_rows": int(n),
        "valid_accuracy": float(np.mean(accs)),
        "valid_logloss": float(np.nanmean([r["logloss"] for r in results])) if results else float("nan"),
        "hit_after_cost": hit_after_cost,
        "avg_net_bps": avg_net,
        "cost_bps": cost_bps,
        "features": list(FEATURE_NAMES),
        "folds": results,
        "label_rule": f"forward {horizon} bars, |ret| > 0.15*ATR",
        "symbols": sorted({c.symbol for c in candles}),
        "bars": len(candles),
    }
    return TrainResult(model=final, meta=meta, folds=results, feature_importance=imp)


def _permutation_importance(model, X: np.ndarray, y: np.ndarray, n_repeats: int = 3) -> dict[str, float]:
    """Cheap permutation importance on a capped sample (audit/diagnostics only)."""
    rng = np.random.default_rng(0)
    n = min(len(X), 1500)
    idx = rng.choice(len(X), size=n, replace=False) if len(X) > n else np.arange(len(X))
    Xs, ys = X[idx], y[idx]
    base = float(np.mean(model.predict(Xs) == ys))
    out: dict[str, float] = {}
    for j, name in enumerate(FEATURE_NAMES):
        col = Xs[:, j].copy()
        drops = []
        for _ in range(n_repeats):
            Xs[:, j] = rng.permutation(Xs[:, j])
            drops.append(base - float(np.mean(model.predict(Xs) == ys)))
        Xs[:, j] = col
        out[name] = round(float(np.mean(drops)), 5)
    return dict(sorted(out.items(), key=lambda kv: -abs(kv[1])))


def save_model(result: TrainResult, path=None) -> str:
    import joblib
    from pathlib import Path

    from .. import config as _cfg

    p = Path(path) if path else (Path(_cfg.MODEL_DIR) / "ml_quant.joblib")
    p.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump({"model": result.model, "meta": result.meta, "importance": result.feature_importance}, p)
    (p.parent / "ml_quant.meta.json").write_text(json.dumps({**result.meta, "importance": result.feature_importance}, indent=2))
    return str(p)
