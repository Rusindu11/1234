"""ML quant primitives: Triple-Barrier Labeling, Purged K-Fold with Embargo, and Confidence Calibration."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass

import numpy as np
import pandas as pd
from sklearn.isotonic import IsotonicRegression
from sklearn.linear_model import LogisticRegression


@dataclass
class TripleBarrierResult:
    labels: pd.Series  # +1 (upper hit), -1 (lower hit), 0 (vertical timeout)
    t1_indices: pd.Series  # index where barrier was touched (needed for purging)
    returns: pd.Series


def triple_barrier_labels(
    close: pd.Series,
    atr: pd.Series,
    *,
    pt_mult: float = 2.0,
    sl_mult: float = 1.5,
    max_holding_bars: int = 12,
) -> TripleBarrierResult:
    """Compute Lopez de Prado triple-barrier labels strictly without leaking future features."""
    n = len(close)
    labels = np.zeros(n, dtype=int)
    t1 = np.arange(n, dtype=int)
    rets = np.zeros(n, dtype=float)

    c_arr = close.to_numpy(dtype=float)
    a_arr = atr.to_numpy(dtype=float)

    for i in range(n - 1):
        entry = c_arr[i]
        vol = a_arr[i]
        if entry <= 0 or vol <= 0 or np.isnan(vol):
            t1[i] = i
            continue
        upper = entry + pt_mult * vol
        lower = entry - sl_mult * vol
        end_idx = min(n - 1, i + max_holding_bars)

        hit_label = 0
        hit_idx = end_idx
        for j in range(i + 1, end_idx + 1):
            px = c_arr[j]
            if px >= upper:
                hit_label = 1
                hit_idx = j
                break
            if px <= lower:
                hit_label = -1
                hit_idx = j
                break

        labels[i] = hit_label
        t1[i] = hit_idx
        rets[i] = (c_arr[hit_idx] - entry) / entry

    return TripleBarrierResult(
        labels=pd.Series(labels, index=close.index, name="label"),
        t1_indices=pd.Series(t1, index=close.index, name="t1"),
        returns=pd.Series(rets, index=close.index, name="ret"),
    )


class PurgedKFold:
    """Purged K-Fold cross-validator with post-test embargo to eliminate temporal label overlap leakage."""

    def __init__(self, n_splits: int = 5, embargo_pct: float = 0.02) -> None:
        if n_splits < 2:
            raise ValueError("n_splits must be >= 2")
        self.n_splits = n_splits
        self.embargo_pct = embargo_pct

    def split(self, n_samples: int, t1_indices: np.ndarray | pd.Series) -> Iterator[tuple[np.ndarray, np.ndarray]]:
        t1 = np.asarray(t1_indices, dtype=int)
        if len(t1) != n_samples:
            raise ValueError("t1_indices length must equal n_samples")

        indices = np.arange(n_samples)
        embargo = max(1, int(n_samples * self.embargo_pct))
        fold_sizes = np.full(self.n_splits, n_samples // self.n_splits, dtype=int)
        fold_sizes[: n_samples % self.n_splits] += 1

        current = 0
        for fold_size in fold_sizes:
            test_start, test_end = current, current + fold_size
            current = test_end
            test_idx = indices[test_start:test_end]

            # Purge any training sample whose label horizon [i, t1[i]] overlaps [test_start, test_end - 1]
            # AND apply embargo after test_end
            embargo_end = min(n_samples, test_end + embargo)
            train_mask = np.ones(n_samples, dtype=bool)
            train_mask[test_start:embargo_end] = False

            for i in range(0, test_start):
                if t1[i] >= test_start:
                    train_mask[i] = False

            yield indices[train_mask], test_idx


class ConfidenceCalibrator:
    """Calibrates raw agent confidence scores to empirical hit probabilities (Platt or Isotonic)."""

    def __init__(self, method: str = "platt") -> None:
        self.method = method
        self._platt: LogisticRegression | None = None
        self._iso: IsotonicRegression | None = None
        self._fitted = False

    def fit(self, raw_scores: np.ndarray, binary_outcomes: np.ndarray) -> ConfidenceCalibrator:
        x = np.asarray(raw_scores, dtype=float).reshape(-1, 1)
        y = np.asarray(binary_outcomes, dtype=int)
        if len(np.unique(y)) < 2 or len(y) < 10:
            self._fitted = False
            return self
        if self.method == "isotonic":
            self._iso = IsotonicRegression(y_min=0.05, y_max=0.95, out_of_bounds="clip")
            self._iso.fit(x.ravel(), y)
        else:
            self._platt = LogisticRegression(C=1.0)
            self._platt.fit(x, y)
        self._fitted = True
        return self

    def calibrate(self, raw_score: float) -> float:
        clipped = float(min(0.99, max(0.01, raw_score)))
        if not self._fitted:
            return clipped
        if self._iso is not None:
            return float(np.clip(self._iso.predict([clipped])[0], 0.05, 0.95))
        if self._platt is not None:
            prob = float(self._platt.predict_proba([[clipped]])[0, 1])
            return float(np.clip(prob, 0.05, 0.95))
        return clipped
