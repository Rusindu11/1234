import hashlib, io, os, uuid
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
import httpx, psycopg, pytest
from rsai import billing, db, gateway, worker
from conftest import new_account


def key(h, k=None):
    return {**h, "Idempotency-Key": k or str(uuid.uuid4())}


def field(c, sql, *args):
    return list(db.one(c, sql, args).values())[0]


def order(h, user, p="basic-month", k=None):
    r = h.post("/api/billing/orders", json={"plan_id": p}, headers=key(user, k))
    assert r.status_code == 201, r.text
    return r.json()["id"]


def notify(h, oid, code="2", **replace):
    with db.pool().connection() as c:
        o = db.one(c, "SELECT * FROM orders WHERE id=%s", (oid,))
    f = {
        "merchant_id": "sandbox-test",
        "order_id": oid,
        "payhere_amount": f"{Decimal(o['amount_minor']) / 100:.2f}",
        "payhere_currency": o["currency"],
        "status_code": code,
        "payment_id": "pay-" + oid,
        "method": "VISA",
        "card_no": "************1234",
        **replace,
    }
    md = lambda s: hashlib.md5(s.encode()).hexdigest().upper()
    f["md5sig"] = (
        md(
            "".join(
                f[k]
                for k in (
                    "merchant_id",
                    "order_id",
                    "payhere_amount",
                    "payhere_currency",
                    "status_code",
                )
            )
            + md(os.environ["PAYHERE_MERCHANT_SECRET"])
        )
        if "md5sig" not in replace
        else replace["md5sig"]
    )
    return h.post("/api/billing/payhere/notify", data=f)


def test_auth_privacy_headers_and_identity(client, user):
    assert client.get("/api/me").status_code == 401
    assert client.get("/api/admin/finance", headers=user).status_code == 403
    assert (
        client.post(
            "/api/me/preferences",
            json={"name": "Hijacked"},
            headers={**user, "X-RS-Client": ""},
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/api/auth/login",
            json={"email": "creator@example.test", "password": "wrong"},
        ).status_code
        == 401
    )
    r = client.post(
        "/api/auth/login",
        headers={"X-RS-Client": "web"},
        json={
            "email": "creator@example.test",
            "password": "a sufficiently long passphrase",
        },
    )
    assert r.status_code == 200 and "token" not in r.json()
    assert "HttpOnly" in r.headers["set-cookie"] and "Secure" in r.headers["set-cookie"]
    assert (
        client.get("/api/me").json()["id"]
        == client.get("/api/me", headers=user).json()["id"]
    )
    assert (
        client.post(
            "/api/me/preferences",
            json={"theme": "light", "name": "Updated"},
            headers=user,
        ).status_code
        == 200
    )
    assert client.get("/api/me").json()["theme"] == "light"
    assert (
        client.post(
            "/api/me/delete",
            headers=user,
            json={"confirmation": "DELETE MY WORKSPACE", "password": "wrong"},
        ).status_code
        == 401
    )
    assert (
        client.post(
            "/api/me/delete",
            headers=user,
            json={
                "confirmation": "DELETE MY WORKSPACE",
                "password": "a sufficiently long passphrase",
            },
        ).status_code
        == 200
    )
    assert client.get("/api/me", headers=user).status_code == 401


def test_guest_registration_preserves_workspace(client):
    guest = client.post("/api/auth/guest", json={}).json()["token"]
    h = {"Authorization": "Bearer " + guest}
    uid = client.get("/api/me", headers=h).json()["id"]
    r = client.post(
        "/api/auth/register",
        headers=h,
        json={
            "name": "Real creator",
            "email": "upgraded@example.test",
            "password": "an original passphrase",
        },
    )
    assert r.status_code == 201
    u = client.get(
        "/api/me", headers={"Authorization": "Bearer " + r.json()["token"]}
    ).json()
    assert not u["is_guest"] and u["id"] == uid and u["balance"] == 108
    assert client.get("/api/me", headers=h).status_code == 401


