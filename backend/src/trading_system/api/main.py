"""FastAPI Backend: JWT+Refresh Rotation, TOTP 2FA, WebSocket Push, Approval Flow, Go-Live Gate, Emergency & APK Update."""

from __future__ import annotations

import asyncio
import math
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import jwt
from fastapi import Depends, FastAPI, Header, HTTPException, Request, Response, WebSocket, WebSocketDisconnect, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse
from pydantic import BaseModel, Field

from trading_system.agents.ml_quant import MLTrainingPipeline
from trading_system.api.preview_ui import PREVIEW_HTML
from trading_system.api.state import AppState
from trading_system.backtest.engine import BacktestEngine
from trading_system.backtest.strategy_comparison import compare_ai_strategies
from trading_system.backtest.validation import (
    run_block_bootstrap_monte_carlo,
    run_stress_tests,
    run_walk_forward_backtest,
)
from trading_system.config import Settings
from trading_system.domain.enums import AlertSeverity, ExecutionMode, Regime, SignalDirection, TradingMode
from trading_system.domain.models import AgentVote, Candle, TradeSignal
from trading_system.logging_setup import configure_logging, set_correlation_id
from trading_system.review.tax_export import export_trades_signed
from trading_system.risk.portfolio_monitor import build_ai_performance_report, build_portfolio_monitor
from trading_system.security.auth import totp_provisioning_uri, verify_password, verify_totp
from trading_system.security.backup_manager import BackupManager

configure_logging()


# --- Request Schemas ---


class LoginRequest(BaseModel):
    username: str
    password: str
    totp_code: str


class RefreshRequest(BaseModel):
    refresh_token: str


class ModeSwitchRequest(BaseModel):
    trading_mode: TradingMode | None = None
    execution_mode: ExecutionMode | None = None
    totp_code: str | None = None
    api_key_permissions_verified: bool = False


class ApprovalActionRequest(BaseModel):
    note: str = ""


class ConfigUpdateRequest(BaseModel):
    updates: dict[str, Any]
    reason: str = "Operator config update"
    totp_code: str


class ConfigRollbackRequest(BaseModel):
    target_version: int
    reason: str = "Operator rollback"
    totp_code: str


class KeyRotateRequest(BaseModel):
    role: str = Field(pattern="^(trading|readonly|testnet)$")
    api_key: str = Field(min_length=16)
    api_secret: str = Field(min_length=16)
    totp_code: str


class AgentOverrideRequest(BaseModel):
    suspended: bool | None = None
    boost: float | None = Field(default=None, ge=0.1, le=2.0)


class MLTrainRequest(BaseModel):
    symbol: str = "ETHUSDT"
    version: str = Field(min_length=1, max_length=64)
    candles: list[Candle] | None = None
    n_splits: int = Field(default=5, ge=2, le=10)
    calibration_method: str = Field(default="platt", pattern="^(platt|isotonic)$")
    promote_if_passed: bool = False
    use_paper_synthetic_if_empty: bool = False


class MLModelActionRequest(BaseModel):
    version: str = Field(min_length=1, max_length=64)
    totp_code: str


class NewsIngestRequest(BaseModel):
    source: str = Field(min_length=1, max_length=80)
    title: str = Field(min_length=3, max_length=400)
    url: str = ""
    symbols: list[str] | None = None
    bullish_votes: int = Field(default=0, ge=0)
    bearish_votes: int = Field(default=0, ge=0)


class MacroEventCreateRequest(BaseModel):
    title: str = Field(min_length=2, max_length=120)
    scheduled_at: datetime
    impact: str = Field(default="HIGH", pattern="^(HIGH|MEDIUM)$")
    blackout_before_min: int = Field(default=15, ge=0, le=120)
    blackout_after_min: int = Field(default=15, ge=0, le=120)


class EmergencyRequest(BaseModel):
    symbol: str | None = None
    reason: str = "Emergency action from app"
    totp_code: str


class GoLiveEvidenceRequest(BaseModel):
    updates: dict[str, Any]


class GoLiveUnlockRequest(BaseModel):
    confirmation_phrase: str
    totp_code: str


class BacktestRunRequest(BaseModel):
    symbol: str = "ETHUSDT"
    bars: int = Field(default=150, ge=50, le=2000)
    initial_equity: float = Field(default=10_000.0, gt=0)


class WalkForwardBacktestRequest(BaseModel):
    symbol: str = "ETHUSDT"
    bars: int = Field(default=300, ge=180, le=2000)
    n_folds: int = Field(default=3, ge=2, le=6)
    initial_equity: float = Field(default=10_000.0, gt=0)


class BackupRequest(BaseModel):
    label: str = "manual"
    totp_code: str


class AutoTradingStartRequest(BaseModel):
    totp_code: str | None = None


