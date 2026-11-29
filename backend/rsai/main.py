import os
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.datastructures import Headers
from . import admin, auth, billing, jobs, gateway
from .db import ready, pool, one, allrows


@asynccontextmanager
async def lifespan(app):
    ready()
    yield


app = FastAPI(
    title="RS AI Gateway",
    version="1.0.0",
    lifespan=lifespan,
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)
for r in (auth.router, billing.router, jobs.router, admin.router):
    app.include_router(r)


class Guard:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        h = Headers(scope=scope)
        method = scope["method"]
        webhook = scope["path"] == "/api/billing/payhere/notify"

        async def reject(code, msg):
            await JSONResponse({"detail": msg}, status_code=code)(scope, receive, send)

        if method not in ("HEAD", "GET", "OPTIONS"):
            if not webhook and h.get("x-rs-client") not in ("web", "android"):
                return await reject(403, "Missing RS AI client header.")
            origin = os.getenv("PUBLIC_ORIGIN", "").rstrip("/")
            if not webhook and h.get("origin") and origin and h["origin"] != origin:
                return await reject(403, "Origin not permitted.")
            limit = (
                65536
                if webhook
                else (9 * 1024 * 1024 if scope["path"] == "/api/files" else 100000)
            )
            try:
                if int(h.get("content-length", "0")) > limit:
                    return await reject(413, "Request is too large.")
            except ValueError:
                return await reject(400, "Invalid length.")
            data = bytearray()
            while True:
                msg = await receive()
                if msg["type"] == "http.disconnect":
                    return
                data.extend(msg.get("body", b""))
                if len(data) > limit:
                    return await reject(413, "Request is too large.")
                if not msg.get("more_body"):
                    break
            first = True

            async def body():
                nonlocal first
                if first:
                    first = False
                    return {
                        "type": "http.request",
                        "body": bytes(data),
                        "more_body": False,
                    }
                return await receive()

            return await self.app(scope, body, send)
        return await self.app(scope, receive, send)


app.add_middleware(Guard)


@app.exception_handler(RequestValidationError)
async def bad_input(req, err):
    # Do not echo rejected passwords, token values or file bytes in validation errors.
    return JSONResponse(
        {
            "detail": "Check your input: "
            + ", ".join(".".join(map(str, e["loc"][1:])) for e in err.errors()[:4])
        },
        status_code=422,
    )


@app.middleware("http")
async def security(req: Request, call_next):
    res = await call_next(req)
    res.headers["X-Content-Type-Options"] = "nosniff"
    res.headers["Cache-Control"] = "private, no-store"
    res.headers["Referrer-Policy"] = "no-referrer"
    return res


@app.get("/api/health")
def health():
    with pool().connection() as c:
        one(c, "SELECT 1")
        return {"status": "online", "database": "online"}


@app.get("/api/catalog")
def catalog():
    with pool().connection() as c:
        plans = allrows(c, "SELECT * FROM plans WHERE enabled ORDER BY price_minor")
        models = allrows(
            c,
            "SELECT id,name,provider,tools,credits,priority,premium,enabled,health,checked_at FROM models WHERE enabled ORDER BY priority,id",
        )
        features = allrows(c, "SELECT * FROM features ORDER BY id")
        for p in plans:
            p["price_minor"] = billing.effective(p)
        for m in models:
            m["configured"] = gateway.configured(m)
            m["available_tools"] = [
                t
                for t in m["tools"]
                if gateway.configured(m, t)
                and m["health"] not in ("offline", "not listed")
                and any(f["id"] == t and f["enabled"] for f in features)
            ]
        return {
            "plans": plans,
            "models": models,
            "features": features,
            "google_client_id": os.getenv("GOOGLE_CLIENT_ID", ""),
            "billing_available": billing.enabled(),
            "billing_mode": os.getenv("PAYHERE_MODE", "sandbox"),
            "signup_credits": one(
                c, "SELECT value FROM settings WHERE key='signup_credits'"
            )["value"],
        }