def test_credit_hold_retry_fallback_and_thread_sync(client, user, monkeypatch):
    monkeypatch.setenv("OLLAMA_BASE_URL", "https://first.invalid/v1")
    calls = []

    def model(m, *args):
        calls.append(m["id"])
        if m["id"] == "qwen":
            raise gateway.ProviderError("Unreachable")
        return gateway.Result("A test transport response.", 11, "tokens")

    monkeypatch.setattr(gateway, "run_model", model)
    h = key(user)
    p = {"tool": "chat", "prompt": "Hello gateway"}
    a = client.post("/api/jobs", json=p, headers=h)
    b = client.post("/api/jobs", json=p, headers=h)
    assert a.status_code == 202 and a.json()["id"] == b.json()["id"]
    assert (
        client.post("/api/jobs", json={**p, "prompt": "Changed"}, headers=h).status_code
        == 409
    )
    assert client.get("/api/me", headers=user).json()["balance"] == 99
    assert worker.work_once()
    assert calls == ["qwen", "llama"]
    assert not worker.work_once()
    d = client.get("/api/threads/" + a.json()["thread_id"], headers=user).json()
    assert len(d["messages"]) == 2 and d["messages"][-1]["role"] == "assistant"
    assert d["jobs"][0]["status"] == "succeeded"
    with db.pool().connection() as c:
        assert field(c, "SELECT count(*) FROM credit_events WHERE delta<0") == 1
        assert field(c, "SELECT sum(credits) FROM usage") == 1
        assert field(c, "SELECT count(*) FROM holds") == 0
    other = new_account(client, "another")
    assert (
        client.get("/api/threads/" + a.json()["thread_id"], headers=other).status_code
        == 404
    )
    assert client.get("/api/jobs/" + a.json()["id"], headers=other).status_code == 404


def test_queue_failure_expiry_and_recovery(client, user, monkeypatch):
    def down(*a):
        raise gateway.ProviderError("Provider unavailable.")

    monkeypatch.setattr(gateway, "run_model", down)
    p = {"tool": "chat", "prompt": "A request"}
    a = client.post("/api/jobs", json=p, headers=key(user)).json()
    worker.work_once()
    assert client.get("/api/jobs/" + a["id"], headers=user).json()["status"] == "failed"
    assert client.get("/api/me", headers=user).json()["balance"] == 100
    a = client.post("/api/jobs", json=p, headers=key(user)).json()
    with db.pool().connection() as c:
        c.execute(
            "UPDATE jobs SET started_at=now()-interval '13 minutes',status='running' WHERE id=%s",
            (a["id"],),
        )
    worker.maintenance()
    assert client.get("/api/me", headers=user).json()["balance"] == 100
    assert client.get("/api/jobs/" + a["id"], headers=user).json()["status"] == "failed"
    with db.pool().connection() as c:
        c.execute(
            "UPDATE lots SET start_at=now()-interval '3 days',expires_at=now()-interval '1 day'"
        )
    worker.expire_lots()
    worker.expire_lots()
    assert client.get("/api/me", headers=user).json()["balance"] == 0
    with db.pool().connection() as c:
        assert (
            field(c, "SELECT count(*) FROM credit_events WHERE kind='Credit expiry'")
            == 1
        )


def test_parallel_requests_never_overspend(client, user):
    with db.pool().connection() as c:
        c.execute("UPDATE lots SET remaining=1")
    with ThreadPoolExecutor(6) as t:
        rs = list(
            t.map(
                lambda i: client.post(
                    "/api/jobs",
                    json={"tool": "chat", "prompt": "Test " + str(i)},
                    headers=key(user),
                ),
                range(6),
            )
        )
    assert sorted(r.status_code for r in rs) == [202, 402, 402, 402, 402, 402]
    with db.pool().connection() as c:
        assert (
            field(c, "SELECT count(*) FROM threads") == 1
            and field(c, "SELECT sum(held) FROM lots") == 1
        )


