"""Phase 5 tests: FastAPI auth/JWT refresh rotation, TOTP 2FA, AES-256-GCM encryption, audit chain, approvals, WebSocket, emergency."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import httpx
import pyotp
import pytest
from fastapi.testclient import TestClient

from trading_system.api.main import create_app
from trading_system.config import Settings
from trading_system.domain.enums import Regime, SignalDirection
from trading_system.domain.models import TradeSignal
from trading_system.security.auth import generate_totp_secret, hash_password
from trading_system.security.crypto import SecretBox, generate_master_key, redact_secret


def _make_test_app(tmp_path: Path):
    totp_secret = generate_totp_secret()
    settings = Settings(
        admin_username="operator",
        admin_password_hash=hash_password("UltraSafePass!2026"),
        admin_totp_secret=totp_secret,
        jwt_secret_key="test-secret-key-at-least-32-chars-long-2026!",
        master_encryption_key=generate_master_key(),
        apk_storage_dir=str(tmp_path / "apks"),
        apk_signing_cert_sha256="abcdef1234567890",
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'phase5.db'}",
        require_https=False,
    )
    app = create_app(settings=settings)
    return app, totp_secret


def _login(client: TestClient, totp_secret: str) -> dict[str, str]:
    code = pyotp.TOTP(totp_secret).now()
    r = client.post(
        "/api/v1/auth/login",
        json={"username": "operator", "password": "UltraSafePass!2026", "totp_code": code},
    )
    assert r.status_code == 200
    return r.json()


def test_aes256_gcm_encryption_and_secret_redaction() -> None:
    key = generate_master_key()
    box = SecretBox(key)
    raw = "BN_TEST_API_KEY_998877665544332211"
    ct = box.encrypt(raw)
    assert ct != raw
    assert box.decrypt(ct) == raw
    redacted = redact_secret(raw)
    assert redacted == "BN_TES...2211"
    assert "99887766" not in redacted


def test_auth_login_refresh_rotation_and_replay_revocation(tmp_path: Path) -> None:
    app, totp_secret = _make_test_app(tmp_path)
    with TestClient(app) as client:
        # Wrong TOTP rejected
        r_bad = client.post(
            "/api/v1/auth/login",
            json={"username": "operator", "password": "UltraSafePass!2026", "totp_code": "000000"},
        )
        assert r_bad.status_code == 401

        tokens1 = _login(client, totp_secret)
        # Rotate refresh token once -> succeeds
        r_rot = client.post("/api/v1/auth/refresh", json={"refresh_token": tokens1["refresh_token"]})
        assert r_rot.status_code == 200
        tokens2 = r_rot.json()

        # Replaying already-used refresh token -> 401 AND revokes family!
        r_replay = client.post("/api/v1/auth/refresh", json={"refresh_token": tokens1["refresh_token"]})
        assert r_replay.status_code == 401
        r_revoked = client.post("/api/v1/auth/refresh", json={"refresh_token": tokens2["refresh_token"]})
        assert r_revoked.status_code == 401


def test_approval_flow_config_audit_chain_emergency_and_apk_manifest(tmp_path: Path) -> None:
    app, totp_secret = _make_test_app(tmp_path)
    # Create dummy APK file to verify manifest & SHA-256
    apk_dir = tmp_path / "apks"
    apk_dir.mkdir(parents=True, exist_ok=True)
    (apk_dir / "aitrader-1.2.0.apk").write_bytes(b"FAKE_SIGNED_APK_BYTES_FOR_TEST")

    with TestClient(app) as client:
        tokens = _login(client, totp_secret)
        headers = {"Authorization": f"Bearer {tokens['access_token']}"}
        totp = pyotp.TOTP(totp_secret).now()

        # 1. Dashboard defaults: PAPER + MANUAL_APPROVAL + conservative 100 USDT capital
        dash = client.get("/api/v1/dashboard", headers=headers).json()
        assert dash["account"]["mode"] == "PAPER"
        assert dash["account"]["execution_mode"] == "MANUAL_APPROVAL"
        assert dash["config"]["intended_capital_usdt"] == 100.0

        # 2. Enqueue a pending manual approval and approve it via API
        sig = TradeSignal(
            signal_id="api_sig_1",
            symbol="ETHUSDT",
            direction=SignalDirection.LONG,
            entry_price=3000.0,
            stop_loss=2940.0,
            take_profit=3150.0,
            atr=30.0,
            confidence=0.82,
            expected_edge_bps=45.0,
            estimated_cost_bps=11.0,
            regime=Regime.TRENDING,
        )
        pending = app.state.ctx.engine.approval_queue.enqueue(
            signal=sig, proposed_qty=Decimal("0.083"), risk_usdt=5.0, notional_usdt=249.0, leverage=3
        )
        r_apr = client.post(f"/api/v1/approvals/{pending.approval_id}/approve", headers=headers)
        assert r_apr.status_code == 200
        assert r_apr.json()["status"] == "EXECUTED"

        # 3. LIVE mode blocked until Go-Live Gate unlocks
        r_live = client.post(
            "/api/v1/mode",
            headers=headers,
            json={"trading_mode": "LIVE", "totp_code": totp},
        )
        assert r_live.status_code == 403

        # 4. Key rotation requires 2FA and redacts stored key
        r_key = client.post(
            "/api/v1/keys/rotate",
            headers=headers,
            json={
                "role": "testnet",
                "api_key": "TESTNET_KEY_1234567890ABCD",
                "api_secret": "TESTNET_SEC_1234567890ABCD",
                "totp_code": totp,
            },
        )
        assert r_key.status_code == 200
        assert r_key.json()["api_key_redacted"] == "TESTNE...ABCD"

        # 5. Config update + rollback with 2FA
        r_cfg = client.post(
            "/api/v1/config",
            headers=headers,
            json={"updates": {"leverage_cap": 2}, "reason": "Lower leverage", "totp_code": totp},
        )
        assert r_cfg.status_code == 200
        assert r_cfg.json()["config"]["leverage_cap"] == 2

        r_rb = client.post(
            "/api/v1/config/rollback",
            headers=headers,
            json={"target_version": 1, "reason": "Restore", "totp_code": totp},
        )
        assert r_rb.status_code == 200
        assert r_rb.json()["config"]["leverage_cap"] == 3

        # 6. Emergency kill switch + rearm with 2FA
        r_ks = client.post(
            "/api/v1/emergency/kill-switch",
            headers=headers,
            json={"reason": "Drill", "totp_code": totp},
        )
        assert r_ks.status_code == 200
        assert r_ks.json()["active"] is True

        r_rearm = client.post(
            "/api/v1/emergency/rearm",
            headers=headers,
            json={"reason": "Drill done", "totp_code": totp},
        )
        assert r_rearm.status_code == 200
        assert r_rearm.json()["active"] is False

        # 7. Audit hash chain integrity verified
        logs = client.get("/api/v1/logs", headers=headers).json()
        assert logs["audit_chain_valid"] is True
        assert len(logs["audit_entries"]) >= 5

        # 8. APK latest manifest returns SHA-256 + signing cert fingerprint
        manifest = client.get("/api/v1/apk/latest", headers=headers).json()
        assert manifest["available"] is True
        assert manifest["version"] == "1.2.0"
        assert len(manifest["sha256"]) == 64

        # 9. WebSocket snapshot + resync works with JWT
        with client.websocket_connect(f"/ws/stream?token={tokens['access_token']}") as ws:
            snap = ws.receive_json()
            assert snap["type"] == "snapshot"
            assert snap["data"]["account"]["mode"] == "PAPER"
            ws.send_json({"type": "resync"})
            resync = ws.receive_json()
            assert resync["type"] == "snapshot"

        # 10. Backtest runner endpoint + Weekly report + Metrics endpoint
        bt = client.post("/api/v1/backtest/run", headers=headers, json={"symbol": "ETHUSDT", "bars": 80, "initial_equity": 10000})
        assert bt.status_code == 200
        assert bt.json()["symbol"] == "ETHUSDT"

        wr = client.get("/api/v1/reports/weekly", headers=headers)
        assert wr.status_code == 200
        assert wr.json()["auto_applied"] is False

        met = client.get("/metrics")
        assert met.status_code == 200
        assert "trader_equity_usdt" in met.text


@pytest.mark.asyncio
async def test_async_sqlalchemy_schema_init(tmp_path: Path) -> None:
    from trading_system.db.session import create_engine_and_session, init_db

    db_url = f"sqlite+aiosqlite:///{tmp_path / 'schema_test.db'}"
    engine, session_factory = create_engine_and_session(db_url)
    await init_db(engine)
    async with session_factory() as session:
        assert session is not None
    await engine.dispose()
