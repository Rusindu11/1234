"""Hard Risk Manager that AI agents can NEVER override."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from trading_system.binance.filters import ExchangeInfoCache, floor_qty
from trading_system.config import HARD_MAX_LEVERAGE, HARD_MAX_MARGIN_RATIO, HARD_MAX_RISK_PER_TRADE_PCT, RiskAndTradingConfig
from trading_system.domain.enums import RejectionCode, Regime, SignalDirection
from trading_system.domain.models import AccountState, Position, TradeSignal
from trading_system.risk.kill_switch import KillSwitch

# Correlation clusters: BTC-correlated alts share a single risk cluster
DEFAULT_CORRELATION_CLUSTERS: dict[str, str] = {
    "BTCUSDT": "BTC_CLUSTER",
    "ETHUSDT": "BTC_CLUSTER",
    "SOLUSDT": "BTC_CLUSTER",
    "BNBUSDT": "BTC_CLUSTER",
    "AVAXUSDT": "BTC_CLUSTER",
}


@dataclass
class RiskDecision:
    approved: bool
    quantity: Decimal = Decimal("0")
    leverage: int = 1
    risk_usdt: float = 0.0
    notional_usdt: float = 0.0
    estimated_liq_price: float = 0.0
    rejection_code: RejectionCode | None = None
    reason: str = "OK"


@dataclass
class ExitManagementAction:
    action: str  # "PARTIAL_TP1" | "PARTIAL_TP2" | "TRAIL_SL" | "NONE"
    reduce_qty: Decimal = Decimal("0")
    new_stop_loss: float | None = None
    reason: str = ""


class RiskManager:
    """Enforces deterministic hard risk rules, sizing, exposure/cluster caps, liq/margin guards, and partial exits."""

    def __init__(
        self,
        *,
        kill_switch: KillSwitch,
        exchange_info: ExchangeInfoCache,
        correlation_clusters: dict[str, str] | None = None,
    ) -> None:
        self.kill_switch = kill_switch
        self.exchange_info = exchange_info
        self.correlation_clusters = correlation_clusters or dict(DEFAULT_CORRELATION_CLUSTERS)
        self.disabled_symbols: dict[str, str] = {}

    def disable_symbol(self, symbol: str, reason: str) -> None:
        self.disabled_symbols[symbol.upper()] = reason

    def enable_symbol(self, symbol: str) -> None:
        self.disabled_symbols.pop(symbol.upper(), None)

    @staticmethod
    def estimate_isolated_liquidation_price(
        entry_price: float,
        leverage: int,
        side: SignalDirection,
        maintenance_margin_rate: float = 0.005,
    ) -> float:
        """Conservative Binance USD-M isolated-margin liquidation price estimate."""
        imr = 1.0 / max(1, leverage)
        buffer = max(0.005, imr - maintenance_margin_rate)
        if side == SignalDirection.LONG:
            return max(0.0, entry_price * (1.0 - buffer))
        return entry_price * (1.0 + buffer)

    def check_account_circuit_breakers(
        self,
        account: AccountState,
        cfg: RiskAndTradingConfig,
        now: datetime | None = None,
    ) -> tuple[bool, RejectionCode | None, str]:
        """Update kill switch based on daily loss limit and max drawdown."""
        if account.day_start_equity_usdt > 0:
            daily_loss_pct = max(
                0.0,
                (account.day_start_equity_usdt - account.equity_usdt) / account.day_start_equity_usdt * 100.0,
            )
            if daily_loss_pct >= cfg.daily_loss_limit_pct:
                self.kill_switch.trigger_daily_loss(daily_loss_pct, cfg.daily_loss_limit_pct, now=now)
                return False, RejectionCode.DAILY_LOSS_LIMIT, f"Daily loss {daily_loss_pct:.2f}% >= {cfg.daily_loss_limit_pct:.2f}%"

        if account.peak_equity_usdt > 0:
            drawdown_pct = max(
                0.0,
                (account.peak_equity_usdt - account.equity_usdt) / account.peak_equity_usdt * 100.0,
            )
            if drawdown_pct >= cfg.max_drawdown_pct:
                self.kill_switch.trigger_max_drawdown(drawdown_pct, cfg.max_drawdown_pct, now=now)
                return False, RejectionCode.MAX_DRAWDOWN_STOP, f"Drawdown {drawdown_pct:.2f}% >= {cfg.max_drawdown_pct:.2f}%"

        return True, None, "OK"

    def evaluate_entry(
        self,
        signal: TradeSignal,
        account: AccountState,
        open_positions: dict[str, Position],
        cfg: RiskAndTradingConfig,
        *,
        effective_capital_cap_usdt: float | None = None,
        clock_drift_exceeded: bool = False,
        stale_data: bool = False,
        exchange_outage: bool = False,
        now: datetime | None = None,
    ) -> RiskDecision:
        """Evaluate whether a trade signal passes ALL hard risk rules and compute exact position size."""
        ts = now or datetime.now(timezone.utc)
        sym = signal.symbol.upper()

        # 1. Operational guards
        if exchange_outage:
            return RiskDecision(False, rejection_code=RejectionCode.EXCHANGE_OUTAGE, reason="Exchange outage detected")
        if clock_drift_exceeded:
            return RiskDecision(False, rejection_code=RejectionCode.CLOCK_DRIFT_EXCEEDED, reason="Clock drift > 500ms")
        if stale_data:
            return RiskDecision(False, rejection_code=RejectionCode.STALE_MARKET_DATA, reason="Market data is stale")

        # 2. Kill switch & daily/drawdown circuit breakers
        ok_cb, cb_code, cb_reason = self.check_account_circuit_breakers(account, cfg, now=ts)
        if not ok_cb:
            return RiskDecision(False, rejection_code=cb_code, reason=cb_reason)

        ks_blocked, ks_reason = self.kill_switch.is_blocked(now=ts)
        if ks_blocked:
            code = (
                RejectionCode.ENTRIES_PAUSED_RECOVERY
                if self.kill_switch.status(ts).entries_paused_recovery
                else RejectionCode.KILL_SWITCH_ACTIVE
            )
            return RiskDecision(False, rejection_code=code, reason=ks_reason or "Kill switch active")

        # 3. Symbol allowlist & slippage auto-disable
        if sym not in {s.upper() for s in cfg.symbol_allowlist}:
            return RiskDecision(False, rejection_code=RejectionCode.SYMBOL_NOT_ALLOWED, reason=f"{sym} not in allowlist")
        if sym in self.disabled_symbols:
            return RiskDecision(
                False,
                rejection_code=RejectionCode.SYMBOL_DISABLED_SLIPPAGE,
                reason=f"{sym} auto-disabled: {self.disabled_symbols[sym]}",
            )
        if signal.regime == Regime.ILLIQUID:
            return RiskDecision(False, rejection_code=RejectionCode.REGIME_ILLIQUID, reason="Regime is ILLIQUID")

        # 4. Margin ratio guard (> 60% blocks all new entries)
        max_margin_ratio = min(cfg.margin_ratio_block_threshold, HARD_MAX_MARGIN_RATIO)
        if account.margin_ratio > max_margin_ratio:
            return RiskDecision(
                False,
                rejection_code=RejectionCode.MARGIN_RATIO_HIGH,
                reason=f"Margin ratio {account.margin_ratio:.2%} > {max_margin_ratio:.0%}",
            )

        # 5. Existing position rules: scale-in ONLY when in profit, NEVER pyramid against initial direction
        existing = open_positions.get(sym)
        if existing is not None:
            if existing.side != signal.direction:
                return RiskDecision(
                    False,
                    rejection_code=RejectionCode.NO_PYRAMID_AGAINST_TREND,
                    reason=f"Cannot open {signal.direction.value} while {existing.side.value} is open on {sym}",
                )
            if existing.unrealized_pnl <= 0:
                return RiskDecision(
                    False,
                    rejection_code=RejectionCode.SCALE_IN_NOT_IN_PROFIT,
                    reason=f"Scale-in denied: existing {sym} position not in profit (uPnL={existing.unrealized_pnl:.2f})",
                )
        else:
            if len(open_positions) >= cfg.max_open_positions:
                return RiskDecision(
                    False,
                    rejection_code=RejectionCode.MAX_POSITIONS_REACHED,
                    reason=f"Open positions {len(open_positions)} >= limit {cfg.max_open_positions}",
                )

        # 6. Validate stop distance & ATR sizing: Size = risk$ / (k * ATR)
        if signal.entry_price <= 0 or signal.atr <= 0:
            return RiskDecision(False, rejection_code=RejectionCode.INVALID_ORDER_FILTER, reason="Invalid entry price or ATR")

        sl_distance = abs(signal.entry_price - signal.stop_loss)
        if sl_distance <= 0:
            return RiskDecision(False, rejection_code=RejectionCode.INVALID_ORDER_FILTER, reason="Stop-loss distance must be > 0")

        # Verify SL is on the correct side of entry
        if signal.direction == SignalDirection.LONG and signal.stop_loss >= signal.entry_price:
            return RiskDecision(False, rejection_code=RejectionCode.INVALID_ORDER_FILTER, reason="LONG SL must be below entry")
        if signal.direction == SignalDirection.SHORT and signal.stop_loss <= signal.entry_price:
            return RiskDecision(False, rejection_code=RejectionCode.INVALID_ORDER_FILTER, reason="SHORT SL must be above entry")

        effective_equity = account.equity_usdt
        if effective_capital_cap_usdt is not None:
            effective_equity = min(effective_equity, effective_capital_cap_usdt)

        risk_pct = min(cfg.risk_per_trade_pct, HARD_MAX_RISK_PER_TRADE_PCT)
        base_risk_usdt = effective_equity * (risk_pct / 100.0)
        # Apply regime/meta sizing multiplier (capped at <= 1.0 so AI can NEVER size UP beyond hard risk cap)
        safe_multiplier = max(0.1, min(1.0, signal.size_multiplier))
        risk_usdt = base_risk_usdt * safe_multiplier

        atr_stop_dist = max(sl_distance, cfg.atr_stop_multiplier * signal.atr)
        raw_qty = Decimal(str(risk_usdt / atr_stop_dist))

        # Apply exchange step size floor
        try:
            sf = self.exchange_info.get(sym)
        except Exception as exc:
            return RiskDecision(False, rejection_code=RejectionCode.INVALID_ORDER_FILTER, reason=str(exc))

        qty = floor_qty(raw_qty, sf.step_size)
        leverage = min(cfg.leverage_cap, HARD_MAX_LEVERAGE)

        # Cap notional by leverage * available equity
        max_notional_by_lev = effective_equity * leverage
        notional_usdt = float(qty) * signal.entry_price
        if notional_usdt > max_notional_by_lev:
            qty = floor_qty(Decimal(str(max_notional_by_lev / signal.entry_price)), sf.step_size)
            notional_usdt = float(qty) * signal.entry_price

        if qty < sf.min_qty or Decimal(str(notional_usdt)) < sf.min_notional:
            return RiskDecision(
                False,
                rejection_code=RejectionCode.INVALID_ORDER_FILTER,
                reason=f"Sized qty={qty} (notional={notional_usdt:.2f}) below exchange minQty/minNotional",
            )

        # 7. Liquidation guard: reject if liq price is closer than 2x SL distance
        liq_price = self.estimate_isolated_liquidation_price(signal.entry_price, leverage, signal.direction)
        liq_distance = abs(signal.entry_price - liq_price)
        if liq_distance < 2.0 * sl_distance:
            return RiskDecision(
                False,
                estimated_liq_price=liq_price,
                rejection_code=RejectionCode.LIQUIDATION_GUARD,
                reason=f"Liquidation distance ({liq_distance:.2f}) < 2x SL distance ({2.0 * sl_distance:.2f})",
            )

        # 8. Max net exposure check
        signed_existing_net = 0.0
        for p in open_positions.values():
            sign = 1.0 if p.side == SignalDirection.LONG else -1.0
            signed_existing_net += sign * float(p.quantity) * p.mark_price

        new_sign = 1.0 if signal.direction == SignalDirection.LONG else -1.0
        projected_net_exposure_pct = abs(signed_existing_net + new_sign * notional_usdt) / max(1e-9, effective_equity) * 100.0
        if projected_net_exposure_pct > cfg.max_net_exposure_pct:
            return RiskDecision(
                False,
                rejection_code=RejectionCode.MAX_NET_EXPOSURE,
                reason=f"Projected net exposure {projected_net_exposure_pct:.1f}% > {cfg.max_net_exposure_pct:.1f}%",
            )

        # 9. Correlation cluster cap (BTC-correlated alts count together)
        cluster = self.correlation_clusters.get(sym, sym)
        cluster_notional = notional_usdt
        for p_sym, p in open_positions.items():
            if self.correlation_clusters.get(p_sym.upper(), p_sym.upper()) == cluster:
                cluster_notional += float(p.quantity) * p.mark_price
        cluster_pct = cluster_notional / max(1e-9, effective_equity) * 100.0
        if cluster_pct > cfg.correlation_cluster_cap_pct:
            return RiskDecision(
                False,
                rejection_code=RejectionCode.CORRELATION_CLUSTER_CAP,
                reason=f"Cluster {cluster} exposure {cluster_pct:.1f}% > cap {cfg.correlation_cluster_cap_pct:.1f}%",
            )

        actual_risk_usdt = float(qty) * sl_distance
        return RiskDecision(
            approved=True,
            quantity=qty,
            leverage=leverage,
            risk_usdt=actual_risk_usdt,
            notional_usdt=notional_usdt,
            estimated_liq_price=liq_price,
            reason="APPROVED",
        )

    def evaluate_position_management(
        self,
        pos: Position,
        current_price: float,
        current_atr: float,
        cfg: RiskAndTradingConfig,
    ) -> list[ExitManagementAction]:
        """Compute partial exits (33% at +1R, 33% at +2R) and ATR trailing stop for the remainder."""
        actions: list[ExitManagementAction] = []
        r_dist = abs(pos.entry_price - pos.stop_loss)
        if pos.atr_at_entry > 0:
            r_dist = max(r_dist, cfg.atr_stop_multiplier * pos.atr_at_entry)
        if r_dist <= 0:
            return actions

        sf = self.exchange_info.get(pos.symbol)
        move = (
            (current_price - pos.entry_price)
            if pos.side == SignalDirection.LONG
            else (pos.entry_price - current_price)
        )
        r_mult = move / r_dist

        # Early Profit-Lock: once trade reaches +0.25R, lock SL above breakeven (+0.08R) so green trades don't turn red
        if r_mult >= 0.25:
            lock_price = (
                pos.entry_price + 0.08 * r_dist
                if pos.side == SignalDirection.LONG
                else pos.entry_price - 0.08 * r_dist
            )
            should_lock = (
                (pos.side == SignalDirection.LONG and lock_price > pos.stop_loss)
                or (pos.side == SignalDirection.SHORT and lock_price < pos.stop_loss)
            )
            if should_lock:
                actions.append(
                    ExitManagementAction(
                        action="TRAIL_SL",
                        new_stop_loss=lock_price,
                        reason=f"Hit +0.25R: lock profit SL at {lock_price:.4f} (+0.08R)",
                    )
                )

        # Mid-run Profit Trail: once past +0.55R (before +1R), trail behind price to lock extra gains
        if 0.55 <= r_mult < 1.0 and current_atr > 0:
            tight_trail = min(cfg.atr_trail_multiplier, 0.85) * current_atr
            candidate_sl = (
                current_price - tight_trail
                if pos.side == SignalDirection.LONG
                else current_price + tight_trail
            )
            tighter = (
                (pos.side == SignalDirection.LONG and candidate_sl > pos.stop_loss)
                or (pos.side == SignalDirection.SHORT and candidate_sl < pos.stop_loss)
            )
            if tighter:
                actions.append(
                    ExitManagementAction(
                        action="TRAIL_SL",
                        new_stop_loss=candidate_sl,
                        reason=f"Hit +0.55R: tight profit trail SL to {candidate_sl:.4f}",
                    )
                )

        # Partial exit 1: 33% at +1R and move SL to breakeven
        if not pos.partial_tp1_hit and r_mult >= 1.0:
            reduce_qty = floor_qty(pos.initial_quantity * Decimal("0.33"), sf.step_size)
            if reduce_qty >= sf.min_qty and reduce_qty < pos.quantity:
                actions.append(
                    ExitManagementAction(
                        action="PARTIAL_TP1",
                        reduce_qty=reduce_qty,
                        new_stop_loss=pos.entry_price,
                        reason="Hit +1R: take 33% partial profit & move SL to breakeven",
                    )
                )

        # Partial exit 2: 33% at +2R
        if not pos.partial_tp2_hit and r_mult >= 2.0:
            reduce_qty = floor_qty(pos.initial_quantity * Decimal("0.33"), sf.step_size)
            if reduce_qty >= sf.min_qty and reduce_qty < pos.quantity:
                actions.append(
                    ExitManagementAction(
                        action="PARTIAL_TP2",
                        reduce_qty=reduce_qty,
                        reason="Hit +2R: take second 33% partial profit",
                    )
                )

        # Trail remaining position with ATR once past +1R
        if (pos.partial_tp1_hit or r_mult >= 1.0) and current_atr > 0:
            trail_dist = cfg.atr_trail_multiplier * current_atr
            if pos.side == SignalDirection.LONG:
                candidate_sl = current_price - trail_dist
                if candidate_sl > pos.stop_loss:
                    actions.append(
                        ExitManagementAction(
                            action="TRAIL_SL",
                            new_stop_loss=candidate_sl,
                            reason=f"ATR trail SL upward to {candidate_sl:.4f}",
                        )
                    )
            else:
                candidate_sl = current_price + trail_dist
                if candidate_sl < pos.stop_loss:
                    actions.append(
                        ExitManagementAction(
                            action="TRAIL_SL",
                            new_stop_loss=candidate_sl,
                            reason=f"ATR trail SL downward to {candidate_sl:.4f}",
                        )
                    )

        return actions

    def black_swan_playbook(
        self,
        open_positions: dict[str, Position],
        max_slippage_bps: float = 50.0,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        """Trigger black-swan playbook: 30m kill switch + cancel resting entries + verify SLs + reduce exposure."""
        self.kill_switch.trigger_black_swan("Black-swan anomaly playbook activated", minutes=30, now=now)
        reduction_orders = []
        for sym, pos in open_positions.items():
            # Reduce 50% of exposure with reduce-only order under slippage guard
            sf = self.exchange_info.get(sym)
            red_qty = floor_qty(pos.quantity * Decimal("0.5"), sf.step_size)
            if red_qty >= sf.min_qty:
                reduction_orders.append(
                    {
                        "symbol": sym,
                        "side": "SELL" if pos.side == SignalDirection.LONG else "BUY",
                        "quantity": str(red_qty),
                        "reduce_only": True,
                        "max_slippage_bps": max_slippage_bps,
                    }
                )
        return {
            "kill_switch_minutes": 30,
            "cancel_resting_entries": True,
            "verify_all_sls": True,
            "reduction_orders": reduction_orders,
        }
