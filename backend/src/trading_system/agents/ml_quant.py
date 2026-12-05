"""Production ML Quant Agent (Calibrated Histogram-GBDT) & Purged Walk-Forward Training Pipeline.

Architecture choices for tabular crypto futures features:
- Model family: Regularized Histogram Gradient Boosted Decision Trees (LightGBM-style
  `HistGradientBoostingClassifier`) — best-in-class for noisy tabular OHLCV + microstructure +
  derivatives features with sub-millisecond CPU inference and strong overfitting controls.
- Labeling: Lopez de Prado Triple-Barrier Labeling (+1 LONG, -1 SHORT, 0 NEUTRAL/timeout).
- Validation: Purged K-Fold with Embargo (eliminates temporal label-overlap leakage).
- Calibration: Out-of-fold Platt or Isotonic probability calibration so Meta-Controller
  expected-edge math uses empirical win probabilities.
- Governance: SHA-256 tamper-checked artifacts, ModelRegistry integration, Champion vs
  Challenger shadow mode, and fail-safe NEUTRAL fallback when unloaded or on error.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.metrics import brier_score_loss, log_loss

from trading_system.agents.base import BaseAgent
from trading_system.agents.registry import ModelRegistry
from trading_system.backtest.labeling import (
    ConfidenceCalibrator,
    PurgedKFold,
    triple_barrier_labels,
)
from trading_system.data.features import (
    FeatureSnapshot,
    candles_to_dataframe,
    compute_technical_frame,
)
from trading_system.domain.enums import SignalDirection
from trading_system.domain.models import AgentVote, Candle
from trading_system.logging_setup import get_logger

logger = get_logger(__name__)

# Strictly causal, scale-invariant numeric feature schema shared identically across
# training, backtesting, and live inference (zero train/serve skew).
ML_FEATURE_NAMES: tuple[str, ...] = (
    "atr_pct",
    "ema_trend_slope",
    "rsi",
    "adx",
    "bb_zscore",
    "realized_vol",
    "volume_ratio",
    "return_1",
    "return_5",
    "order_book_imbalance",
    "agg_trade_imbalance",
    "vpin",
    "spread_bps",
    "funding_rate",
    "funding_zscore",
    "oi_delta_pct",
    "long_short_ratio",
    "htf_trend_dir",
    "basis_bps",
)

# Canonical class ordering for 3-class triple-barrier target
CLASS_SHORT = -1
CLASS_NEUTRAL = 0
CLASS_LONG = 1


def feature_snapshot_to_vector(features: FeatureSnapshot) -> np.ndarray:
    """Convert a live/backtest FeatureSnapshot into the exact 1D float vector used by MLQuantAgent."""
    return np.array(
        [
            float(features.atr_pct),
            float(features.ema_trend_slope),
            float(features.rsi),
            float(features.adx),
            float(features.bb_zscore),
            float(features.realized_vol),
            float(features.volume_ratio),
            float(features.return_1),
            float(features.return_5),
            float(features.order_book_imbalance),
            float(features.agg_trade_imbalance),
            float(features.vpin),
            float(features.spread_bps),
            float(features.funding_rate),
            float(features.funding_zscore),
            float(features.oi_delta_pct),
            float(features.long_short_ratio),
            float(features.htf_trend_dir),
            float(features.basis_bps),
        ],
        dtype=np.float64,
    )


def build_training_dataframe(
    candles: list[Candle],
    *,
    htf_candles: list[Candle] | None = None,
    microstructure_overrides: pd.DataFrame | None = None,
    warmup_bars: int = 25,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Extract strictly causal technical + context features from closed candles.

    Returns (features_df[ML_FEATURE_NAMES], tech_df) aligned on index after warmup drop.
    """
    raw = candles_to_dataframe(candles)
    if len(raw) < warmup_bars + 30:
        raise ValueError(f"Need at least {warmup_bars + 30} closed candles for ML training, got {len(raw)}")

    tech = compute_technical_frame(raw)

    # Higher-timeframe trend proxy aligned strictly causally (no future lookahead)
    if htf_candles and len(htf_candles) >= 20:
        htf_raw = candles_to_dataframe(htf_candles)
        htf_tech = compute_technical_frame(htf_raw)[["close_time", "ema_trend_slope"]].rename(
            columns={"ema_trend_slope": "_htf_slope"}
        )
        merged = pd.merge_asof(
            tech[["close_time"]].sort_values("close_time"),
            htf_tech.sort_values("close_time"),
            on="close_time",
            direction="backward",
        )
        htf_slope = merged["_htf_slope"].fillna(tech["ema_trend_slope"]).to_numpy(dtype=float)
        tech["htf_trend_dir"] = np.tanh(htf_slope * 200.0)
    else:
        tech["htf_trend_dir"] = np.tanh(tech["ema_trend_slope"].to_numpy(dtype=float) * 200.0)

    # Default neutral microstructure/derivatives values when only OHLCV history is supplied
    defaults = {
        "order_book_imbalance": 0.0,
        "agg_trade_imbalance": 0.0,
        "vpin": 0.0,
        "spread_bps": 1.5,
        "funding_rate": 0.0001,
        "funding_zscore": 0.0001 / 0.0003,
        "oi_delta_pct": 0.0,
        "long_short_ratio": 1.0,
        "basis_bps": 0.0,
    }
    for col, val in defaults.items():
        if microstructure_overrides is not None and col in microstructure_overrides.columns:
            tech[col] = microstructure_overrides[col].to_numpy(dtype=float)
        else:
            tech[col] = val

    trimmed = tech.iloc[warmup_bars:].reset_index(drop=True)
    feat_df = trimmed[list(ML_FEATURE_NAMES)].replace([np.inf, -np.inf], np.nan).fillna(0.0)
    return feat_df, trimmed


