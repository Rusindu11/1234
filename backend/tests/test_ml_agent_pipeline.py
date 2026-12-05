"""Tests for Calibrated Histogram-GBDT ML Quant Agent, Purged Walk-Forward Pipeline, SHA-256 Artifacts, and API Governance."""

from __future__ import annotations

import math
import time
from pathlib import Path

import numpy as np
import pyotp
import pytest
from fastapi.testclient import TestClient

from trading_system.agents.meta_controller import MetaController
from trading_system.agents.ml_quant import (
    ML_FEATURE_NAMES,
    MLQuantAgent,
    MLTrainingPipeline,
    build_training_dataframe,
    feature_snapshot_to_vector,
    load_model_bundle,
    save_model_bundle,
)
from trading_system.agents.registry import ModelRegistry
from trading_system.api.main import create_app
from trading_system.api.state import AppState
from trading_system.config import RiskAndTradingConfig, Settings
from trading_system.data.features import build_feature_snapshot
from trading_system.domain.enums import SignalDirection
from trading_system.domain.models import Candle


def _make_regime_candles(n: int = 320, symbol: str = "ETHUSDT") -> list[Candle]:
    """Generate deterministic multi-regime candles with clear alternating trends for ML training tests."""
    candles: list[Candle] = []
    px = 3000.0
    base_ts = 1_700_000_000_000
    for i in range(n):
        # Clear persistent trend phases with smooth oscillation so triple-barrier has +1, -1, and 0 labels
        cycle = (i // 32) % 3
        if cycle == 0:
            drift = 0.0045 + 0.0015 * math.sin(i / 4.0)
        elif cycle == 1:
            drift = -0.0045 + 0.0015 * math.sin(i / 4.0)
        else:
            drift = 0.0005 * math.sin(i / 2.5)
        open_px = px
        close_px = max(50.0, px * (1.0 + drift))
        high_px = max(open_px, close_px) * 1.003
        low_px = min(open_px, close_px) * 0.997
        candles.append(
            Candle(
                symbol=symbol,
                interval="5m",
                open_time=base_ts + i * 300_000,
                close_time=base_ts + (i + 1) * 300_000,
                open=round(open_px, 4),
                high=round(high_px, 4),
                low=round(low_px, 4),
                close=round(close_px, 4),
                volume=round(1500.0 + abs(drift) * 200_000.0, 2),
                is_closed=True,
            )
        )
        px = close_px
    return candles


def test_feature_schema_parity_between_training_and_live() -> None:
    candles = _make_regime_candles(120, symbol="BTCUSDT")
    feat_df, _ = build_training_dataframe(candles)
    assert tuple(feat_df.columns) == ML_FEATURE_NAMES

    live_snap = build_feature_snapshot(symbol="BTCUSDT", ltf_candles=candles)
    live_vec = feature_snapshot_to_vector(live_snap)
    train_last_vec = feat_df.iloc[-1].to_numpy(dtype=np.float64)

    assert live_vec.shape == (len(ML_FEATURE_NAMES),)
    assert np.allclose(live_vec, train_last_vec, rtol=1e-6, atol=1e-8)


def test_ml_training_pipeline_purged_kfold_and_artifact_integrity(tmp_path: Path) -> None:
    candles = _make_regime_candles(320, symbol="ETHUSDT")
    registry = ModelRegistry()
    pipeline = MLTrainingPipeline(n_splits=5, calibration_method="platt", random_state=42)

    bundle = pipeline.train_from_candles(
        symbol="ETHUSDT",
        candles=candles,
        version="v1.0.0",
        artifact_dir=tmp_path,
        registry=registry,
        promote_if_passed=True,
    )

    assert bundle.metrics.samples > 200
    assert bundle.metrics.n_splits == 5
    assert 0.0 <= bundle.metrics.oos_brier_score <= 1.0
    assert bundle.artifact_sha256 and len(bundle.artifact_sha256) == 64
    assert bundle.artifact_path is not None

    # Verified reload matches exact SHA-256
    loaded = load_model_bundle(bundle.artifact_path, expected_sha256=bundle.artifact_sha256)
    assert loaded.version == "v1.0.0"
    assert loaded.artifact_sha256 == bundle.artifact_sha256

    # Tampered artifact must be rejected by SHA-256 check
    artifact_file = Path(bundle.artifact_path)
    artifact_file.write_bytes(artifact_file.read_bytes() + b"CORRUPTED")
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        load_model_bundle(artifact_file, expected_sha256=bundle.artifact_sha256)


def test_ml_agent_unloaded_failsafe_and_champion_challenger_shadow() -> None:
    candles = _make_regime_candles(300, symbol="ETHUSDT")
    snap = build_feature_snapshot(symbol="ETHUSDT", ltf_candles=candles)
    registry = ModelRegistry()

    # Unloaded agent must abstain cleanly (NEUTRAL, not failed)
    agent = MLQuantAgent(registry=registry)
    empty_vote = agent.vote(snap)
    assert empty_vote.direction == SignalDirection.NEUTRAL
    assert empty_vote.failed is False
    assert empty_vote.metadata["model_loaded"] is False

    # Train Champion & Challenger models
    pipe1 = MLTrainingPipeline(n_splits=4, calibration_method="platt", random_state=42)
    champ = pipe1.train_from_candles(symbol="ETHUSDT", candles=candles, version="v1", registry=registry)
    pipe2 = MLTrainingPipeline(n_splits=4, calibration_method="isotonic", random_state=99)
    chall = pipe2.train_from_candles(symbol="ETHUSDT", candles=candles, version="v2", registry=registry)

    agent.load_champion(champ)
    agent.load_challenger(chall)

    vote = agent.vote(snap)
    assert vote.failed is False
    assert vote.metadata["model_loaded"] is True
    assert vote.metadata["version"] == "v1"
    assert vote.metadata["challenger_dir"] in ("LONG", "SHORT", "NEUTRAL")
    assert registry.shadow_summary()["samples"] == 1

    # NaN input triggers BaseAgent fail-safe NEUTRAL
    bad_snap = build_feature_snapshot(symbol="ETHUSDT", ltf_candles=candles)
    bad_snap.rsi = float("nan")
    bad_vote = agent.vote(bad_snap)
    assert bad_vote.direction == SignalDirection.NEUTRAL
    assert bad_vote.failed is True

    # Inference speed check (must stay fast on CPU)
    t0 = time.perf_counter()
    for _ in range(50):
        agent.vote(snap)
    avg_ms = ((time.perf_counter() - t0) / 50.0) * 1000.0
    assert avg_ms < 25.0


def test_meta_controller_includes_ml_agent_and_circuit_breaker() -> None:
    candles = _make_regime_candles(260, symbol="ETHUSDT")
    snap = build_feature_snapshot(symbol="ETHUSDT", ltf_candles=candles)
    mc = MetaController()
    cfg = RiskAndTradingConfig()

    assert "ml_quant" in mc.health
    decision = mc.evaluate(snap, cfg)
    agent_names = {v.agent_name for v in decision.votes}
    assert "ml_quant" in agent_names

    # Deteriorating ML agent trips per-agent circuit breaker cleanly
    for _ in range(8):
        mc.record_agent_outcome("ml_quant", -15.0)
    assert mc.health["ml_quant"].suspended_by_breaker is True
    assert mc.health["ml_quant"].effective_weight == 0.0


def test_ml_governance_api_train_promote_rollback_and_golive_invalidation() -> None:
    settings = Settings(require_https=False)
    app = create_app(settings=settings)
    state: AppState = app.state.ctx
    client = TestClient(app)

    # Authenticate
    totp = pyotp.TOTP(state.admin_totp_secret).now()
    login = client.post(
        "/api/v1/auth/login",
        json={"username": state.admin_username, "password": "ChangeMeStrongPass!2026", "totp_code": totp},
    )
    assert login.status_code == 200
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

    # Initial status: no model loaded
    st0 = client.get("/api/v1/ml/status", headers=headers)
    assert st0.status_code == 200
    assert st0.json()["champion"] is None
    assert st0.json()["challenger"] is None

    # Train v1.0.0 in PAPER mode using synthetic candles -> registered as CHALLENGER by default
    tr1 = client.post(
        "/api/v1/ml/train",
        headers=headers,
        json={"symbol": "ETHUSDT", "version": "v1.0.0", "use_paper_synthetic_if_empty": True},
    )
    assert tr1.status_code == 200
    assert tr1.json()["role"] == "CHALLENGER"
    assert len(tr1.json()["sha256"]) == 64

    # Promote v1.0.0 to CHAMPION with 2FA -> invalidates Go-Live Gate
    totp2 = pyotp.TOTP(state.admin_totp_secret).now()
    pr1 = client.post("/api/v1/ml/promote", headers=headers, json={"version": "v1.0.0", "totp_code": totp2})
    assert pr1.status_code == 200
    assert pr1.json()["role"] == "CHAMPION"
    assert state.engine.model_registry.model_changed_since_gate is True

    # Train v1.1.0, promote, then rollback to v1.0.0
    tr2 = client.post(
        "/api/v1/ml/train",
        headers=headers,
        json={"symbol": "ETHUSDT", "version": "v1.1.0", "use_paper_synthetic_if_empty": True},
    )
    assert tr2.status_code == 200

    totp3 = pyotp.TOTP(state.admin_totp_secret).now()
    rb = client.post("/api/v1/ml/rollback", headers=headers, json={"version": "v1.0.0", "totp_code": totp3})
    assert rb.status_code == 200
    assert rb.json()["model_id"] == "ml_quant:v1.0.0"

    st1 = client.get("/api/v1/ml/status", headers=headers)
    assert st1.status_code == 200
    assert st1.json()["champion"]["version"] == "v1.0.0"