def test_checkout_amount_forgery_and_webhook_replay(client, user, merchant):
    k = str(uuid.uuid4())
    oid = order(client, user, k=k)
    assert order(client, user, k=k) == oid
    assert client.get("/api/billing/checkout/" + oid + "?ticket=bad").status_code == 403
    assert notify(client, oid, md5sig="bad").status_code == 403
    assert notify(client, oid, payhere_amount="0.01").status_code == 409
    assert notify(client, oid, payhere_currency="USD").status_code == 409
    assert client.get("/api/me", headers=user).json()["balance"] == 100
    with ThreadPoolExecutor(4) as t:
        assert all(
            r.status_code == 200 for r in t.map(lambda _: notify(client, oid), range(4))
        )
    assert client.get("/api/me", headers=user).json()["balance"] == 500
    assert notify(client, oid, "-2").status_code == 200
    with db.pool().connection() as c:
        assert (
            field(c, "SELECT count(*) FROM journals") == 1
            and field(c, "SELECT count(*) FROM subscriptions") == 1
        )
        assert field(c, "SELECT sum(signed_minor) FROM ledger_lines") == 0
        assert field(c, "SELECT card_last4 FROM orders") == "1234"
    with pytest.raises(psycopg.Error):
        with db.pool().connection() as c:
            c.execute("UPDATE journals SET amount_minor=1")


def test_declines_renewal_tier_switch_and_refund(
    client, user, merchant, privileged, monkeypatch
):
    failed = order(client, user)
    assert notify(client, failed, "-2").status_code == 200
    assert client.get("/api/me", headers=user).json()["balance"] == 100
    a = order(client, user)
    notify(client, a)
    b = order(client, user, "premium-year")
    notify(client, b)
    assert client.get("/api/me", headers=user).json()["plan"] == "Basic Monthly"
    assert client.get("/api/me", headers=user).json()["balance"] == 500
    with db.pool().connection() as c:
        terms = db.allrows(
            c, "SELECT start_at,end_at FROM subscriptions ORDER BY start_at"
        )
        assert terms[0]["end_at"] == terms[1]["start_at"]
        assert (terms[1]["end_at"] - terms[1]["start_at"]).days >= 365
    assert (
        client.post(
            "/api/billing/subscriptions/cancel", json={}, headers=user
        ).status_code
        == 200
    )
    monkeypatch.setenv("PAYHERE_APP_ID", "test-client")
    monkeypatch.setenv("PAYHERE_APP_SECRET", "test-secret")
    state = ["RECEIVED"]
    refund_calls = []

    def merchant_api(method, path, **kw):
        if path.endswith("/refund"):
            refund_calls.append(kw)
            return {"status": 1}
        return {
            "status": 1,
            "data": [
                {
                    "order_id": a,
                    "payment_id": "pay-" + a,
                    "amount": "590.00",
                    "currency": "LKR",
                    "status": state[0],
                }
            ],
        }

    monkeypatch.setattr(billing, "merchant", merchant_api)
    path = "/api/admin/payments/" + a
    assert client.post(path + "/refund", headers=privileged, json={}).status_code == 409
    assert (
        client.post(path + "/reconcile", headers=privileged, json={}).status_code == 200
    )
    assert client.post(path + "/refund", headers=privileged, json={}).status_code == 200
    assert client.post(path + "/refund", headers=privileged, json={}).status_code == 409
    assert len(refund_calls) == 1
    state[0] = "REFUNDED"
    assert (
        client.post(path + "/reconcile", headers=privileged, json={}).status_code == 200
    )
    assert (
        client.post(path + "/reconcile", headers=privileged, json={}).status_code == 200
    )
    with db.pool().connection() as c:
        assert field(c, "SELECT count(*) FROM journals WHERE category='refunds'") == 1
        assert field(c, "SELECT sum(signed_minor) FROM ledger_lines") == 0
    assert client.get("/api/me", headers=user).json()["balance"] == 100


