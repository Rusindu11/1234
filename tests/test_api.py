"""API surface: auth flow, 2FA, control endpoints, state, backtest."""

from __future__ import annotations

import base64
import os

import pytest
from fastapi.testclient import TestClient

from futures_ai.api import app as app_module
from futures_ai.api.app import app
from futures_ai.api.auth import hash_password, totp_now
from futures_ai.config import Settings, override_settings


@pytest.fixture(scope="module")
def secret() -> str:
    return base64.b32encode(b"0123456789abcdefghij").decode().rstrip("=")


@pytest.fixture
def client(tmp_path, secret):
    s = Settings(
        mode="paper",
        api_username="operator",
        api_password_hash=hash_password("correct horse"),
        totp_secret=secret,
        jwt_secret="test-secret",
        require_2fa=True,
        symbols=("BTCUSDT",),
    )
    override_settings(s)
    with TestClient(app) as c:
        yield c


def login(client, secret) -> str:
    r = client.post("/api/auth/login", json={"username": "operator", "password": "correct horse"})
    assert r.status_code == 200, r.text
    chal = r.json()["challenge_token"]
    r = client.post("/api/auth/verify", json={"challenge_token": chal, "code": totp_now(secret)})
    assert r.status_code == 200, r.text
    return r.json()["access_token"]


def test_console_served(client):
    r = client.get("/")
    assert r.status_code == 200
    assert "Futures AI Desk" in r.text
    assert client.get("/static/app.js").status_code == 200
    assert client.get("/static/i18n.js").status_code == 200


def test_login_requires_2fa(client, secret):
    r = client.post("/api/auth/login", json={"username": "operator", "password": "correct horse"})
    assert r.json()["step"] == "2fa"
    assert "access_token" not in r.json()


def test_login_rejects_bad_password(client):
    r = client.post("/api/auth/login", json={"username": "operator", "password": "wrong"})
    assert r.status_code == 401


def test_verify_rejects_bad_code(client, secret):
    chal = client.post("/api/auth/login", json={"username": "operator", "password": "correct horse"}).json()["challenge_token"]
    r = client.post("/api/auth/verify", json={"challenge_token": chal, "code": "000000"})
    assert r.status_code == 401


def test_state_is_public_but_control_requires_token(client):
    assert client.get("/api/state").status_code == 200
    assert client.post("/api/control/disarm").status_code == 401


def test_protected_endpoint_with_token(client, secret):
    token = login(client, secret)
    r = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200 and r.json()["username"] == "operator"


def test_challenge_token_cannot_access_control(client):
    chal = client.post("/api/auth/login", json={"username": "operator", "password": "correct horse"}).json()["challenge_token"]
    r = client.post("/api/control/disarm", headers={"Authorization": f"Bearer {chal}"})
    assert r.status_code == 403


def test_state_payload_shape(client):
    s = client.get("/api/state").json()
    for key in ("mode", "armed", "prices", "positions", "risk", "decisions", "feed", "desk"):
        assert key in s
    assert s["mode"] == "paper"
    assert s["armed"] is False
    assert s["risk"]["limits"]["max_leverage"] == 3.0


def test_desk_endpoint_lists_seven_agents(client):
    d = client.get("/api/desk").json()
    assert len(d["agents"]) == 7
    assert "anomaly_detector" in d["agents"]


def test_market_endpoint_returns_candles(client):
    m = client.get("/api/market/BTCUSDT?limit=50").json()
    assert m["symbol"] == "BTCUSDT"
    assert len(m["candles"]) > 0
    assert set(m["candles"][0]) == {"t", "o", "h", "l", "c", "v"}


def test_audit_endpoint_verifies_chain(client):
    a = client.get("/api/audit?limit=20").json()
    assert a["chain"]["ok"] is True
    assert a["chain"]["count"] > 0


def test_gate_endpoint_blocks_live_readiness(client):
    g = client.get("/api/gate").json()
    assert g["passed"] is False
    assert len(g["checks"]) == 16


def test_kill_requires_confirmation_word(client, secret):
    token = login(client, secret)
    h = {"Authorization": f"Bearer {token}"}
    r = client.post("/api/control/kill", json={"reason": "x", "confirm": "nope", "code": totp_now(secret)}, headers=h)
    assert r.status_code == 400


def test_kill_requires_2fa_code(client, secret):
    token = login(client, secret)
    h = {"Authorization": f"Bearer {token}"}
    r = client.post("/api/control/kill", json={"reason": "x", "confirm": "KILL", "code": "000000"}, headers=h)
    assert r.status_code == 401


def test_kill_works_with_confirmation_and_code(client, secret):
    token = login(client, secret)
    h = {"Authorization": f"Bearer {token}"}
    r = client.post("/api/control/kill", json={"reason": "drill", "confirm": "KILL", "code": totp_now(secret)}, headers=h)
    assert r.status_code == 200 and r.json()["killed"] is True
    # reset for later tests
    client.post("/api/control/reset-kill", json={"confirm": "RESET", "code": totp_now(secret)}, headers=h)
    assert client.get("/api/state").json()["risk"]["killed"] is False


def test_flatten_requires_word(client, secret):
    token = login(client, secret)
    h = {"Authorization": f"Bearer {token}"}
    r = client.post("/api/control/flatten", json={"confirm": "x", "code": totp_now(secret)}, headers=h)
    assert r.status_code == 400


def test_arm_blocked_by_gate(client, secret):
    token = login(client, secret)
    r = client.post("/api/control/arm", json={}, headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200
    body = r.json()
    assert body["armed"] is False
    assert body["reason"] == "go-live gate failed"


def test_backtest_endpoint(client):
    r = client.post("/api/backtest", json={"symbols": ["BTCUSDT"], "bars": 500, "train_model": True})
    assert r.status_code == 200, r.text
    body = r.json()
    assert "metrics" in body and "equity_curve" in body
    assert body["metrics"]["trades"] >= 0
    assert "valid_accuracy" in body["ml"]


def test_websocket_streams_snapshot(client):
    with client.websocket_connect("/ws") as ws:
        hello = ws.receive_json()
        assert hello["kind"] == "hello"
        msg = ws.receive_json()
        assert msg["kind"] in ("snapshot", "decision", "risk", "execution")
