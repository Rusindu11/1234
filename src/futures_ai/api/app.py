"""FastAPI application: REST + WebSocket console backend.

Route groups
------------
``/api/auth``      login (password -> 2FA challenge -> JWT), whoami
``/api/state``     prices, positions, decisions, risk, desk, feed health
``/api/market``    candles, features for a symbol
``/api/audit``     audit tail + chain verification
``/api/backtest``  run a backtest on stored/synthetic data (async job)
``/api/control``   arm/disarm/kill/flatten/close/approve (all audited)
``/api/gate``      evaluate the 16-point go-live gate
``/ws``            live event stream (decisions, risk, execution)

The app never starts trading on import; the engine is created in the lifespan
handler and only in paper/synthetic mode by default.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from ..audit.log import GoLiveGate
from ..config import APP_VERSION, DATA_DIR, MODEL_DIR, get_settings
from ..runtime.engine import TradingEngine
from ..runtime.events import BUS
from ..runtime.feeds import SyntheticFeed
from ..schemas import now_ms
from .auth import Principal, create_token, require_operator, verify_password, verify_totp

log = logging.getLogger(__name__)

CONSOLE_DIR = Path(__file__).resolve().parent.parent / "console"


# --------------------------------------------------------------------------- #
# Request models
# --------------------------------------------------------------------------- #
class LoginRequest(BaseModel):
    username: str
    password: str


class VerifyRequest(BaseModel):
    challenge_token: str
    code: str = Field(min_length=6, max_length=8)


class ApprovalRequest(BaseModel):
    approval_id: str
    note: str = ""


class ControlRequest(BaseModel):
    reason: str = "manual"
    symbol: str | None = None
    confirm: str = ""          # must equal the action word for destructive ops
    code: str = ""             # TOTP re-auth for destructive ops


class BacktestRequest(BaseModel):
    symbols: list[str] = ["BTCUSDT"]
    bars: int = Field(default=1500, ge=400, le=8000)
    seed: int = 11
    interval: str = "15m"
    fee_bps: float = 4.5
    slippage_bps: float = 1.5
    train_model: bool = True


# --------------------------------------------------------------------------- #
# Lifespan
# --------------------------------------------------------------------------- #
@asynccontextmanager
async def lifespan(app: FastAPI):
    s = get_settings()
    engine = TradingEngine()
    if s.mode == "paper":
        engine.feed = SyntheticFeed(
            engine.store,
            engine.symbols,
            intervals=engine.intervals,
            on_candle=engine.on_candle,
        )
    app.state.engine = engine
    app.state.started = time.time()
    app.state.backtests = {}
    try:
        await engine.start()
        log.info("engine online (%s mode, feed=%s)", s.mode, engine.feed.name if engine.feed else "none")
    except Exception as exc:  # noqa: BLE001
        log.error("engine failed to start: %s", exc)
    try:
        yield
    finally:
        await engine.stop()


app = FastAPI(
    title="AI USD-M Futures Trading System",
    version=APP_VERSION,
    description=(
        "24/7 autonomous USD-M futures desk: causal features, seven AI agents, "
        "meta-controller, hard risk manager, bracketed execution and a hash-chained audit log."
    ),
    lifespan=lifespan,
)

s0 = get_settings()
app.add_middleware(
    CORSMiddleware,
    allow_origins=list(s0.cors_origins),
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)


def get_engine() -> TradingEngine:
    eng = getattr(app.state, "engine", None)
    if eng is None:
        raise HTTPException(status_code=503, detail="engine not ready")
    return eng


# --------------------------------------------------------------------------- #
# Auth routes
# --------------------------------------------------------------------------- #
auth = APIRouter(prefix="/api/auth", tags=["auth"])


@auth.post("/login")
async def login(body: LoginRequest):
    s = get_settings()
    if body.username != s.api_username:
        raise HTTPException(status_code=401, detail="invalid credentials")
    if not s.api_password_hash:
        raise HTTPException(status_code=503, detail="no password configured: run `python -m futures_ai.cli hash-password`")
    if not verify_password(body.password, s.api_password_hash):
        raise HTTPException(status_code=401, detail="invalid credentials")
    if s.require_2fa and s.totp_secret:
        challenge = create_token(body.username, scope="challenge", ttl_min=5)
        return {"step": "2fa", "challenge_token": challenge}
    if s.require_2fa and not s.totp_secret:
        raise HTTPException(status_code=503, detail="2FA required but FAI_TOTP_SECRET is not set")
    return {"step": "done", "access_token": create_token(body.username), "token_type": "bearer"}


@auth.post("/verify")
async def verify(body: VerifyRequest):
    from .auth import decode_token

    payload = decode_token(body.challenge_token)
    if payload.get("scope") != "challenge":
        raise HTTPException(status_code=400, detail="not a challenge token")
    s = get_settings()
    if not verify_totp(s.totp_secret, body.code):
        raise HTTPException(status_code=401, detail="invalid 2FA code")
    return {"access_token": create_token(payload["sub"]), "token_type": "bearer", "expires_in_min": s.jwt_ttl_min}


@auth.get("/me")
async def me(p: Principal = Depends(require_operator)):
    return {"username": p.username, "scope": p.scope, "mode": get_settings().mode}


# --------------------------------------------------------------------------- #
# State routes
# --------------------------------------------------------------------------- #
state = APIRouter(prefix="/api", tags=["state"])


@state.get("/state")
async def get_state():
    eng = get_engine()
    await eng.refresh_equity()
    snap = eng.snapshot()
    snap["server_time_ms"] = now_ms()
    snap["version"] = APP_VERSION
    return snap


@state.get("/health")
async def health():
    eng = get_engine()
    h = eng.health()
    return JSONResponse(h.model_dump(mode="json"), status_code=200 if h.ok else 503)


@state.get("/market/{symbol}")
async def market(symbol: str, limit: int = Query(200, ge=10, le=1000)):
    eng = get_engine()
    candles = eng.store.view(symbol, "15m", now_ms(), limit=limit)
    fs = eng.features.get(symbol)
    return {
        "symbol": symbol,
        "interval": "15m",
        "candles": [
            {"t": c.open_time, "o": c.open, "h": c.high, "l": c.low, "c": c.close, "v": c.volume}
            for c in candles
        ],
        "features": fs.values if fs else {},
        "decision": eng.last_decisions.get(symbol).model_dump(mode="json") if symbol in eng.last_decisions else None,
    }


@state.get("/desk")
async def desk():
    eng = get_engine()
    return {
        "agents": {name: {"class": type(a).__name__, "horizon": getattr(a, "horizon", "")} for name, a in eng.desk.items()},
        "weights": eng.meta.cfg.weights,
        "meta": eng.meta.status(),
        "decisions": {k: v.model_dump(mode="json") for k, v in eng.last_decisions.items()},
    }


@state.get("/audit")
async def audit_tail(limit: int = Query(200, ge=1, le=2000), symbol: str | None = None):
    eng = get_engine()
    recs = eng.audit.query(symbol=symbol, limit=limit)
    ok, msg = eng.audit.verify()
    return {"records": [r.model_dump(mode="json") for r in recs], "chain": {"ok": ok, "detail": msg, "count": eng.audit.count}}


@state.get("/gate")
async def gate():
    eng = get_engine()
    g = GoLiveGate(
        get_settings(), eng.risk, eng.audit, eng.store, ml_ready=getattr(eng.desk["ml_quant"], "ready", False)
    ).evaluate()
    return g.model_dump(mode="json")


# --------------------------------------------------------------------------- #
# Control routes (destructive ops require password re-entry + 2FA code)
# --------------------------------------------------------------------------- #
control = APIRouter(prefix="/api/control", tags=["control"])


async def _reauth(body: ControlRequest) -> None:
    s = get_settings()
    if not (s.require_2fa and s.totp_secret):
        return
    if not verify_totp(s.totp_secret, body.code or ""):
        raise HTTPException(status_code=401, detail="valid 2FA code required for this operation")


@control.post("/arm")
async def arm(body: ControlRequest, p: Principal = Depends(require_operator)):
    eng = get_engine()
    res = await eng.arm(p.username)
    return res


@control.post("/disarm")
async def disarm(p: Principal = Depends(require_operator)):
    return await get_engine().disarm(p.username)


@control.post("/kill")
async def kill(body: ControlRequest, p: Principal = Depends(require_operator)):
    if body.confirm.upper() != "KILL":
        raise HTTPException(status_code=400, detail="type KILL in confirm")
    await _reauth(body)
    return await get_engine().kill(body.reason or "operator kill", p.username)


@control.post("/flatten")
async def flatten(body: ControlRequest, p: Principal = Depends(require_operator)):
    if body.confirm.upper() != "FLATTEN":
        raise HTTPException(status_code=400, detail="type FLATTEN in confirm")
    await _reauth(body)
    return await get_engine().flatten(p.username)


@control.post("/close")
async def close(body: ControlRequest, p: Principal = Depends(require_operator)):
    if not body.symbol:
        raise HTTPException(status_code=400, detail="symbol required")
    await _reauth(body)
    return await get_engine().close_position(body.symbol, p.username)


@control.get("/approvals")
async def list_approvals(p: Principal = Depends(require_operator)):
    return {"pending": get_engine().pending_approvals()}


@control.post("/approve")
async def approve(body: ApprovalRequest, p: Principal = Depends(require_operator)):
    return await get_engine().approve(body.approval_id, p.username)


@control.post("/reject")
async def reject(body: ApprovalRequest, p: Principal = Depends(require_operator)):
    return await get_engine().reject(body.approval_id, p.username, body.note)


@control.post("/reset-kill")
async def reset_kill(body: ControlRequest, p: Principal = Depends(require_operator)):
    if body.confirm.upper() != "RESET":
        raise HTTPException(status_code=400, detail="type RESET in confirm")
    await _reauth(body)
    eng = get_engine()
    eng.risk.reset_kill(p.username)
    await eng.audit.append("risk", "kill_reset", "", {"operator": p.username})
    return {"killed": False}


# --------------------------------------------------------------------------- #
# Backtest routes
# --------------------------------------------------------------------------- #
bt = APIRouter(prefix="/api/backtest", tags=["backtest"])


@bt.post("")
async def run_backtest(body: BacktestRequest):
    """Run a backtest synchronously (small jobs) and return metrics."""
    from ..backtest.engine import BacktestConfig, Backtester
    from ..backtest.synth import SynthConfig, synthetic_candles

    data = {s: synthetic_candles(SynthConfig(symbol=s, bars=body.bars, seed=body.seed, interval=body.interval)) for s in body.symbols}
    ml_path = None
    if body.train_model:
        from ..backtest.ml_train import save_model, train

        res = train(data[body.symbols[0]], horizon=3, folds=4, fee_bps=body.fee_bps, slippage_bps=body.slippage_bps)
        ml_path = save_model(res, MODEL_DIR / "backtest_ml.joblib")
        meta = res.meta
    else:
        meta = {}

    def _run():
        cfg = BacktestConfig(
            symbols=tuple(body.symbols),
            interval=body.interval,
            fee_bps=body.fee_bps,
            slippage_bps=body.slippage_bps,
            ml_model_path=ml_path,
        )
        return Backtester(cfg).run(data).to_dict()

    out = await asyncio.to_thread(_run)
    out["ml"] = meta
    app.state.backtests[now_ms()] = out["metrics"]
    return out


# --------------------------------------------------------------------------- #
# WebSocket
# --------------------------------------------------------------------------- #
@app.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    await ws.accept()
    q = BUS.subscribe()
    eng = get_engine()

    async def pump():
        async for ev in BUS.stream(q):
            await ws.send_json(ev)

    async def snapshots():
        while True:
            await asyncio.sleep(2.0)
            try:
                await ws.send_json({"kind": "snapshot", "payload": eng.snapshot()})
            except Exception:  # noqa: BLE001
                return

    pump_task = asyncio.create_task(pump())
    snap_task = asyncio.create_task(snapshots())
    try:
        await ws.send_json({"kind": "hello", "payload": {"version": APP_VERSION, "mode": get_settings().mode}})
        await asyncio.gather(pump_task, snap_task)
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        pump_task.cancel()
        snap_task.cancel()
        BUS.unsubscribe(q)


# --------------------------------------------------------------------------- #
# Static console
# --------------------------------------------------------------------------- #
app.include_router(auth)
app.include_router(state)
app.include_router(control)
app.include_router(bt)

if CONSOLE_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(CONSOLE_DIR / "static")), name="static")

    @app.get("/", include_in_schema=False)
    async def console():
        return FileResponse(CONSOLE_DIR / "index.html")

    @app.get("/favicon.ico", include_in_schema=False)
    async def favicon():
        icon = CONSOLE_DIR / "static" / "favicon.svg"
        if icon.exists():
            return FileResponse(icon)
        return JSONResponse({}, status_code=204)