def test_full_rollback_on_duplicate_provider_reference(client, user, merchant):
    a = order(client, user)
    b = order(client, user)
    notify(client, a, payment_id="unique-1")
    assert notify(client, b, payment_id="unique-1").status_code == 409
    with db.pool().connection() as c:
        assert (
            field(c, "SELECT count(*) FROM lots WHERE order_id=%s", b) == 0
            and field(c, "SELECT count(*) FROM journals") == 1
        )
    notify(client, a, "-3", payment_id="unique-1")
    notify(client, a, "-3", payment_id="unique-1")
    assert client.get("/api/me", headers=user).status_code == 403


def test_admin_controls_reconciliation_reports(
    client, user, privileged, merchant, monkeypatch
):
    oid = order(client, user)
    notify(client, oid)
    uid = client.get("/api/me", headers=user).json()["id"]
    amount = {"amount": 7, "kind": "promotion", "reason": "Test promotion", "days": 12}
    h = key(privileged)
    path = "/api/admin/users/" + uid + "/credits"
    assert client.post(path, json=amount, headers=h).status_code == 200
    assert client.post(path, json=amount, headers=h).status_code == 200
    assert client.post(path, json={**amount, "amount": 8}, headers=h).status_code == 409
    assert (
        client.post(
            path, json={**amount, "amount": -9000}, headers=key(privileged)
        ).status_code
        == 409
    )
    assert client.get("/api/me", headers=user).json()["balance"] == 507
    j = client.post(
        "/api/jobs",
        json={"tool": "chat", "prompt": "Test cost tracking"},
        headers=key(user),
    )
    assert j.status_code == 202
    monkeypatch.setattr(
        gateway, "run_model", lambda *a: gateway.Result("Test response", 25, "tokens")
    )
    worker.work_once()
    with db.pool().connection() as c:
        usage = field(c, "SELECT id FROM usage LIMIT 1")
    cpath = f"/api/admin/usage/{usage}/reconcile"
    assert (
        client.post(
            cpath,
            headers=key(privileged),
            json={"amount_minor": 125, "reference": "invoice-42"},
        ).status_code
        == 200
    )
    assert (
        client.post(
            cpath,
            headers=key(privileged),
            json={"amount_minor": 125, "reference": "invoice-42"},
        ).status_code
        == 409
    )
    h = key(privileged)
    expense = {
        "amount_minor": 200,
        "reference": "hosting-35",
        "currency": "LKR",
        "category": "hosting",
        "unpaid": False,
    }
    assert (
        client.post("/api/admin/expenses", headers=h, json=expense).status_code == 200
    )
    assert (
        client.post("/api/admin/expenses", headers=h, json=expense).status_code == 200
    )
    report = client.get("/api/admin/finance", headers=privileged).json()
    assert report["trial_balance"] == 0 and report["outstanding_minor"] == 125
    assert report["periods"]["all"]["net_profit"] == 59000 - 325
    assert len(report["by_service"]) == 1
    assert (
        client.get("/api/admin/finance?currency=USD", headers=privileged).json()[
            "periods"
        ]["all"]["sales"]
        == 0
    )
    assert client.get(
        "/api/admin/records?export=pdf", headers=privileged
    ).content.startswith(b"%PDF")
    assert (
        "hosting-35"
        in client.get("/api/admin/records?export=csv", headers=privileged).text
    )
    assert (
        client.post(
            "/api/admin/users/" + uid, json={"suspended": True}, headers=privileged
        ).status_code
        == 200
    )
    assert client.get("/api/me", headers=user).status_code == 401