def create_app(settings: Settings | None = None, http_client=None) -> FastAPI:
    state = AppState(settings=settings, http_client=http_client)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        await state.repo.init()
        await state.repo.restore_runtime_state(
            config_manager=state.config_manager,
            audit_log=state.audit_log,
            closed_trades=state.engine.closed_trades,
        )

        stop_bg = asyncio.Event()

        async def _approval_sweep_bg() -> None:
            while not stop_bg.is_set():
                state.engine.approval_queue.sweep_expired()
                try:
                    await asyncio.wait_for(stop_bg.wait(), timeout=5.0)
                except asyncio.TimeoutError:
                    continue

        bg_task = asyncio.create_task(_approval_sweep_bg())
        try:
            yield
        finally:
            stop_bg.set()
            bg_task.cancel()
            await asyncio.gather(bg_task, return_exceptions=True)
            if state.autonomous.is_running:
                await state.autonomous.stop()
            await state.repo.flush_runtime_state(
                config_manager=state.config_manager,
                audit_log=state.audit_log,
                closed_trades=state.engine.closed_trades,
            )
            await state.repo.close()

    app = FastAPI(
        title="AI USD-M Futures Trading System API",
        version="1.0.0",
        description="Production 24/7 AI Futures Trading Backend (Paper, Testnet, Go-Live Gated Live).",
        lifespan=lifespan,
    )
    app.state.ctx = state

    origins = [o.strip() for o in state.settings.allowed_origins.split(",") if o.strip()]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.middleware("http")
    async def security_and_rate_limit_middleware(request: Request, call_next):
        set_correlation_id(request.headers.get("X-Correlation-ID"))

        # Enforce HTTPS when configured (reverse proxy sets X-Forwarded-Proto)
        if state.settings.require_https:
            proto = request.headers.get("x-forwarded-proto", request.url.scheme)
            if proto != "https" and request.url.path not in ("/health", "/metrics"):
                return PlainTextResponse("HTTPS required", status_code=403)

        client_ip = request.client.host if request.client else "unknown"
        if not state.rate_limiter.allow(client_ip):
            return PlainTextResponse("Rate limit exceeded", status_code=429)

        response: Response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        if state.settings.require_https:
            response.headers["X-Frame-Options"] = "DENY"
            response.headers["Strict-Transport-Security"] = "max-age=63072000; includeSubDomains"
        return response

    # --- Auth Dependencies ---

    def get_current_user(
        authorization: str | None = Header(default=None),
        x_session_token: str | None = Header(default=None),
    ) -> str:
        raw_token: str | None = None
        if x_session_token and x_session_token.strip():
            raw_token = x_session_token.strip()
        elif authorization and authorization.lower().startswith("bearer "):
            raw_token = authorization.split(" ", 1)[1].strip()
        if not raw_token:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Missing bearer token")
        try:
            payload = state.token_manager.verify_access_token(raw_token)
            return str(payload["sub"])
        except jwt.InvalidTokenError as exc:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc

    def require_2fa(totp_code: str | None) -> None:
        if not totp_code or not verify_totp(state.admin_totp_secret, totp_code):
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid or missing 2FA TOTP code")

    # --- Preview Console, Health & Metrics ---

    @app.get("/", response_class=HTMLResponse)
    async def root_console() -> HTMLResponse:
        return HTMLResponse(content=PREVIEW_HTML)

    @app.get("/api/v1/demo/preview-totp")
    async def demo_preview_totp() -> dict[str, str]:
        """Dev/Paper preview convenience endpoint. Strictly disabled when REQUIRE_HTTPS=true or mode != PAPER."""
        if state.settings.require_https or state.engine.account.mode != TradingMode.PAPER:
            raise HTTPException(status_code=403, detail="Preview TOTP helper disabled outside dev PAPER mode")
        import pyotp

        return {"totp_code": pyotp.TOTP(state.admin_totp_secret).now()}

    @app.post("/api/v1/demo/simulate-signal")
    async def demo_simulate_signal(user: str = Depends(get_current_user)) -> dict[str, Any]:
        """Enqueue a realistic Paper-mode signal into MANUAL_APPROVAL queue for operator testing."""
        if state.engine.account.mode != TradingMode.PAPER:
            raise HTTPException(status_code=403, detail="Simulated signals are only allowed in PAPER mode")
        import uuid
        from decimal import Decimal

        cfg = state.config_manager.current
        sym = "ETHUSDT" if "ETHUSDT" in cfg.symbol_allowlist else cfg.symbol_allowlist[0]
        entry = 3000.0 if sym == "ETHUSDT" else (65000.0 if sym == "BTCUSDT" else 150.0)
        atr = entry * 0.01
        sig = TradeSignal(
            signal_id=f"paper_{uuid.uuid4().hex[:10]}",
            symbol=sym,
            direction=SignalDirection.LONG,
            entry_price=entry,
            stop_loss=round(entry - cfg.atr_stop_multiplier * atr, 2),
            take_profit=round(entry + cfg.atr_stop_multiplier * atr * 2.5, 2),
            atr=atr,
            confidence=0.81,
            expected_edge_bps=46.0,
            estimated_cost_bps=11.0,
            regime=Regime.TRENDING,
            agent_votes=[
                AgentVote(agent_name="trend", direction=SignalDirection.LONG, confidence=0.84, calibrated_confidence=0.82, reason="1h/15m bullish EMA alignment (ADX=31)"),
                AgentVote(agent_name="scalping", direction=SignalDirection.LONG, confidence=0.79, calibrated_confidence=0.78, reason="Positive order-book imbalance & aggTrade buy flow"),
                AgentVote(agent_name="mean_reversion", direction=SignalDirection.NEUTRAL, confidence=0.30, calibrated_confidence=0.0, reason="Funding neutral"),
            ],
        )
        risk_dec = state.engine.risk_manager.evaluate_entry(
            sig, state.engine.account, state.engine.positions, cfg
        )
        qty = risk_dec.quantity if risk_dec.approved else Decimal("0.010")
        risk_usdt = risk_dec.risk_usdt if risk_dec.approved else 5.0
        notional = risk_dec.notional_usdt if risk_dec.approved else float(qty) * entry
        pending = state.engine.approval_queue.enqueue(
            signal=sig,
            proposed_qty=qty,
            risk_usdt=risk_usdt,
            notional_usdt=notional,
            leverage=cfg.leverage_cap,
            timeout_seconds=cfg.approval_timeout_seconds,
        )
        await state.ws_hub.broadcast("approval_pending", pending.model_dump(mode="json"))
        return pending.model_dump(mode="json")

    @app.get("/health")
    async def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "mode": state.engine.account.mode.value,
            "execution_mode": state.engine.account.execution_mode.value,
            "ws_connections": state.ws_hub.connection_count,
        }

    @app.get("/metrics")
    async def metrics() -> Response:
        return Response(content=state.engine.metrics.render_prometheus(), media_type="text/plain; version=0.0.4")

    # --- Auth & 2FA ---

    @app.post("/api/v1/auth/login")
    async def login(body: LoginRequest) -> dict[str, Any]:
        if body.username != state.admin_username or not verify_password(body.password, state.admin_password_hash):
            state.audit_log.append(body.username, "LOGIN_FAILED", "auth", {"reason": "bad_credentials"})
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")
        if not verify_totp(state.admin_totp_secret, body.totp_code):
            state.audit_log.append(body.username, "LOGIN_FAILED", "auth", {"reason": "bad_totp"})
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid 2FA code")
        tokens = state.token_manager.issue_token_pair(body.username)
        state.audit_log.append(body.username, "LOGIN_SUCCESS", "auth", {})
        return tokens

    @app.post("/api/v1/auth/refresh")
    async def refresh_token(body: RefreshRequest) -> dict[str, Any]:
        try:
            return state.token_manager.rotate_refresh_token(body.refresh_token)
        except jwt.InvalidTokenError as exc:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=str(exc)) from exc

    @app.get("/api/v1/auth/totp-uri")
    async def get_totp_uri(user: str = Depends(get_current_user)) -> dict[str, str]:
        return {"provisioning_uri": totp_provisioning_uri(state.admin_totp_secret, user)}

    # --- Dashboard & Mode Control ---

    @app.get("/api/v1/dashboard")
    async def dashboard(user: str = Depends(get_current_user)) -> dict[str, Any]:
        snap = state.engine.snapshot()
        snap["auto_trading"] = state.autonomous.status()
        return snap

    @app.get("/api/v1/auto-trading/status")
    async def get_auto_trading_status(user: str = Depends(get_current_user)) -> dict[str, Any]:
        return state.autonomous.status()

    @app.post("/api/v1/auto-trading/start")
    async def start_auto_trading(
        body: AutoTradingStartRequest | None = None,
        user: str = Depends(get_current_user),
    ) -> dict[str, Any]:
        if state.engine.account.mode == TradingMode.LIVE:
            require_2fa(body.totp_code if body else None)
            gate_status = state.engine.golive_gate.status(
                intended_capital_usdt=state.config_manager.current.intended_capital_usdt,
                daily_loss_limit_pct=state.config_manager.current.daily_loss_limit_pct,
            )
            if not gate_status.unlocked:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="LIVE AUTO trading requires Go-Live Gate unlock + 2FA",
                )
        res = await state.autonomous.start(binance_client=state.active_binance_client)
        state.audit_log.append(user, "AUTO_TRADING_STARTED", state.engine.account.mode.value, res)
        await state.ws_hub.broadcast("auto_trading_updated", res)
        return res

    @app.post("/api/v1/auto-trading/stop")
    async def stop_auto_trading(user: str = Depends(get_current_user)) -> dict[str, Any]:
        res = await state.autonomous.stop()
        state.audit_log.append(user, "AUTO_TRADING_STOPPED", state.engine.account.mode.value, res)
        await state.ws_hub.broadcast("auto_trading_updated", res)
        return res

    @app.post("/api/v1/paper/reset")
    async def reset_paper_account(user: str = Depends(get_current_user)) -> dict[str, Any]:
        if state.engine.account.mode != TradingMode.PAPER:
            raise HTTPException(status_code=400, detail="Reset is only allowed in PAPER mode")
        was_running = state.autonomous.is_running
        if was_running:
            await state.autonomous.stop()
        paper_eq = max(1000.0, state.config_manager.current.intended_capital_usdt)
        acct = state.mode_accounts[TradingMode.PAPER]
        acct.equity_usdt = paper_eq
        acct.available_balance_usdt = paper_eq
        acct.used_margin_usdt = 0.0
        acct.margin_ratio = 0.0
        acct.day_start_equity_usdt = paper_eq
        acct.peak_equity_usdt = paper_eq
        acct.daily_pnl_usdt = 0.0
        state.paper_executor.positions.clear()
        state.paper_executor.orders.clear()
        state.paper_executor.closed_trades.clear()
        state.engine.closed_trades.clear()
        state.engine.reviews.clear()
        state.engine.rejection_log.clear()
        state.engine.kill_switch.manual_rearm(actor=user)
        state.engine.monitor._order_timestamps.clear()
        state.autonomous._ticks_processed = 0
        state.autonomous._trades_opened_auto = 0
        state.autonomous._bootstrapped = False
        try:
            from sqlalchemy import delete
            from trading_system.db.models import TradeORM
            async with state.repo.session_factory() as s:
                await s.execute(delete(TradeORM))
                await s.commit()
        except Exception:
            pass
        state.audit_log.append(user, "PAPER_ACCOUNT_RESET", "PAPER", {"equity_usdt": paper_eq})
        return {"status": "reset", "equity_usdt": paper_eq}

    @app.post("/api/v1/mode")
    async def switch_mode(body: ModeSwitchRequest, user: str = Depends(get_current_user)) -> dict[str, Any]:
        cfg = state.config_manager.current
        gate_status = state.engine.golive_gate.status(
            intended_capital_usdt=cfg.intended_capital_usdt,
            daily_loss_limit_pct=cfg.daily_loss_limit_pct,
        )

        if body.trading_mode == TradingMode.LIVE:
            require_2fa(body.totp_code)
            if not gate_status.unlocked:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail={"error": "Go-Live Gate locked", "failed_checks": gate_status.failed_checks},
                )
            if not body.api_key_permissions_verified and not state.engine.golive_gate.evidence.api_key_check_passed:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Binance API key permission check (no withdrawals, IP whitelist) must pass before LIVE",
                )

        target_mode = body.trading_mode or state.engine.account.mode
        if body.execution_mode == ExecutionMode.AUTO and target_mode == TradingMode.LIVE:
            require_2fa(body.totp_code)
            if not gate_status.unlocked:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="LIVE AUTO mode requires Go-Live Gate unlock + explicit 2FA",
                )

        switch_info: dict[str, Any] = {"executor": type(state.engine.executor).__name__}
        if body.trading_mode is not None:
            try:
                switch_info = await state.switch_trading_mode(
                    body.trading_mode,
                    verify_live_permissions=(body.trading_mode == TradingMode.LIVE),
                )
            except PermissionError as exc:
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
            except ValueError as exc:
                raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

        if body.execution_mode is not None:
            state.engine.account.execution_mode = body.execution_mode

        state.audit_log.append(
            user,
            "MODE_SWITCHED",
            "engine",
            {
                "trading_mode": state.engine.account.mode.value,
                "execution_mode": state.engine.account.execution_mode.value,
                "executor": switch_info.get("executor"),
            },
        )
        await state.ws_hub.broadcast("mode_updated", state.engine.snapshot())
        return {
            "trading_mode": state.engine.account.mode.value,
            "execution_mode": state.engine.account.execution_mode.value,
            "executor": switch_info.get("executor"),
            "ramp_cap_active": gate_status.ramp_cap_active if state.engine.account.mode == TradingMode.LIVE else False,
            "effective_live_capital_cap_usdt": (
                gate_status.effective_live_capital_cap_usdt if state.engine.account.mode == TradingMode.LIVE else None
            ),
        }

    # --- Approvals (Section 6) ---

    @app.get("/api/v1/approvals")
    async def list_approvals(user: str = Depends(get_current_user)) -> dict[str, Any]:
        return {
            "pending": [a.model_dump(mode="json") for a in state.engine.approval_queue.list_pending()],
            "history": [a.model_dump(mode="json") for a in state.engine.approval_queue.list_all(50)],
            "override_stats": state.engine.approval_queue.override_stats(state.engine.closed_trades),
        }

    @app.post("/api/v1/approvals/{approval_id}/approve")
    async def approve_signal(approval_id: str, user: str = Depends(get_current_user)) -> dict[str, Any]:
        try:
            res = await state.engine.approve_pending_signal(approval_id, actor=user)
            await state.ws_hub.broadcast("approval_updated", res.model_dump(mode="json"))
            return res.model_dump(mode="json")
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/v1/approvals/{approval_id}/reject")
    async def reject_signal(
        approval_id: str,
        body: ApprovalActionRequest,
        user: str = Depends(get_current_user),
    ) -> dict[str, Any]:
        try:
            res = state.engine.approval_queue.reject(approval_id, actor=user, note=body.note or "User rejected")
            state.audit_log.append(user, "APPROVAL_REJECTED", approval_id, {"note": res.decision_note})
            await state.ws_hub.broadcast("approval_updated", res.model_dump(mode="json"))
            return res.model_dump(mode="json")
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    # --- Trades, Reviews, Weekly Reports, Tax Export ---

    @app.get("/api/v1/trades")
    async def list_trades(user: str = Depends(get_current_user)) -> dict[str, Any]:
        return {
            "trades": [t.model_dump(mode="json") for t in state.engine.closed_trades[-200:]],
            "reviews": {k: v.model_dump(mode="json") for k, v in state.engine.reviews.items()},
        }

    @app.get("/api/v1/reports/weekly")
    async def weekly_report(period_days: int = 7, user: str = Depends(get_current_user)) -> dict[str, Any]:
        report = state.engine.generate_weekly_report(period_days=max(1, min(90, period_days)))
        return report.model_dump(mode="json")

    @app.post("/api/v1/trades/export")
    async def export_trades(fmt: str = "csv", user: str = Depends(get_current_user)) -> dict[str, Any]:
        export_dir = Path("./exports")
        try:
            meta = export_trades_signed(state.engine.closed_trades, export_dir, fmt=fmt)
            state.audit_log.append(user, "TRADES_EXPORTED", meta["file_path"], {"sha256": meta["sha256"], "fmt": fmt})
            return meta
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    # --- AI Agents & Market Microstructure ---

    @app.get("/api/v1/agents")
    async def list_agents(user: str = Depends(get_current_user)) -> dict[str, Any]:
        agents_out = {}
        for name, h in state.engine.meta_controller.health.items():
            agents_out[name] = {
                "name": name,
                "active": h.is_active,
                "base_weight": h.base_weight,
                "operator_boost": h.operator_boost,
                "effective_weight": h.effective_weight,
                "rolling_win_rate": round(h.rolling_win_rate, 4),
                "rolling_pnl": round(h.rolling_pnl, 4),
                "suspended_by_breaker": h.suspended_by_breaker,
                "suspended_by_operator": h.suspended_by_operator,
                "suspension_reason": h.suspension_reason,
            }
        return {"agents": agents_out, "shadow": state.engine.model_registry.shadow_summary()}

    @app.post("/api/v1/agents/{agent_name}/override")
    async def override_agent(
        agent_name: str,
        body: AgentOverrideRequest,
        user: str = Depends(get_current_user),
    ) -> dict[str, Any]:
        if agent_name not in state.engine.meta_controller.health:
            raise HTTPException(status_code=404, detail=f"Unknown agent {agent_name}")
        h = state.engine.meta_controller.set_operator_override(
            agent_name, suspended=body.suspended, boost=body.boost
        )
        state.audit_log.append(
            user,
            "AGENT_OVERRIDE",
            agent_name,
            {"suspended": body.suspended, "boost": body.boost},
        )
        return {"agent": agent_name, "active": h.is_active, "effective_weight": h.effective_weight}

    # --- ML Quant Model Governance (Purged Walk-Forward HistGBDT + Champion/Challenger) ---

    @app.get("/api/v1/ml/status")
    async def ml_status(user: str = Depends(get_current_user)) -> dict[str, Any]:
        ml_agent = state.engine.meta_controller.ml_agent
        champ = ml_agent.champion
        chall = ml_agent.challenger
        health = state.engine.meta_controller.health["ml_quant"]
        return {
            "agent": "ml_quant",
            "active": health.is_active,
            "effective_weight": health.effective_weight,
            "model_changed_since_gate": state.engine.model_registry.model_changed_since_gate,
            "champion": (
                {
                    "version": champ.version,
                    "symbol": champ.symbol,
                    "sha256": champ.artifact_sha256,
                    "metrics": champ.metrics.to_dict(),
                    "created_at": champ.created_at,
                }
                if champ
                else None
            ),
            "challenger": (
                {
                    "version": chall.version,
                    "symbol": chall.symbol,
                    "sha256": chall.artifact_sha256,
                    "metrics": chall.metrics.to_dict(),
                    "created_at": chall.created_at,
                }
                if chall
                else None
            ),
            "shadow": state.engine.model_registry.shadow_summary(),
        }

    @app.post("/api/v1/ml/train")
    async def ml_train(body: MLTrainRequest, user: str = Depends(get_current_user)) -> dict[str, Any]:
        if state.engine.account.mode == TradingMode.LIVE:
            raise HTTPException(status_code=403, detail="ML training is blocked while in LIVE mode")

        candles = body.candles
        if not candles:
            if not body.use_paper_synthetic_if_empty or state.engine.account.mode != TradingMode.PAPER:
                raise HTTPException(status_code=400, detail="Provide at least 100 closed candles for ML training")
            # Generate realistic multi-regime synthetic candles for PAPER testing only
            candles = []
            px = 3000.0
            base_ts = 1_700_000_000_000
            for i in range(260):
                wave = math.sin(i / 14.0) * 0.008 + (0.0018 if (i // 45) % 2 == 0 else -0.0016)
                open_px = px
                close_px = max(50.0, px * (1.0 + wave))
                high_px = max(open_px, close_px) * 1.0035
                low_px = min(open_px, close_px) * 0.9965
                candles.append(
                    Candle(
                        symbol=body.symbol.upper(),
                        interval="5m",
                        open_time=base_ts + i * 300_000,
                        close_time=base_ts + (i + 1) * 300_000,
                        open=round(open_px, 4),
                        high=round(high_px, 4),
                        low=round(low_px, 4),
                        close=round(close_px, 4),
                        volume=round(1200.0 + abs(wave) * 100_000.0, 2),
                        is_closed=True,
                    )
                )
                px = close_px

        pipeline = MLTrainingPipeline(
            n_splits=body.n_splits,
            calibration_method=body.calibration_method,
        )
        try:
            bundle = pipeline.train_from_candles(
                symbol=body.symbol.upper(),
                candles=candles,
                version=body.version,
                registry=state.engine.model_registry,
                promote_if_passed=body.promote_if_passed,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        ml_agent = state.engine.meta_controller.ml_agent
        promoted = bool(body.promote_if_passed and bundle.metrics.passed_quality_gate)
        ml_agent.register_bundle(bundle, as_champion=promoted, as_challenger=not promoted)
        if promoted:
            state.engine.golive_gate.invalidate(f"ML champion promoted: {bundle.version}")

        state.audit_log.append(
            user,
            "ML_MODEL_TRAINED",
            f"ml_quant:{bundle.version}",
            {
                "symbol": bundle.symbol,
                "sha256": bundle.artifact_sha256[:16],
                "promoted": promoted,
                "passed_gate": bundle.metrics.passed_quality_gate,
            },
        )
        return {
            "version": bundle.version,
            "symbol": bundle.symbol,
            "sha256": bundle.artifact_sha256,
            "role": "CHAMPION" if promoted else "CHALLENGER",
            "metrics": bundle.metrics.to_dict(),
        }

    @app.post("/api/v1/ml/promote")
    async def ml_promote(body: MLModelActionRequest, user: str = Depends(get_current_user)) -> dict[str, Any]:
        require_2fa(body.totp_code)
        ml_agent = state.engine.meta_controller.ml_agent
        bundle = ml_agent.get_bundle(body.version)
        if bundle is None:
            raise HTTPException(status_code=404, detail=f"ML model version {body.version} not found")
        mv = state.engine.model_registry.promote("ml_quant", body.version)
        ml_agent.load_champion(bundle)
        state.engine.golive_gate.invalidate(f"ML model promoted to champion: {body.version}")
        if state.engine.account.mode == TradingMode.LIVE:
            state.switch_trading_mode(TradingMode.TESTNET, actor=user)
        state.audit_log.append(user, "ML_MODEL_PROMOTED", mv.model_id, {"sha256": mv.artifact_sha256[:16]})
        return {"model_id": mv.model_id, "role": mv.role, "sha256": mv.artifact_sha256}

    @app.post("/api/v1/ml/rollback")
    async def ml_rollback(body: MLModelActionRequest, user: str = Depends(get_current_user)) -> dict[str, Any]:
        require_2fa(body.totp_code)
        ml_agent = state.engine.meta_controller.ml_agent
        bundle = ml_agent.get_bundle(body.version)
        if bundle is None:
            raise HTTPException(status_code=404, detail=f"ML model version {body.version} not found")
        mv = state.engine.model_registry.rollback("ml_quant", body.version)
        ml_agent.load_champion(bundle)
        state.engine.golive_gate.invalidate(f"ML model rolled back to: {body.version}")
        state.audit_log.append(user, "ML_MODEL_ROLLBACK", mv.model_id, {"sha256": mv.artifact_sha256[:16]})
        return {"model_id": mv.model_id, "role": mv.role, "sha256": mv.artifact_sha256}

    # --- Market News, Sentiment & Macro Event Shield ---

    @app.get("/api/v1/news")
    async def get_news_overview(
        symbol: str | None = None,
        user: str = Depends(get_current_user),
    ) -> dict[str, Any]:
        agg = state.engine.meta_controller.news_agent.aggregator
        now = datetime.now(timezone.utc)
        symbols = [symbol.upper()] if symbol else list(state.config_manager.current.symbol_allowlist)
        snapshots = {sym: agg.snapshot_for_symbol(sym, now=now).to_dict() for sym in symbols}
        active_blackout = agg.active_macro_blackout(now)
        return {
            "agent": "news_sentiment",
            "active_macro_blackout": active_blackout.to_dict() if active_blackout else None,
            "macro_events": [ev.to_dict() for ev in agg.list_macro_events()],
            "snapshots": snapshots,
            "recent_items": [it.to_dict() for it in agg.recent_items(symbol=symbol, limit=30)],
            "last_poll_at": agg.last_poll_at.isoformat() if agg.last_poll_at else None,
            "last_poll_error": agg.last_poll_error,
        }

    @app.post("/api/v1/news/ingest")
    async def ingest_news_item(
        body: NewsIngestRequest,
        user: str = Depends(get_current_user),
    ) -> dict[str, Any]:
        agg = state.engine.meta_controller.news_agent.aggregator
        item = agg.ingest_headline(
            source=body.source,
            title=body.title,
            url=body.url,
            symbols=body.symbols,
            bullish_votes=body.bullish_votes,
            bearish_votes=body.bearish_votes,
        )
        state.audit_log.append(
            user,
            "NEWS_INGESTED",
            item.item_id,
            {"source": item.source, "symbols": item.symbols, "critical": item.is_critical_risk},
        )
        if item.is_critical_risk:
            await state.ws_hub.broadcast("news_critical_alert", item.to_dict())
        return item.to_dict()

    @app.post("/api/v1/news/macro-events")
    async def add_macro_event(
        body: MacroEventCreateRequest,
        user: str = Depends(get_current_user),
    ) -> dict[str, Any]:
        agg = state.engine.meta_controller.news_agent.aggregator
        ev = agg.add_macro_event(
            title=body.title,
            scheduled_at=body.scheduled_at,
            impact=body.impact,
            blackout_before_min=body.blackout_before_min,
            blackout_after_min=body.blackout_after_min,
        )
        state.audit_log.append(
            user,
            "MACRO_EVENT_SCHEDULED",
            ev.event_id,
            {"title": ev.title, "impact": ev.impact, "scheduled_at": ev.scheduled_at.isoformat()},
        )
        return ev.to_dict()

    @app.post("/api/v1/news/poll")
    async def poll_news_feeds(user: str = Depends(get_current_user)) -> dict[str, Any]:
        agg = state.engine.meta_controller.news_agent.aggregator
        result = await agg.poll_external_feeds(http_client=state._http_client)
        state.audit_log.append(user, "NEWS_POLL_TRIGGERED", "feeds", {"fetched": result["fetched"]})
        return result

    @app.get("/api/v1/market")
    async def market_microstructure(user: str = Depends(get_current_user)) -> dict[str, Any]:
        return {
            sym: {
                "close": f.close,
                "atr": f.atr,
                "rsi": f.rsi,
                "adx": f.adx,
                "ema_trend_slope": f.ema_trend_slope,
                "return_1": f.return_1,
                "order_book_imbalance": f.order_book_imbalance,
                "agg_trade_imbalance": f.agg_trade_imbalance,
                "vpin": f.vpin,
                "spread_bps": f.spread_bps,
                "funding_rate": f.funding_rate,
                "funding_zscore": f.funding_zscore,
                "oi_delta_pct": f.oi_delta_pct,
                "long_short_ratio": f.long_short_ratio,
                "basis_bps": f.basis_bps,
            }
            for sym, f in state.engine.latest_features.items()
        }

    # --- Audited Config & Key Rotation ---

    @app.get("/api/v1/config")
    async def get_config(user: str = Depends(get_current_user)) -> dict[str, Any]:
        return {
            "version": state.config_manager.version,
            "current": state.config_manager.current.model_dump(mode="json"),
            "history": [r.model_dump(mode="json") for r in state.config_manager.history[-25:]],
        }

    @app.post("/api/v1/config")
    async def update_config(body: ConfigUpdateRequest, user: str = Depends(get_current_user)) -> dict[str, Any]:
        require_2fa(body.totp_code)
        try:
            rev = state.config_manager.update(
                body.updates,
                changed_by=user,
                reason=body.reason,
                trading_mode=state.engine.account.mode,
            )
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        if rev.is_major_change:
            state.engine.golive_gate.invalidate(f"Major config change v{rev.version}: {body.reason}")
            if state.engine.account.mode == TradingMode.LIVE:
                state.engine.account.mode = TradingMode.TESTNET

        state.audit_log.append(user, "CONFIG_UPDATED", f"v{rev.version}", {"updates": body.updates, "major": rev.is_major_change})
        await state.ws_hub.broadcast("config_updated", rev.model_dump(mode="json"))
        return rev.model_dump(mode="json")

    @app.post("/api/v1/config/rollback")
    async def rollback_config(body: ConfigRollbackRequest, user: str = Depends(get_current_user)) -> dict[str, Any]:
        require_2fa(body.totp_code)
        try:
            rev = state.config_manager.rollback(body.target_version, changed_by=user, reason=body.reason)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        state.engine.golive_gate.invalidate(f"Config rollback to v{body.target_version}")
        state.audit_log.append(user, "CONFIG_ROLLBACK", f"v{rev.version}", {"target": body.target_version})
        return rev.model_dump(mode="json")

    @app.post("/api/v1/keys/rotate")
    async def rotate_keys(body: KeyRotateRequest, user: str = Depends(get_current_user)) -> dict[str, str]:
        require_2fa(body.totp_code)
        return state.store_encrypted_key(body.role, body.api_key, body.api_secret, actor=user)

    # --- Backtest Runner ---

    @app.post("/api/v1/backtest/run")
    async def run_backtest(body: BacktestRunRequest, user: str = Depends(get_current_user)) -> dict[str, Any]:
        sym = body.symbol.upper()
        t0 = 1_750_000_000_000
        step_ms = 3_600_000
        price = 3000.0 if sym == "ETHUSDT" else (65000.0 if sym == "BTCUSDT" else 150.0)
        candles: list[Candle] = []
        for i in range(body.bars):
            drift = (price * 0.002) * math.sin(i / 10.0) + (price * 0.0005)
            o = price
            c = max(1.0, o + drift)
            candles.append(
                Candle(
                    symbol=sym,
                    interval="1h",
                    open_time=t0 + i * step_ms,
                    close_time=t0 + (i + 1) * step_ms - 1,
                    open=o,
                    high=max(o, c) * 1.004,
                    low=min(o, c) * 0.996,
                    close=c,
                    volume=1000.0,
                    is_closed=True,
                )
            )
            price = c

        cfg = state.config_manager.current
        bt = BacktestEngine(exchange_info=state.exchange_info, config=cfg)

        def producer(feat, _c):
            return state.engine.meta_controller.evaluate(feat, cfg).signal

        res = await bt.run(sym, candles, producer, initial_equity=body.initial_equity)
        return {
            "symbol": sym,
            "bars": body.bars,
            "initial_equity": res.initial_equity,
            "final_equity": res.final_equity,
            "total_return_pct": res.total_return_pct,
            "sharpe_ratio": res.sharpe_ratio,
            "profit_factor": res.profit_factor,
            "max_drawdown_pct": res.max_drawdown_pct,
            "win_rate": res.win_rate,
            "total_trades": res.total_trades,
            "total_fees_usdt": res.total_fees_usdt,
            "total_funding_usdt": res.total_funding_usdt,
        }

    @app.post("/api/v1/backtest/walk-forward")
    async def run_walk_forward_endpoint(
        body: WalkForwardBacktestRequest,
        user: str = Depends(get_current_user),
    ) -> dict[str, Any]:
        sym = body.symbol.upper()
        t0 = 1_750_000_000_000
        step_ms = 3_600_000
        price = 3000.0 if sym == "ETHUSDT" else (65000.0 if sym == "BTCUSDT" else 150.0)
        candles: list[Candle] = []
        for i in range(body.bars):
            cycle = (i // 30) % 3
            drift_pct = (0.004 if cycle == 0 else (-0.004 if cycle == 1 else 0.0005)) + 0.0012 * math.sin(i / 4.0)
            o = price
            c = max(1.0, o * (1.0 + drift_pct))
            candles.append(
                Candle(
                    symbol=sym,
                    interval="1h",
                    open_time=t0 + i * step_ms,
                    close_time=t0 + (i + 1) * step_ms - 1,
                    open=round(o, 4),
                    high=round(max(o, c) * 1.0035, 4),
                    low=round(min(o, c) * 0.9965, 4),
                    close=round(c, 4),
                    volume=1200.0,
                    is_closed=True,
                )
            )
            price = c

        cfg = state.config_manager.current
        bt = BacktestEngine(exchange_info=state.exchange_info, config=cfg)
        summary = await run_walk_forward_backtest(
            bt,
            sym,
            candles,
            cfg,
            n_folds=body.n_folds,
            initial_equity=body.initial_equity,
        )
        return summary.to_dict()

    @app.get("/api/v1/ai/performance")
    async def get_ai_performance(user: str = Depends(get_current_user)) -> dict[str, Any]:
        return build_ai_performance_report(state.engine.meta_controller, state.engine.model_registry)

    @app.get("/api/v1/risk/portfolio-monitor")
    async def get_portfolio_monitor(user: str = Depends(get_current_user)) -> dict[str, Any]:
        mon = build_portfolio_monitor(
            state.engine.account,
            state.engine.positions,
            state.engine.candle_buffers,
            state.config_manager.current.symbol_allowlist,
        )
        return mon.to_dict()

    @app.post("/api/v1/backtest/compare-strategies")
    async def run_strategy_comparison(body: BacktestRunRequest, user: str = Depends(get_current_user)) -> dict[str, Any]:
        sym = body.symbol.upper()
        t0 = 1_750_000_000_000
        step_ms = 3_600_000
        price = 3000.0 if sym == "ETHUSDT" else (65000.0 if sym == "BTCUSDT" else 150.0)
        candles: list[Candle] = []
        for i in range(body.bars):
            drift = (price * 0.0025) * math.sin(i / 10.0) + (price * 0.0005)
            o = price
            c = max(1.0, o + drift)
            candles.append(
                Candle(
                    symbol=sym,
                    interval="1h",
                    open_time=t0 + i * step_ms,
                    close_time=t0 + (i + 1) * step_ms - 1,
                    open=round(o, 4),
                    high=round(max(o, c) * 1.004, 4),
                    low=round(min(o, c) * 0.996, 4),
                    close=round(c, 4),
                    volume=1200.0,
                    is_closed=True,
                )
            )
            price = c

        cfg = state.config_manager.current
        bt = BacktestEngine(exchange_info=state.exchange_info, config=cfg)
        return await compare_ai_strategies(bt, sym, candles, cfg, initial_equity=body.initial_equity)

    @app.post("/api/v1/backtest/stress-and-monte-carlo")
    async def run_stress_and_monte_carlo(body: BacktestRunRequest, user: str = Depends(get_current_user)) -> dict[str, Any]:
        sym = body.symbol.upper()
        t0 = 1_750_000_000_000
        step_ms = 3_600_000
        price = 3000.0 if sym == "ETHUSDT" else (65000.0 if sym == "BTCUSDT" else 150.0)
        candles: list[Candle] = []
        for i in range(body.bars):
            drift = (price * 0.002) * math.sin(i / 10.0) + (price * 0.0004)
            o = price
            c = max(1.0, o + drift)
            candles.append(
                Candle(
                    symbol=sym,
                    interval="1h",
                    open_time=t0 + i * step_ms,
                    close_time=t0 + (i + 1) * step_ms - 1,
                    open=round(o, 4),
                    high=round(max(o, c) * 1.004, 4),
                    low=round(min(o, c) * 0.996, 4),
                    close=round(c, 4),
                    volume=1100.0,
                    is_closed=True,
                )
            )
            price = c

        cfg = state.config_manager.current
        bt = BacktestEngine(exchange_info=state.exchange_info, config=cfg)

        def producer(feat, _c):
            return state.engine.meta_controller.evaluate(feat, cfg).signal

        base_res = await bt.run(sym, candles, producer, initial_equity=body.initial_equity)
        trade_rets = [t.net_pnl_usdt / max(1.0, body.initial_equity) for t in base_res.trades]
        mc = run_block_bootstrap_monte_carlo(trade_rets, initial_equity=body.initial_equity, iterations=500)
        stresses = await run_stress_tests(bt, sym, candles, producer, initial_equity=body.initial_equity)
        return {
            "symbol": sym,
            "monte_carlo": {
                "iterations": mc.iterations,
                "p5_equity": mc.p5_equity,
                "p50_equity": mc.p50_equity,
                "p95_equity": mc.p95_equity,
                "p5_equity_ratio": mc.p5_equity_ratio,
                "passed": mc.passed,
            },
            "stress_tests": [
                {
                    "name": s.name,
                    "passed": s.passed,
                    "max_drawdown_pct": s.max_drawdown_pct,
                    "final_equity": s.final_equity,
                    "notes": s.notes,
                }
                for s in stresses
            ],
        }

    @app.post("/api/v1/system/backup")
    async def create_verified_backup(body: BackupRequest, user: str = Depends(get_current_user)) -> dict[str, Any]:
        require_2fa(body.totp_code)
        mgr = BackupManager(state.secret_box, backup_dir=state.apk_dir.parent / "backups")
        payload = {
            "config_version": state.config_manager.version,
            "config": state.config_manager.current.model_dump(mode="json"),
            "closed_trades": [t.model_dump(mode="json") for t in state.engine.closed_trades],
            "audit_entries": [e.model_dump(mode="json") for e in state.audit_log.entries()],
            "golive_evidence": state.engine.golive_gate.evidence.model_dump(mode="json"),
        }
        meta = mgr.create_encrypted_backup(payload, label=body.label)
        # Immediate automated restore verification check
        restored = mgr.verify_and_restore_backup(meta["path"], expected_sha256=meta["sha256"])
        verified = restored["config_version"] == payload["config_version"]
        state.audit_log.append(
            user,
            "ENCRYPTED_BACKUP_CREATED",
            meta["filename"],
            {"sha256": meta["sha256"][:16], "restore_verified": verified},
        )
        return {**meta, "restore_verified": verified}

    # --- Logs (Rejections, Alerts, Hash-Chained Audit Log) ---

    @app.get("/api/v1/logs")
    async def get_logs(user: str = Depends(get_current_user)) -> dict[str, Any]:
        valid, msg = state.audit_log.verify_chain()
        return {
            "rejections": [r.model_dump(mode="json") for r in state.engine.rejection_log[-100:]],
            "alerts": [a.model_dump(mode="json") for a in state.engine.alerts.history[-100:]],
            "audit_chain_valid": valid,
            "audit_chain_message": msg,
            "audit_entries": [e.model_dump(mode="json") for e in state.audit_log.list_entries(100)],
        }

    # --- Emergency Panel (2FA Protected) ---

    @app.post("/api/v1/emergency/cancel-all")
    async def emergency_cancel_all(body: EmergencyRequest, user: str = Depends(get_current_user)) -> dict[str, Any]:
        require_2fa(body.totp_code)
        count = await state.engine.executor.cancel_all_orders(body.symbol)
        state.audit_log.append(user, "EMERGENCY_CANCEL_ALL", body.symbol or "ALL", {"canceled": count})
        await state.engine.alerts.send(AlertSeverity.CRITICAL, "EMERGENCY CANCEL ALL", f"Triggered by {user}")
        await state.ws_hub.broadcast("emergency", {"action": "CANCEL_ALL", "count": count})
        return {"action": "CANCEL_ALL", "canceled_orders": count}

    @app.post("/api/v1/emergency/flatten-all")
    async def emergency_flatten_all(body: EmergencyRequest, user: str = Depends(get_current_user)) -> dict[str, Any]:
        require_2fa(body.totp_code)
        closed = await state.engine.executor.flatten_all(reason=body.reason)
        for t in closed:
            await state.engine.on_closed_trade(t)
        state.audit_log.append(user, "EMERGENCY_FLATTEN_ALL", "ALL", {"closed_count": len(closed)})
        await state.engine.alerts.send(AlertSeverity.CRITICAL, "EMERGENCY FLATTEN ALL", f"Closed {len(closed)} positions")
        await state.ws_hub.broadcast("emergency", {"action": "FLATTEN_ALL", "closed": len(closed)})
        return {"action": "FLATTEN_ALL", "closed_positions": len(closed)}

    @app.post("/api/v1/emergency/kill-switch")
    async def emergency_kill_switch(body: EmergencyRequest, user: str = Depends(get_current_user)) -> dict[str, Any]:
        require_2fa(body.totp_code)
        state.engine.kill_switch.trigger_manual(actor=user, reason=body.reason)
        await state.engine.executor.cancel_all_orders()
        state.audit_log.append(user, "EMERGENCY_KILL_SWITCH", "engine", {"reason": body.reason})
        await state.engine.alerts.send(AlertSeverity.CRITICAL, "KILL SWITCH ENGAGED", f"By {user}: {body.reason}")
        await state.ws_hub.broadcast("emergency", {"action": "KILL_SWITCH", "active": True})
        return {"action": "KILL_SWITCH", "active": True}

    @app.post("/api/v1/emergency/rearm")
    async def emergency_rearm(body: EmergencyRequest, user: str = Depends(get_current_user)) -> dict[str, Any]:
        require_2fa(body.totp_code)
        state.engine.kill_switch.manual_rearm(actor=user)
        state.audit_log.append(user, "KILL_SWITCH_REARMED", "engine", {"reason": body.reason})
        await state.ws_hub.broadcast("emergency", {"action": "REARM", "active": False})
        return {"action": "REARM", "active": False}

    # --- Go-Live Gate (Section 9) ---

    @app.get("/api/v1/golive/status")
    async def golive_status(user: str = Depends(get_current_user)) -> dict[str, Any]:
        cfg = state.config_manager.current
        st = state.engine.golive_gate.status(
            intended_capital_usdt=cfg.intended_capital_usdt,
            daily_loss_limit_pct=cfg.daily_loss_limit_pct,
        )
        return st.model_dump(mode="json")

    @app.post("/api/v1/golive/evidence")
    async def golive_update_evidence(body: GoLiveEvidenceRequest, user: str = Depends(get_current_user)) -> dict[str, Any]:
        ev = state.engine.golive_gate.update_evidence(body.updates)
        state.audit_log.append(user, "GOLIVE_EVIDENCE_UPDATED", "golive", body.updates)
        return ev.model_dump(mode="json")

    @app.post("/api/v1/golive/unlock")
    async def golive_unlock(body: GoLiveUnlockRequest, user: str = Depends(get_current_user)) -> dict[str, Any]:
        require_2fa(body.totp_code)
        state.engine.golive_gate.update_evidence({"confirmation_phrase": body.confirmation_phrase})
        cfg = state.config_manager.current
        st = state.engine.golive_gate.attempt_unlock(daily_loss_limit_pct=cfg.daily_loss_limit_pct)
        state.audit_log.append(user, "GOLIVE_UNLOCK_ATTEMPT", "golive", {"unlocked": st.unlocked, "failed": st.failed_checks})
        if not st.unlocked:
            raise HTTPException(status_code=403, detail=st.model_dump(mode="json"))
        return st.model_dump(mode="json")

    # --- Signed APK Distribution & Update Check ---

    @app.get("/api/v1/apk/latest")
    async def apk_latest(user: str = Depends(get_current_user)) -> dict[str, Any]:
        return state.get_apk_manifest()

    @app.get("/api/v1/apk/download/{filename}")
    async def apk_download(filename: str, user: str = Depends(get_current_user)) -> FileResponse:
        safe_name = Path(filename).name
        target = state.apk_dir / safe_name
        if not target.exists() or target.suffix != ".apk":
            raise HTTPException(status_code=404, detail="APK not found")
        return FileResponse(target, media_type="application/vnd.android.package-archive", filename=safe_name)

    # --- Real-Time WebSocket (Snapshot + Delta + Events + 15s Heartbeat + Auto-Resync) ---

    @app.websocket("/ws/stream")
    async def ws_stream(ws: WebSocket, token: str = "") -> None:
        try:
            state.token_manager.verify_access_token(token)
        except Exception:
            await ws.close(code=4401)
            return

        await state.ws_hub.connect(ws, state.engine.snapshot())
        try:
            while True:
                try:
                    raw = await asyncio.wait_for(ws.receive_json(), timeout=state.ws_hub.heartbeat_seconds)
                    if isinstance(raw, dict) and raw.get("type") == "resync":
                        await ws.send_json({"type": "snapshot", "data": state.engine.snapshot()})
                    elif isinstance(raw, dict) and raw.get("type") == "pong":
                        continue
                except asyncio.TimeoutError:
                    await state.ws_hub.send_heartbeat(ws)
        except WebSocketDisconnect:
            await state.ws_hub.disconnect(ws)
        except Exception:
            await state.ws_hub.disconnect(ws)

    return app


app = create_app()
