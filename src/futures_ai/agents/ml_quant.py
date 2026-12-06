"""2. ML quant agent - HistGradientBoosting classifier over the 18 features.

Model contract
--------------
* Trained on strictly forward-shifted labels: for bar *i* the label is
  ``sign(close[i+h] - close[i])`` where ``h`` is the horizon in bars.  Labels
  therefore use future data only for *supervision*, never as a feature, and
  training samples are purged so that the last ``h`` rows of a fold are never
  used (avoids label leakage across the train/valid boundary).
* Inference maps ``predict_proba`` to a direction in [-1, 1]:
  ``direction = 2*p_up - 1`` and ``confidence = max(p_up, 1-p_up)``.
* If no model is loaded the agent abstains instead of inventing a signal.  This
  is intentional: an untrained "AI" vote is worse than no vote.
"""

from __future__ import annotations

import logging
from pathlib import Path

import joblib
import numpy as np

from ..config import MODEL_DIR
from ..schemas import FEATURE_NAMES, AgentSignal
from .base import Agent, AgentContext, clip

log = logging.getLogger(__name__)


class MLQuantAgent(Agent):
    name = "ml_quant"
    horizon = "5m"
    min_bars = 80

    def __init__(self, model_path: Path | None = None, horizon: int = 3) -> None:
        from .. import config as _cfg

        self.model_path = Path(model_path) if model_path else Path(_cfg.MODEL_DIR) / "ml_quant.joblib"
        self._horizon_bars = horizon
        self.horizon = f"{horizon}-bar"
        self._model = None
        self._meta: dict = {}
        self.load()

    # ------------------------------------------------------------------ #
    def load(self) -> bool:
        self.model_path = Path(self.model_path)
        if self.model_path.exists():
            try:
                blob = joblib.load(self.model_path)
                self._model = blob["model"]
                self._meta = blob.get("meta", {})
                log.info(
                    "ml_quant loaded %s (acc=%.3f trained_on=%s)",
                    self.model_path.name,
                    self._meta.get("valid_accuracy", 0.0),
                    self._meta.get("trained_at", "?"),
                )
                return True
            except Exception as exc:  # noqa: BLE001
                log.error("ml_quant load failed: %s", exc)
                self._model = None
        return False

    @property
    def ready(self) -> bool:
        return self._model is not None

    def _signal(self, ctx: AgentContext) -> AgentSignal:
        if self._model is None and not self.load():
            return self.abstain(ctx, "no trained model loaded (run scripts/train_ml.py)", 0.0)

        x = np.array([[ctx.features.get(k) for k in FEATURE_NAMES]], dtype=float)
        proba = self._model.predict_proba(x)[0]
        classes = list(getattr(self._model, "classes_", [0, 1]))
        p_up = float(proba[classes.index(1)]) if 1 in classes else 0.5
        direction = clip(2.0 * p_up - 1.0)
        conf = float(max(p_up, 1 - p_up))

        # shrink confidence when the model's own validation accuracy is weak
        edge = abs(conf - 0.5) * 2.0
        calib = float(self._meta.get("valid_accuracy", 0.5))
        conf = clip(conf * (0.55 + 0.9 * max(0.0, calib - 0.5) * 2) * min(1.0, edge + 0.25), 0, 1)

        if edge < 0.02:
            return self.abstain(ctx, f"model undecided (p_up={p_up:.3f})", conf)

        return AgentSignal(
            agent=self.name,
            symbol=ctx.symbol,
            direction=clip(direction),
            confidence=conf,
            rationale=f"p_up={p_up:.3f} calib_acc={calib:.3f} h={self._horizon_bars}",
            features_used=list(FEATURE_NAMES),
            meta={"p_up": p_up, "calib": calib},
        )

    # ------------------------------------------------------------------ #
    def save(self, blob: dict) -> Path:
        self.model_path = Path(self.model_path)
        self.model_path.parent.mkdir(parents=True, exist_ok=True)
        joblib.dump(blob, self.model_path)
        self._model = blob["model"]
        self._meta = blob.get("meta", {})
        return self.model_path