def test_upload_ownership_and_closed_integrations(client, user):
    assert (
        client.post(
            "/api/billing/orders", headers=key(user), json={"plan_id": "basic-month"}
        ).status_code
        == 503
    )
    assert (
        client.post(
            "/api/jobs", headers=key(user), json={"tool": "image", "prompt": "A plant"}
        ).status_code
        == 503
    )
    assert (
        client.post(
            "/api/files",
            headers=user,
            files={"file": ("unsafe.pdf", b"not a pdf", "application/pdf")},
        ).status_code
        == 415
    )
    f = client.post(
        "/api/files",
        headers=user,
        files={"file": ("sample.txt", b"Hello", "text/plain")},
    ).json()
    other = new_account(client, "reader")
    assert client.get("/api/files/" + f["id"], headers=other).status_code == 404
    assert client.get("/api/files/" + f["id"], headers=user).content == b"Hello"
    assert (
        client.post(
            "/api/jobs",
            headers=key(user),
            json={"tool": "pdf", "prompt": "Analyze", "attachment_id": f["id"]},
        ).status_code
        == 422
    )


def test_provider_transport_contracts(monkeypatch):
    # Actual adapter serialization using an in-memory HTTP transport, not a live paid API.
    import base64
    from PIL import Image

    b = io.BytesIO()
    Image.new("RGB", (2, 2)).save(b, "PNG")
    seen = []

    def respond(r):
        seen.append((r.method, r.url.path))
        p = r.url.path
        if p.endswith("completions"):
            return httpx.Response(
                200,
                json={
                    "choices": [{"message": {"content": "fixture"}}],
                    "usage": {"total_tokens": 9},
                },
            )
        if p.endswith("generations"):
            return httpx.Response(
                200,
                json={"data": [{"b64_json": base64.b64encode(b.getvalue()).decode()}]},
            )
        if p.endswith("transcriptions"):
            return httpx.Response(200, json={"text": "transcript fixture"})
        if p.endswith("speech"):
            return httpx.Response(200, content=b"ID3" + b"0" * 30)
        if p.endswith("/videos"):
            return httpx.Response(200, json={"id": "vid-1", "status": "completed"})
        if p.endswith("content"):
            return httpx.Response(200, content=b"0000ftyp" + b"0" * 16)
        if p.endswith("search"):
            return httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "title": "Source",
                            "url": "https://example.org",
                            "content": "Reference",
                        }
                    ]
                },
            )
        return httpx.Response(404)

    monkeypatch.setattr(
        gateway,
        "client",
        lambda p: httpx.Client(
            base_url="https://model.invalid/v1/", transport=httpx.MockTransport(respond)
        ),
    )
    monkeypatch.setenv("SEARXNG_URL", "https://search.invalid")
    m = {"id": "m", "provider": "openai", "engine": "test"}
    for tool in [
        "chat",
        "summary",
        "translate",
        "code",
        "document",
        "image",
        "video",
        "tts",
        "research",
        "search",
        "vision",
        "transcribe",
        "voice",
        "file",
    ]:
        f = (
            {"name": "sample.txt", "mime": "text/plain", "bytes": b"test file"}
            if tool == "file"
            else {"name": "sample.wav", "mime": "audio/wav", "bytes": b"RIFF"}
            if tool in ["voice", "transcribe"]
            else {"name": "image.png", "mime": "image/png", "bytes": b.getvalue()}
            if tool == "vision"
            else None
        )
        r = gateway.run_model(m, tool, "a request", [], f)
        assert r.text and r.quantity > 0
        if tool in ["tts", "voice", "video", "image", "document"]:
            assert r.data
    assert ("POST", "/v1/videos") in seen and (
        "GET",
        "/v1/videos/vid-1/content",
    ) in seen


def test_pdf_parser_and_model_fallback_disabled_route(client, user, monkeypatch):
    from reportlab.pdfgen import canvas

    out = io.BytesIO()
    d = canvas.Canvas(out)
    d.drawString(50, 750, "An original studio document.")
    d.save()
    assert "original studio" in gateway.extract(
        {"mime": "application/pdf", "bytes": out.getvalue()}
    )
    with db.pool().connection() as c:
        c.execute("UPDATE models SET health='offline' WHERE id='local'")
    assert (
        client.post(
            "/api/jobs",
            headers=key(user),
            json={"tool": "chat", "prompt": "Not available"},
        ).status_code
        == 503
    )


