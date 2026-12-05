"""Unified 24/7 Trading Engine Pipeline with graceful shutdown, approval flow, observability, and review hooks."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable

import httpx

from trading_system.agents.meta_controller import MetaController
from trading_system.agents.registry import ModelRegistry
from trading_system.binance.filters import ExchangeInfoCache
from trading_system.binance.rate_limiter import ClockSyncMonitor
from trading_system.config import ConfigManager, RiskAndTradingConfig
from trading_system.data.features import FeatureSnapshot, build_feature_snapshot
from trading_system.data.validator import MarketDataValidator
from trading_system.domain.enums import (
    AlertSeverity,
    ApprovalStatus,
    ExecutionMode,
    RejectionCode,
    SignalDirection,
    TradingMode,
)
from trading_system.domain.models import (
    AccountState,
    Candle,
    ClosedTrade,
    MarketContext,
    PendingApproval,
    Position,
    RejectionLogEntry,
)
from trading_system.execution.approval_queue import ApprovalQueue
from trading_system.execution.base import BaseExecutor
from trading_system.execution.simulated_executor import SimulatedExecutor
from trading_system.golive.gate import GoLiveGate
from trading_system.logging_setup import get_logger, set_correlation_id
from trading_system.observability.alerts import AlertDispatcher
from trading_system.observability.metrics import SlippageAndDecayMonitor, TradingMetrics
from trading_system.review.post_trade import PostTradeReviewer, TradeReview
from trading_system.review.weekly_report import WeeklyReport, WeeklyReportGenerator
from trading_system.risk.kill_switch import KillSwitch
from trading_system.risk.manager import RiskManager
from trading_system.security.audit import AuditLog

logger = get_logger(__name__)

EventBroadcastFn = Callable[[str, dict[str, Any]], Awaitable[None]]


class TradingEngine:
    """Orchestrates the entire 24/7 trading lifecycle across PAPER, TESTNET, and Go-Live Gated LIVE modes."""

    def __init__(
        self,
        *,
        config_manager: ConfigManager,
        exchange_info: ExchangeInfoCache,
        account: AccountState | None = None,
        executor: BaseExecutor | None = None,
        meta_controller: MetaController | None = None,
        model_registry: ModelRegistry | None = None,
        alert_dispatcher: AlertDispatcher | None = None,
        audit_log: AuditLog | None = None,
        golive_gate: GoLiveGate | None = None,
        metrics: TradingMetrics | None = None,
        broadcast_fn: EventBroadcastFn | None = None,
    ) -> None:
        self.config_manager = config_manager
        self.exchange_info = exchange_info
        cfg = config_manager.current

        self.account = account or AccountState(
            equity_usdt=cfg.intended_capital_usdt * 10.0 if cfg.intended_capital_usdt < 500 else cfg.intended_capital_usdt,
            available_balance_usdt=cfg.intended_capital_usdt * 10.0 if cfg.intended_capital_usdt < 500 else cfg.intended_capital_usdt,
            day_start_equity_usdt=cfg.intended_capital_usdt * 10.0 if cfg.intended_capital_usdt < 500 else cfg.intended_capital_usdt,
            peak_equity_usdt=cfg.intended_capital_usdt * 10.0 if cfg.intended_capital_usdt < 500 else cfg.intended_capital_usdt,
            mode=TradingMode.PAPER,
            execution_mode=cfg.execution_mode,
        )
        self.kill_switch = KillSwitch()
        self.risk_manager = RiskManager(kill_switch=self.kill_switch, exchange_info=exchange_info)
        self.executor: BaseExecutor = executor or SimulatedExecutor(account=self.account, mode=self.account.mode)
        self.meta_controller = meta_controller or MetaController()
        self.model_registry = model_registry or ModelRegistry()
        self.meta_controller.ml_agent.attach_registry(self.model_registry)
        self.approval_queue = ApprovalQueue()
        self.validator = MarketDataValidator()
        self.clock_monitor = ClockSyncMonitor()
        self.reviewer = PostTradeReviewer()
        self.weekly_generator = WeeklyReportGenerator()
        self.alerts = alert_dispatcher or AlertDispatcher()
        self.audit_log = audit_log or AuditLog()
        self.golive_gate = golive_gate or GoLiveGate()
        self.metrics = metrics or TradingMetrics()
        self.monitor = SlippageAndDecayMonitor(p95_slippage_limit_bps=cfg.p95_slippage_disable_bps)
        self.broadcast_fn = broadcast_fn

        self.candle_buffers: dict[tuple[str, str], list[Candle]] = {}
        self.latest_contexts: dict[str, MarketContext] = {}
        self.latest_features: dict[str, FeatureSnapshot] = {}
        self.closed_trades: list[ClosedTrade] = []
        self.reviews: dict[str, TradeReview] = {}
        self.rejection_log: list[RejectionLogEntry] = []

        self._accepting_new_signals = True
        self._in_flight_orders = 0
        self._exchange_outage = False
        self._ws_disconnected = False
        self.max_market_data_age_sec = 120.0

    def is_market_data_stale(self, symbol: str, *, now: datetime | None = None) -> bool:
        """Return True if live market WebSocket is disconnected or MarketContext is older than max_market_data_age_sec."""
        if self._ws_disconnected:
            return True
        ctx = self.latest_contexts.get(symbol.upper())
        if ctx is None:
            return False
        ts = now or datetime.now(timezone.utc)
        ctx_ts = ctx.timestamp if ctx.timestamp.tzinfo else ctx.timestamp.replace(tzinfo=timezone.utc)
        age_sec = (ts - ctx_ts).total_seconds()
        return age_sec > self.max_market_data_age_sec

    async def set_ws_disconnected(self, disconnected: bool, reason: str = "") -> None:
        self._ws_disconnected = disconnected
        if disconnected:
            await self.alerts.send(
                AlertSeverity.WARN,
                "Market WebSocket Disconnected",
                reason or "New entries blocked until stream reconnects and reconciles.",
                dedupe_key="ws_disconnected",
            )

    async def record_clock_drift(self, drift_ms: float) -> None:
        self.clock_monitor.last_drift_ms = abs(int(drift_ms))
        self.metrics.clock_drift_gauge.set(self.clock_monitor.last_drift_ms)
        if self.clock_monitor.is_drift_exceeded:
            await self.alerts.send(
                AlertSeverity.CRITICAL,
                "Clock Drift Exceeded",
                f"Server clock drift {drift_ms:.0f}ms exceeds safety limit ({self.clock_monitor.max_drift_ms}ms); new entries blocked.",
                dedupe_key="clock_drift_exceeded",
            )

    @property
    def positions(self) -> dict[str, Position]:
        return getattr(self.executor, "positions", {})

    def _effective_capital_cap(self) -> float | None:
        cfg = self.config_manager.current
        if self.account.mode == TradingMode.LIVE:
            _, _, cap = self.golive_gate.effective_capital_cap(cfg.intended_capital_usdt)
            return cap
        return None

    async def _emit(self, event_type: str, payload: dict[str, Any]) -> None:
        if self.broadcast_fn is not None:
            await self.broadcast_fn(event_type, payload)

    def _record_rejection(self, entry: RejectionLogEntry) -> None:
        self.rejection_log.append(entry)
        self.metrics.rejections_total.labels(code=entry.code.value).inc()

    async def on_closed_trade(self, trade: ClosedTrade) -> TradeReview:
        self.closed_trades.append(trade)
        review = self.reviewer.review(trade)
        self.reviews[trade.trade_id] = review

        # Feed per-agent rolling circuit breakers
        for v in trade.agent_votes:
            if v.direction == trade.side:
                self.meta_controller.record_agent_outcome(v.agent_name, trade.net_pnl_usdt)

        # Monitor p95 slippage and auto-disable symbol if > 15 bps
        should_disable, p95 = self.monitor.record_slippage(trade.symbol, trade.slippage_bps)
        self.metrics.slippage_hist.labels(symbol=trade.symbol).observe(trade.slippage_bps)
        if should_disable:
            reason = f"Rolling p95 slippage {p95:.1f}bps > {self.monitor.p95_slippage_limit_bps:.1f}bps"
            self.risk_manager.disable_symbol(trade.symbol, reason)
            await self.alerts.send(AlertSeverity.CRITICAL, f"Symbol Auto-Disabled: {trade.symbol}", reason)

        await self._emit("trade_closed", {"trade": trade.model_dump(mode="json"), "review": review.model_dump(mode="json")})
        return review

    async def process_candle(
        self,
        candle: Candle,
        market_context: MarketContext | None = None,
        *,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        """Main pipeline step: validate -> update open positions -> features -> agents/meta -> risk -> approval/execute."""
        set_correlation_id()
        sym = candle.symbol.upper()
        cfg: RiskAndTradingConfig = self.config_manager.current

        # 1. Validate candle
        val = self.validator.ingest_and_check_gap(candle, require_closed=True)
        if not val.valid:
            return {"status": "rejected_candle", "reason": val.reason}

        buf = self.candle_buffers.setdefault((sym, candle.interval), [])
        buf.append(candle)
        if len(buf) > 500:
            del buf[:-500]

        if market_context is not None:
            self.latest_contexts[sym] = market_context

        # 2. Update SimulatedExecutor on candle close
        closed_trade = None
        if isinstance(self.executor, SimulatedExecutor):
            closed_trade = await self.executor.on_candle_update(candle)
            if closed_trade is not None:
                await self.on_closed_trade(closed_trade)

        # Update Prometheus gauges
        self.metrics.equity_gauge.set(self.account.equity_usdt)
        self.metrics.daily_pnl_gauge.set(self.account.daily_pnl_usdt)
        self.metrics.open_positions_gauge.set(len(self.positions))
        self.metrics.kill_switch_gauge.set(1.0 if self.kill_switch.status(now).active else 0.0)
        self.metrics.clock_drift_gauge.set(self.clock_monitor.last_drift_ms)

        if not self._accepting_new_signals or len(buf) < 20:
            return {"status": "buffered", "closed_trade": closed_trade.trade_id if closed_trade else None}

        # 3. Shared feature snapshot
        htf = self.candle_buffers.get((sym, "1h")) or self.candle_buffers.get((sym, "15m"))
        features = build_feature_snapshot(
            symbol=sym,
            ltf_candles=buf[-200:],
            htf_candles=htf[-100:] if htf else None,
            market_context=self.latest_contexts.get(sym),
        )
        self.latest_features[sym] = features
        for name in ("trend", "scalping", "mean_reversion", "pattern_recognition", "ml_quant", "news_sentiment", "regime", "anomaly"):
            self.monitor.record_agent_heartbeat(name)

        # 4. Manage partial exits & ATR trailing stop on existing position
        pos = self.positions.get(sym)
        if pos is not None:
            actions = self.risk_manager.evaluate_position_management(pos, candle.close, features.atr, cfg)
            for act in actions:
                if act.action == "PARTIAL_TP1" and act.reduce_qty > 0:
                    await self.executor.reduce_position(pos, act.reduce_qty, reason=act.reason)
                    pos.partial_tp1_hit = True
                    if act.new_stop_loss is not None:
                        tighter = (
                            (pos.side == SignalDirection.LONG and act.new_stop_loss > pos.stop_loss)
                            or (pos.side == SignalDirection.SHORT and act.new_stop_loss < pos.stop_loss)
                        )
                        if tighter:
                            await self.executor.replace_stop_loss(pos, act.new_stop_loss)
                elif act.action == "PARTIAL_TP2" and act.reduce_qty > 0:
                    await self.executor.reduce_position(pos, act.reduce_qty, reason=act.reason)
                    pos.partial_tp2_hit = True
                elif act.action == "TRAIL_SL" and act.new_stop_loss is not None:
                    tighter = (
                        (pos.side == SignalDirection.LONG and act.new_stop_loss > pos.stop_loss)
                        or (pos.side == SignalDirection.SHORT and act.new_stop_loss < pos.stop_loss)
                    )
                    if tighter:
                        await self.executor.replace_stop_loss(pos, act.new_stop_loss)

        # 5. Meta-Controller voting
        meta_dec = self.meta_controller.evaluate(features, cfg, now=now)
        if meta_dec.black_swan_detected:
            pb = self.risk_manager.black_swan_playbook(self.positions, now=now)
            await self.executor.cancel_all_orders()
            await self.alerts.send(
                AlertSeverity.CRITICAL,
                "BLACK SWAN PLAYBOOK ACTIVATED",
                f"{sym}: {meta_dec.rejection.reason if meta_dec.rejection else 'Anomaly detected'}. Kill switch 30m.",
                dedupe_key=f"black_swan:{sym}",
            )
            if meta_dec.rejection:
                self._record_rejection(meta_dec.rejection)
            return {"status": "black_swan", "playbook": pb}

        # 5b. Active AI Profit-Taking: aggressively book real net profits on peak pullback,
        # reversal, RSI exhaustion, or momentum fade — NEVER let green winners turn red!
        pos = self.positions.get(sym)
        if pos is not None and pos.entry_price > 0:
            fav_move_pct = (
                (candle.close - pos.entry_price) / pos.entry_price
                if pos.side == SignalDirection.LONG
                else (pos.entry_price - candle.close) / pos.entry_price
            )
            est_roundtrip_fee = float(pos.quantity) * candle.close * 0.0010
            net_green = pos.unrealized_pnl > max(0.35, est_roundtrip_fee * 1.5) and fav_move_pct >= 0.0020
            if net_green:
                opp_votes = sum(
                    1
                    for v in meta_dec.votes
                    if v.direction != SignalDirection.NEUTRAL and v.direction != pos.side and v.calibrated_confidence >= 0.55
                )
                same_votes = sum(
                    1
                    for v in meta_dec.votes
                    if v.direction == pos.side and v.calibrated_confidence >= 0.55
                )
                ai_reversed = (
                    (meta_dec.signal is not None and meta_dec.signal.direction != pos.side)
                    or (opp_votes >= 1 and opp_votes > same_votes)
                )
                rsi_exhausted = (
                    (pos.side == SignalDirection.LONG and (features.rsi >= 70.0 or (features.rsi >= 65.0 and fav_move_pct >= 0.0045)))
                    or (pos.side == SignalDirection.SHORT and (features.rsi <= 30.0 or (features.rsi <= 35.0 and fav_move_pct >= 0.0045)))
                )
                momentum_faded = fav_move_pct >= 0.0035 and (
                    (pos.side == SignalDirection.LONG and features.return_1 <= -0.0008)
                    or (pos.side == SignalDirection.SHORT and features.return_1 >= 0.0008)
                )
                peak_pullback = (
                    pos.mfe_usdt >= max(1.25, est_roundtrip_fee * 4.0)
                    and pos.unrealized_pnl <= pos.mfe_usdt * 0.70
                )
                if ai_reversed or rsi_exhausted or momentum_faded or peak_pullback:
                    reason = (
                        "AI_PROFIT_TAKE_REVERSAL"
                        if ai_reversed
                        else (
                            "AI_PROFIT_TAKE_EXHAUSTION"
                            if rsi_exhausted
                            else ("AI_PROFIT_TAKE_TRAIL" if peak_pullback else "AI_PROFIT_TAKE_MOMENTUM")
                        )
                    )
                    pos.mark_price = candle.close
                    profit_trade = await self.executor.close_position(pos, reason=reason)
                    await self.on_closed_trade(profit_trade)
                    return {
                        "status": "ai_profit_taken",
                        "trade_id": profit_trade.trade_id,
                        "net_pnl_usdt": profit_trade.net_pnl_usdt,
                        "reason": reason,
                    }
            # Keep 1 clean active position per symbol in automated pipeline (no runaway scale-in spam every tick)
            return {"status": "position_managed", "position_id": pos.position_id}

        if meta_dec.signal is None:
            if meta_dec.rejection:
                self._record_rejection(meta_dec.rejection)
            return {"status": "no_signal", "rejection": meta_dec.rejection.code.value if meta_dec.rejection else None}

        # 6. Hard Risk Manager evaluation
        risk_dec = self.risk_manager.evaluate_entry(
            meta_dec.signal,
            self.account,
            self.positions,
            cfg,
            effective_capital_cap_usdt=self._effective_capital_cap(),
            clock_drift_exceeded=self.clock_monitor.is_drift_exceeded,
            stale_data=self.is_market_data_stale(sym, now=now),
            exchange_outage=self._exchange_outage,
            now=now,
        )
        if not risk_dec.approved:
            rej = RejectionLogEntry(
                symbol=sym,
                code=risk_dec.rejection_code or RejectionCode.INVALID_ORDER_FILTER,
                reason=risk_dec.reason,
            )
            self._record_rejection(rej)
            return {"status": "risk_rejected", "code": rej.code.value, "reason": rej.reason}

        # 7. Execution Mode routing: MANUAL_APPROVAL (default) vs AUTO (requires Go-Live + 2FA)
        if self.account.execution_mode == ExecutionMode.MANUAL_APPROVAL:
            pending = self.approval_queue.enqueue(
                signal=meta_dec.signal,
                proposed_qty=risk_dec.quantity,
                risk_usdt=risk_dec.risk_usdt,
                notional_usdt=risk_dec.notional_usdt,
                leverage=risk_dec.leverage,
                timeout_seconds=cfg.approval_timeout_seconds,
                now=now,
            )
            await self.alerts.send(
                AlertSeverity.INFO,
                f"Approval Needed: {sym} {meta_dec.signal.direction.value}",
                f"Entry={meta_dec.signal.entry_price:.2f} SL={meta_dec.signal.stop_loss:.2f} "
                f"TP={meta_dec.signal.take_profit:.2f} Risk=${risk_dec.risk_usdt:.2f} Conf={meta_dec.signal.confidence:.0%}",
                dedupe_key=f"approval:{pending.approval_id}",
            )
            await self._emit("approval_pending", pending.model_dump(mode="json"))
            return {"status": "pending_approval", "approval_id": pending.approval_id}

        # AUTO mode execution
        return await self._execute_signal(
            meta_dec.signal,
            risk_dec.quantity,
            risk_dec.leverage,
            manual_approved=False,
        )

    async def approve_pending_signal(self, approval_id: str, actor: str, now: datetime | None = None) -> PendingApproval:
        """Approve a pending signal and RE-RUN ALL RISK CHECKS at execution time before sending orders."""
        item = self.approval_queue.mark_approved(approval_id, actor=actor, now=now)
        cfg = self.config_manager.current
        risk_recheck = self.risk_manager.evaluate_entry(
            item.signal,
            self.account,
            self.positions,
            cfg,
            effective_capital_cap_usdt=self._effective_capital_cap(),
            clock_drift_exceeded=self.clock_monitor.is_drift_exceeded,
            stale_data=self.is_market_data_stale(item.signal.symbol, now=now),
            exchange_outage=self._exchange_outage,
            now=now,
        )
        if not risk_recheck.approved:
            item.status = ApprovalStatus.FAILED_RISK_RECHECK
            item.decision_note = f"Failed execution-time risk recheck: {risk_recheck.reason}"
            self._record_rejection(
                RejectionLogEntry(
                    symbol=item.signal.symbol,
                    code=risk_recheck.rejection_code or RejectionCode.INVALID_ORDER_FILTER,
                    reason=item.decision_note,
                )
            )
            self.audit_log.append(actor, "APPROVAL_RISK_RECHECK_FAILED", approval_id, {"reason": risk_recheck.reason})
            return item

        await self._execute_signal(item.signal, risk_recheck.quantity, risk_recheck.leverage, manual_approved=True)
        item.status = ApprovalStatus.EXECUTED
        self.audit_log.append(actor, "APPROVAL_EXECUTED", approval_id, {"symbol": item.signal.symbol})
        return item

    async def _execute_signal(self, signal, quantity, leverage: int, *, manual_approved: bool | None) -> dict[str, Any]:
        anomaly = self.monitor.record_order_submission()
        if anomaly is not None:
            self.kill_switch.trigger_manual("self_anomaly", anomaly.message)
            await self.alerts.send(AlertSeverity.CRITICAL, "SELF-ANOMALY KILL SWITCH", anomaly.message)
            return {"status": "halted_self_anomaly", "reason": anomaly.message}

        self._in_flight_orders += 1
        try:
            pos, recs = await self.executor.open_position(signal, quantity, leverage, manual_approved=manual_approved)
            for r in recs:
                self.metrics.orders_total.labels(symbol=r.symbol, order_type=r.order_type.value).inc()
            await self._emit("position_opened", pos.model_dump(mode="json"))
            return {"status": "executed", "position_id": pos.position_id, "orders": len(recs)}
        finally:
            self._in_flight_orders -= 1

    async def graceful_shutdown(self, wait_timeout_sec: float = 10.0) -> dict[str, Any]:
        """Stop new signals, wait for in-flight orders to finish, persist state. Do NOT auto-flatten by default."""
        self._accepting_new_signals = False
        elapsed = 0.0
        while self._in_flight_orders > 0 and elapsed < wait_timeout_sec:
            await asyncio.sleep(0.1)
            elapsed += 0.1
        self.audit_log.append(
            "system",
            "GRACEFUL_SHUTDOWN",
            "engine",
            {"open_positions_preserved": len(self.positions), "auto_flattened": False},
        )
        return {
            "accepting_new_signals": False,
            "in_flight_remaining": self._in_flight_orders,
            "open_positions_preserved": len(self.positions),
            "auto_flattened": False,
        }

    async def send_deadman_heartbeat(self, url: str, auth_token: str) -> bool:
        """Send 30s heartbeat to external dead-man's switch monitor."""
        if not url:
            return False
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                resp = await client.post(
                    url,
                    headers={"Authorization": f"Bearer {auth_token}"},
                    json={
                        "mode": self.account.mode.value,
                        "symbols": self.config_manager.current.symbol_allowlist,
                        "open_positions": len(self.positions),
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                    },
                )
                return resp.status_code == 200
        except Exception as exc:
            logger.error("deadman_heartbeat_failed", error=str(exc))
            return False

    def generate_weekly_report(self, period_days: int = 7) -> WeeklyReport:
        return self.weekly_generator.generate(
            self.closed_trades,
            self.rejection_log,
            starting_equity=self.account.peak_equity_usdt or 10_000.0,
            period_days=period_days,
        )

    def snapshot(self) -> dict[str, Any]:
        """Full state snapshot for Dashboard REST and WebSocket initial sync/auto-resync."""
        ks = self.kill_switch.status()
        cfg = self.config_manager.current
        gate = self.golive_gate.status(
            intended_capital_usdt=cfg.intended_capital_usdt,
            daily_loss_limit_pct=cfg.daily_loss_limit_pct,
        )
        return {
            "account": self.account.model_dump(mode="json"),
            "config_version": self.config_manager.version,
            "config": cfg.model_dump(mode="json"),
            "kill_switch": {
                "active": ks.active,
                "reason": ks.reason,
                "requires_manual_rearm": ks.requires_manual_rearm,
                "expires_at": ks.expires_at.isoformat() if ks.expires_at else None,
                "entries_paused_recovery": ks.entries_paused_recovery,
            },
            "positions": [p.model_dump(mode="json") for p in self.positions.values()],
            "pending_approvals": [a.model_dump(mode="json") for a in self.approval_queue.list_pending()],
            "golive_gate": gate.model_dump(mode="json"),
            "disabled_symbols": dict(self.risk_manager.disabled_symbols),
            "clock_drift_ms": self.clock_monitor.last_drift_ms,
        }
