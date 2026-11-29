"""These tests refuse to reset anything except an explicitly named test DB."""

import os, secrets, sys
from pathlib import Path
import psycopg, pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
TEST_URL = os.getenv("RS_AI_TEST_DATABASE_URL")
if TEST_URL:
    os.environ["DATABASE_URL"] = TEST_URL
from rsai.main import app
from rsai import db, auth


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    if not TEST_URL:
        pytest.skip(
            "Set RS_AI_TEST_DATABASE_URL to a disposable rsai_test* PostgreSQL database."
        )
    with psycopg.connect(TEST_URL, autocommit=True) as c:
        assert (
            c.execute("SELECT current_database()").fetchone()[0].startswith("rsai_test")
        ), "Refusing destructive reset of a non-test database"
        c.execute("DROP SCHEMA public CASCADE")
        c.execute("CREATE SCHEMA public")
    for k in (
        "REDIS_URL",
        "OPENAI_API_KEY",
        "OLLAMA_BASE_URL",
        "SEARXNG_URL",
        "GOOGLE_CLIENT_ID",
        "PAYHERE_MERCHANT_ID",
        "PAYHERE_MERCHANT_SECRET",
        "PUBLIC_ORIGIN",
        "PAYHERE_APP_ID",
        "PAYHERE_APP_SECRET",
        "PAYHERE_MODE",
        "AUTO_MIGRATE",
    ):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("COMPATIBLE_BASE_URL", "https://inference.invalid/v1")
    db.migrate()
    yield
    if db._pool:
        db._pool.close()
        db._pool = None


@pytest.fixture
def client():
    with TestClient(
        app, base_url="https://testserver", headers={"X-RS-Client": "android"}
    ) as h:
        yield h


def new_account(h, name="creator"):
    r = h.post(
        "/api/auth/register",
        json={
            "email": name + "@example.test",
            "name": name,
            "password": "a sufficiently long passphrase",
        },
    )
    assert r.status_code == 201, r.text
    return {"Authorization": "Bearer " + r.json()["token"]}


@pytest.fixture
def user(client):
    return new_account(client)


@pytest.fixture
def privileged(client, monkeypatch):
    import pyotp
    from cryptography.fernet import Fernet

    monkeypatch.setenv("ADMIN_ENCRYPTION_KEY", Fernet.generate_key().decode())
    secret = pyotp.random_base32()
    pw = secrets.token_urlsafe(22)
    with db.pool().connection() as c:
        c.execute(
            "INSERT INTO users(email,name,password_hash,role,otp_secret)VALUES('owner@example.test','Owner',%s,'admin',%s)",
            (auth.passwords.hash(pw), auth.cipher().encrypt(secret.encode()).decode()),
        )
    cred = {"email": "owner@example.test", "password": pw}
    assert client.post("/api/auth/login", json=cred).status_code == 401
    cred["otp"] = pyotp.TOTP(secret).now()
    r = client.post("/api/auth/login", json=cred)
    assert r.status_code == 200, r.text
    assert (
        client.post("/api/auth/login", json=cred).status_code == 401
    )  # consumed time step cannot be replayed
    return {"Authorization": "Bearer " + r.json()["token"]}


@pytest.fixture
def merchant(monkeypatch):
    monkeypatch.setenv("PAYHERE_MERCHANT_ID", "sandbox-test")
    monkeypatch.setenv("PAYHERE_MERCHANT_SECRET", secrets.token_hex(24))
    monkeypatch.setenv("PUBLIC_ORIGIN", "https://testserver")
    monkeypatch.setenv("PAYHERE_MODE", "sandbox")


def pytest_runtest_logreport(report):
    if os.getenv("GITHUB_ACTIONS") and report.failed:
        print(f"::error title=Contract test failed::{report.nodeid} ({report.when})")