def test_verified_google_never_links_existing_password_identity(
    client, user, monkeypatch
):
    from google.oauth2 import id_token

    monkeypatch.setenv("GOOGLE_CLIENT_ID", "test-audience")
    claims = {
        "email_verified": True,
        "sub": "test-subject",
        "name": "Identity",
        "email": "creator@example.test",
    }

    def verify(t, r, a):
        assert a == "test-audience"
        return claims

    monkeypatch.setattr(id_token, "verify_oauth2_token", verify)
    p = {"id_token": "x" * 50}
    assert client.post("/api/auth/google", json=p).status_code == 409
    claims["email"] = "google@example.test"
    assert client.post("/api/auth/google", json=p).status_code == 200
    claims["email_verified"] = False
    assert client.post("/api/auth/google", json=p).status_code == 403


def test_one_time_bootstrap_requires_enrollment(client, monkeypatch):
    import pyotp, sys, secrets
    from cryptography.fernet import Fernet
    from rsai import cli

    code = secrets.token_urlsafe(8)
    pw = secrets.token_urlsafe(24)
    secret = pyotp.random_base32()
    monkeypatch.setenv("ADMIN_ENCRYPTION_KEY", Fernet.generate_key().decode())
    monkeypatch.setenv("ADMIN_BOOTSTRAP_CODE", code)
    monkeypatch.setattr(pyotp, "random_base32", lambda: secret)
    monkeypatch.setattr(
        sys, "argv", ["rsai.cli", "bootstrap", "--email", "secure-owner@example.test"]
    )
    inputs = iter([code, pw, pw, pyotp.TOTP(secret).now()])
    monkeypatch.setattr(cli.getpass, "getpass", lambda q: next(inputs))
    cli.main()
    with pytest.raises(SystemExit, match="already consumed"):
        cli.main()
    with db.pool().connection() as c:
        assert (
            field(c, "SELECT count(*) FROM audit WHERE action='admin.bootstrap'") == 1
        )
        assert field(c, "SELECT otp_secret FROM users WHERE role='admin'") != secret


def test_catalog_snapshot_and_ledger_filters(client, user, merchant, privileged):
    oid = order(client, user)
    p = next(
        x
        for x in client.get("/api/admin/config", headers=privileged).json()["plans"]
        if x["id"] == "basic-month"
    )
    p["price_minor"] += 2345
    p["discount"] = 10
    assert (
        client.post("/api/admin/plans", json=p, headers=privileged).status_code == 200
    )
    # Editing a package never changes the signed price of an existing order.
    assert notify(client, oid).status_code == 200
    h = client.get("/api/admin/records?q=" + oid, headers=privileged)
    assert len(h.json()) == 1 and h.json()[0]["amount_minor"] == 59000
    assert client.get("/api/admin/records?q=missing", headers=privileged).json() == []
    assert client.get("/api/admin/records?export=csv", headers=user).status_code == 403


def test_embedded_preview_scopes_cookie_without_exposing_bearer(client, monkeypatch):
    monkeypatch.setenv("EMBEDDED_PREVIEW_COOKIES", "1")
    headers = {"X-RS-Client": "web"}
    r = client.post("/api/auth/guest", headers=headers, json={})
    cookie = r.headers["set-cookie"]
    assert r.status_code == 201 and "token" not in r.json()
    assert all(
        x in cookie
        for x in ["HttpOnly", "Secure", "SameSite=none", "Partitioned", "Path=/api"]
    )
    assert client.get("/api/me").status_code == 200
    assert (
        "Max-Age=0"
        in client.post("/api/auth/logout", headers=headers, json={}).headers[
            "set-cookie"
        ]
    )
    assert client.get("/api/me").status_code == 401