@dataclass
class WalkForwardMetrics:
    samples: int
    n_splits: int
    oos_directional_accuracy: float
    oos_brier_score: float
    oos_log_loss: float
    oos_trade_count: int
    oos_expectancy_bps: float
    oos_win_rate: float
    calibration_method: str
    passed_quality_gate: bool
    gate_reason: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "samples": self.samples,
            "n_splits": self.n_splits,
            "oos_directional_accuracy": round(self.oos_directional_accuracy, 4),
            "oos_brier_score": round(self.oos_brier_score, 4),
            "oos_log_loss": round(self.oos_log_loss, 4),
            "oos_trade_count": self.oos_trade_count,
            "oos_expectancy_bps": round(self.oos_expectancy_bps, 2),
            "oos_win_rate": round(self.oos_win_rate, 4),
            "calibration_method": self.calibration_method,
            "passed_quality_gate": self.passed_quality_gate,
            "gate_reason": self.gate_reason,
        }


@dataclass
class MLModelBundle:
    """In-memory and serializable trained ML model bundle."""

    version: str
    symbol: str
    model: HistGradientBoostingClassifier
    calibrator: ConfidenceCalibrator
    feature_names: tuple[str, ...]
    classes: tuple[int, ...]
    metrics: WalkForwardMetrics
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    artifact_sha256: str = ""
    artifact_path: str | None = None
    min_prob_threshold: float = 0.55
    min_prob_margin: float = 0.08


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def save_model_bundle(bundle: MLModelBundle, directory: str | Path) -> tuple[Path, str]:
    """Persist trained model bundle with companion SHA-256 manifest."""
    out_dir = Path(directory)
    out_dir.mkdir(parents=True, exist_ok=True)
    artifact_file = out_dir / f"ml_quant_{bundle.symbol.lower()}_{bundle.version}.joblib"
    payload = {
        "version": bundle.version,
        "symbol": bundle.symbol,
        "model": bundle.model,
        "calibrator": bundle.calibrator,
        "feature_names": bundle.feature_names,
        "classes": bundle.classes,
        "metrics": bundle.metrics.to_dict(),
        "created_at": bundle.created_at,
        "min_prob_threshold": bundle.min_prob_threshold,
        "min_prob_margin": bundle.min_prob_margin,
    }
    joblib.dump(payload, artifact_file, compress=3)
    digest = _sha256_file(artifact_file)
    bundle.artifact_sha256 = digest
    bundle.artifact_path = str(artifact_file)

    manifest_file = out_dir / f"ml_quant_{bundle.symbol.lower()}_{bundle.version}.manifest.json"
    manifest_file.write_text(
        json.dumps(
            {
                "version": bundle.version,
                "symbol": bundle.symbol,
                "artifact_file": artifact_file.name,
                "sha256": digest,
                "feature_names": list(bundle.feature_names),
                "metrics": bundle.metrics.to_dict(),
                "created_at": bundle.created_at,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    return artifact_file, digest


def load_model_bundle(artifact_path: str | Path, *, expected_sha256: str | None = None) -> MLModelBundle:
    """Load model bundle and verify SHA-256 integrity before deserialization."""
    path = Path(artifact_path)
    if not path.exists():
        raise FileNotFoundError(f"Model artifact not found: {path}")
    actual_sha = _sha256_file(path)
    if expected_sha256 and actual_sha != expected_sha256:
        raise ValueError(f"Model artifact SHA-256 mismatch! expected={expected_sha256[:12]} actual={actual_sha[:12]}")

    payload = joblib.load(path)
    if tuple(payload["feature_names"]) != ML_FEATURE_NAMES:
        raise ValueError("Model artifact feature schema does not match current ML_FEATURE_NAMES")

    m = payload["metrics"]
    metrics = WalkForwardMetrics(
        samples=int(m["samples"]),
        n_splits=int(m["n_splits"]),
        oos_directional_accuracy=float(m["oos_directional_accuracy"]),
        oos_brier_score=float(m["oos_brier_score"]),
        oos_log_loss=float(m["oos_log_loss"]),
        oos_trade_count=int(m["oos_trade_count"]),
        oos_expectancy_bps=float(m["oos_expectancy_bps"]),
        oos_win_rate=float(m["oos_win_rate"]),
        calibration_method=str(m["calibration_method"]),
        passed_quality_gate=bool(m["passed_quality_gate"]),
        gate_reason=str(m["gate_reason"]),
    )
    return MLModelBundle(
        version=str(payload["version"]),
        symbol=str(payload["symbol"]),
        model=payload["model"],
        calibrator=payload["calibrator"],
        feature_names=tuple(payload["feature_names"]),
        classes=tuple(int(c) for c in payload["classes"]),
        metrics=metrics,
        created_at=str(payload["created_at"]),
        artifact_sha256=actual_sha,
        artifact_path=str(path),
        min_prob_threshold=float(payload.get("min_prob_threshold", 0.55)),
        min_prob_margin=float(payload.get("min_prob_margin", 0.08)),
    )


class MLTrainingPipeline:
    """Purged Walk-Forward training pipeline for Histogram-GBDT + Probability Calibration."""

    def __init__(
        self,
        *,
        n_splits: int = 5,
        embargo_pct: float = 0.02,
        pt_mult: float = 2.0,
        sl_mult: float = 1.5,
        max_holding_bars: int = 12,
        calibration_method: str = "platt",
        min_oos_accuracy: float = 0.50,
        min_oos_trades: int = 10,
        random_state: int = 42,
    ) -> None:
        self.n_splits = n_splits
        self.embargo_pct = embargo_pct
        self.pt_mult = pt_mult
        self.sl_mult = sl_mult
        self.max_holding_bars = max_holding_bars
        self.calibration_method = calibration_method
        self.min_oos_accuracy = min_oos_accuracy
        self.min_oos_trades = min_oos_trades
        self.random_state = random_state

    def _make_estimator(self) -> HistGradientBoostingClassifier:
        return HistGradientBoostingClassifier(
            loss="log_loss",
            learning_rate=0.05,
            max_iter=150,
            max_depth=4,
            min_samples_leaf=20,
            l2_regularization=1.0,
            early_stopping=False,
            random_state=self.random_state,
        )

    def train_from_candles(
        self,
        *,
        symbol: str,
        candles: list[Candle],
        version: str,
        htf_candles: list[Candle] | None = None,
        microstructure_overrides: pd.DataFrame | None = None,
        artifact_dir: str | Path | None = None,
        registry: ModelRegistry | None = None,
        promote_if_passed: bool = False,
        min_prob_threshold: float = 0.52,
    ) -> MLModelBundle:
        """Train and evaluate a calibrated HistGBDT model with zero-leakage Purged K-Fold."""
        feat_df, tech_df = build_training_dataframe(
            candles,
            htf_candles=htf_candles,
            microstructure_overrides=microstructure_overrides,
        )
        tb = triple_barrier_labels(
            tech_df["close"],
            tech_df["atr"],
            pt_mult=self.pt_mult,
            sl_mult=self.sl_mult,
            max_holding_bars=self.max_holding_bars,
        )

        # Exclude tail bars whose vertical barrier extends past the dataset
        valid_len = len(feat_df) - self.max_holding_bars
        if valid_len < 40:
            raise ValueError(f"Insufficient labeled samples ({valid_len}) after triple-barrier horizon")

        X = feat_df.iloc[:valid_len].to_numpy(dtype=np.float64)
        y = tb.labels.iloc[:valid_len].to_numpy(dtype=int)
        t1 = np.minimum(tb.t1_indices.iloc[:valid_len].to_numpy(dtype=int), valid_len - 1)
        rets = tb.returns.iloc[:valid_len].to_numpy(dtype=float)

        unique_classes = np.unique(y)
        if len(unique_classes) < 2:
            raise ValueError(f"Triple-barrier labels contain fewer than 2 classes: {unique_classes.tolist()}")

        pkf = PurgedKFold(n_splits=self.n_splits, embargo_pct=self.embargo_pct)

        oof_raw_conf: list[float] = []
        oof_correct: list[int] = []
        oof_trade_rets_bps: list[float] = []
        oof_brier_probs: list[float] = []
        oof_brier_targets: list[int] = []
        fold_log_losses: list[float] = []

        for train_idx, test_idx in pkf.split(len(X), t1):
            if len(train_idx) < 20 or len(test_idx) == 0:
                continue
            y_train = y[train_idx]
            if len(np.unique(y_train)) < 2:
                continue

            clf = self._make_estimator()
            clf.fit(X[train_idx], y_train)
            proba = clf.predict_proba(X[test_idx])
            cls_list = list(clf.classes_)

            # Fold log-loss (safely aligned on fold classes)
            y_test = y[test_idx]
            valid_mask = np.isin(y_test, cls_list)
            if np.any(valid_mask):
                fold_log_losses.append(float(log_loss(y_test[valid_mask], proba[valid_mask], labels=cls_list)))

            for row_i, global_idx in enumerate(test_idx):
                p_row = proba[row_i]
                best_pos = int(np.argmax(p_row))
                pred_cls = int(cls_list[best_pos])
                best_prob = float(p_row[best_pos])
                true_cls = int(y[global_idx])

                if pred_cls != CLASS_NEUTRAL and best_prob >= min_prob_threshold:
                    is_win = 1 if pred_cls == true_cls else 0
                    oof_raw_conf.append(best_prob)
                    oof_correct.append(is_win)
                    oof_brier_probs.append(best_prob)
                    oof_brier_targets.append(is_win)
                    # Directional realized return in bps (minus conservative 10 bps round-trip cost)
                    signed_ret_bps = (rets[global_idx] * (1.0 if pred_cls == CLASS_LONG else -1.0)) * 10_000.0 - 10.0
                    oof_trade_rets_bps.append(float(signed_ret_bps))

        # Fit out-of-fold probability calibrator
        calibrator = ConfidenceCalibrator(method=self.calibration_method)
        if len(oof_raw_conf) >= 10 and len(set(oof_correct)) >= 2:
            calibrator.fit(np.array(oof_raw_conf), np.array(oof_correct))

        trade_count = len(oof_correct)
        win_rate = float(np.mean(oof_correct)) if trade_count > 0 else 0.0
        expectancy_bps = float(np.mean(oof_trade_rets_bps)) if trade_count > 0 else 0.0
        brier = float(brier_score_loss(oof_brier_targets, oof_brier_probs)) if trade_count > 0 else 0.25
        mean_ll = float(np.mean(fold_log_losses)) if fold_log_losses else 1.1

        passed = trade_count >= self.min_oos_trades and win_rate >= self.min_oos_accuracy and expectancy_bps > 0.0
        if passed:
            gate_reason = f"PASSED OOS gate (trades={trade_count}, win_rate={win_rate:.1%}, exp={expectancy_bps:.1f}bps)"
        else:
            gate_reason = (
                f"FAILED OOS gate (trades={trade_count} [min {self.min_oos_trades}], "
                f"win_rate={win_rate:.1%} [min {self.min_oos_accuracy:.0%}], exp={expectancy_bps:.1f}bps)"
            )

        metrics = WalkForwardMetrics(
            samples=int(len(X)),
            n_splits=self.n_splits,
            oos_directional_accuracy=win_rate,
            oos_brier_score=brier,
            oos_log_loss=mean_ll,
            oos_trade_count=trade_count,
            oos_expectancy_bps=expectancy_bps,
            oos_win_rate=win_rate,
            calibration_method=self.calibration_method,
            passed_quality_gate=passed,
            gate_reason=gate_reason,
        )

        # Fit final production estimator on full labeled history
        final_model = self._make_estimator()
        final_model.fit(X, y)

        bundle = MLModelBundle(
            version=version,
            symbol=symbol.upper(),
            model=final_model,
            calibrator=calibrator,
            feature_names=ML_FEATURE_NAMES,
            classes=tuple(int(c) for c in final_model.classes_),
            metrics=metrics,
            min_prob_threshold=min_prob_threshold,
        )

        if artifact_dir is not None:
            save_model_bundle(bundle, artifact_dir)
        else:
            # Deterministic in-memory fingerprint if not saved to disk
            fp = hashlib.sha256(
                f"{bundle.symbol}:{bundle.version}:{bundle.created_at}:{metrics.oos_log_loss:.6f}".encode()
            ).hexdigest()
            bundle.artifact_sha256 = fp

        if registry is not None:
            should_promote = bool(promote_if_passed and passed)
            registry.register(
                agent_name="ml_quant",
                version=version,
                artifact_sha256=bundle.artifact_sha256,
                metrics={
                    "oos_win_rate": round(metrics.oos_win_rate, 4),
                    "oos_brier_score": round(metrics.oos_brier_score, 4),
                    "oos_expectancy_bps": round(metrics.oos_expectancy_bps, 2),
                    "oos_trade_count": float(metrics.oos_trade_count),
                },
                promote_champion=should_promote,
                set_challenger=not should_promote,
            )

        logger.info(
            "ml_model_trained",
            symbol=bundle.symbol,
            version=version,
            passed_gate=passed,
            oos_win_rate=round(win_rate, 4),
            oos_expectancy_bps=round(expectancy_bps, 2),
            sha256=bundle.artifact_sha256[:12],
        )
        return bundle


class MLQuantAgent(BaseAgent):
    """Calibrated Histogram-GBDT AI Agent with Champion/Challenger shadow mode and fail-safe abstain."""

    name = "ml_quant"

    def __init__(
        self,
        *,
        champion: MLModelBundle | None = None,
        challenger: MLModelBundle | None = None,
        registry: ModelRegistry | None = None,
    ) -> None:
        super().__init__(calibrator=champion.calibrator if champion else ConfidenceCalibrator())
        self._champion: MLModelBundle | None = champion
        self._challenger: MLModelBundle | None = challenger
        self._registry = registry
        self._bundles_by_version: dict[str, MLModelBundle] = {}
        if champion is not None:
            self._bundles_by_version[champion.version] = champion
        if challenger is not None:
            self._bundles_by_version[challenger.version] = challenger

    @property
    def champion(self) -> MLModelBundle | None:
        return self._champion

    @property
    def challenger(self) -> MLModelBundle | None:
        return self._challenger

    def attach_registry(self, registry: ModelRegistry) -> None:
        self._registry = registry

    def register_bundle(self, bundle: MLModelBundle, *, as_champion: bool = False, as_challenger: bool = False) -> None:
        self._bundles_by_version[bundle.version] = bundle
        if as_champion:
            self.load_champion(bundle)
        elif as_challenger:
            self.load_challenger(bundle)

    def load_champion(self, bundle: MLModelBundle) -> None:
        self._champion = bundle
        self._bundles_by_version[bundle.version] = bundle
        self.calibrator = bundle.calibrator

    def load_challenger(self, bundle: MLModelBundle | None) -> None:
        self._challenger = bundle
        if bundle is not None:
            self._bundles_by_version[bundle.version] = bundle

    def get_bundle(self, version: str) -> MLModelBundle | None:
        return self._bundles_by_version.get(version)

    @staticmethod
    def _predict_bundle(bundle: MLModelBundle, x_2d: np.ndarray) -> tuple[SignalDirection, float, dict[str, float]]:
        proba = bundle.model.predict_proba(x_2d)[0]
        class_probs: dict[int, float] = {int(c): float(p) for c, p in zip(bundle.classes, proba)}
        p_long = class_probs.get(CLASS_LONG, 0.0)
        p_short = class_probs.get(CLASS_SHORT, 0.0)
        p_neutral = class_probs.get(CLASS_NEUTRAL, 0.0)

        sorted_probs = sorted(proba, reverse=True)
        margin = float(sorted_probs[0] - sorted_probs[1]) if len(sorted_probs) > 1 else float(sorted_probs[0])

        meta = {
            "p_long": round(p_long, 4),
            "p_short": round(p_short, 4),
            "p_neutral": round(p_neutral, 4),
            "margin": round(margin, 4),
        }

        if p_long >= bundle.min_prob_threshold and p_long > p_short and margin >= bundle.min_prob_margin:
            return SignalDirection.LONG, p_long, meta
        if p_short >= bundle.min_prob_threshold and p_short > p_long and margin >= bundle.min_prob_margin:
            return SignalDirection.SHORT, p_short, meta
        return SignalDirection.NEUTRAL, max(p_long, p_short, p_neutral), meta

    def _evaluate(self, features: FeatureSnapshot) -> AgentVote:
        if self._champion is None:
            return AgentVote(
                agent_name=self.name,
                direction=SignalDirection.NEUTRAL,
                confidence=0.0,
                calibrated_confidence=0.0,
                reason="No ML champion model loaded -> abstain",
                metadata={"model_loaded": False},
            )

        x_2d = feature_snapshot_to_vector(features).reshape(1, -1)
        direction, raw_prob, prob_meta = self._predict_bundle(self._champion, x_2d)

        # Shadow Challenger evaluation (never influences live vote)
        challenger_dir_str: str | None = None
        if self._challenger is not None:
            try:
                c_dir, _, _ = self._predict_bundle(self._challenger, x_2d)
                challenger_dir_str = c_dir.value
                if self._registry is not None:
                    self._registry.record_shadow_comparison(
                        symbol=features.symbol,
                        champion_dir=direction.value,
                        challenger_dir=challenger_dir_str,
                    )
            except Exception as exc:
                logger.warning("challenger_shadow_eval_failed", error=str(exc))

        reason = (
            f"HistGBDT {self._champion.version}: "
            f"P(L)={prob_meta['p_long']:.2f}, P(S)={prob_meta['p_short']:.2f}, P(N)={prob_meta['p_neutral']:.2f}"
        )
        return AgentVote(
            agent_name=self.name,
            direction=direction,
            confidence=round(raw_prob, 4),
            calibrated_confidence=round(raw_prob, 4),
            reason=reason,
            metadata={
                "model_loaded": True,
                "version": self._champion.version,
                "challenger_dir": challenger_dir_str,
                **prob_meta,
            },
        )
