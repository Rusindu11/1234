"""Event-driven Backtest Engine sharing the EXACT live feature -> agent/meta -> risk code path (SimulatedExecutor only)."""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone

import numpy as np

from trading_system.binance.filters import ExchangeInfoCache
from trading_system.config import RiskAndTradingConfig
from trading_system.data.features import FeatureSnapshot, build_feature_snapshot
from trading_system.data.validator import MarketDataValidator
from trading_system.domain.enums import TradingMode
from trading_system.domain.models import AccountState, Candle, ClosedTrade, MarketContext, TradeSignal
from trading_system.execution.simulated_executor import SimulatedExecutor
from trading_system.risk.kill_switch import KillSwitch
from trading_system.risk.manager import RiskManager

SignalProducer = Callable[[FeatureSnapshot, Candle], TradeSignal | None]


@dataclass
class BacktestMetrics:
    initial_equity: float
    final_equity: float
    total_return_pct: float
    sharpe_ratio: float
    profit_factor: float
    max_drawdown_pct: float
    win_rate: float
    total_trades: int
    total_fees_usdt: float
    total_funding_usdt: float
    equity_curve: list[float] = field(default_factory=list)
    trades: list[ClosedTrade] = field(default_factory=list)


def compute_performance_metrics(
    initial_equity: float,
    equity_curve: list[float],
    trades: list[ClosedTrade],
    periods_per_year: float = 365.0 * 24.0,
) -> BacktestMetrics:
    final_equity = equity_curve[-1] if equity_curve else initial_equity
    total_return_pct = ((final_equity - initial_equity) / max(1e-9, initial_equity)) * 100.0

    # Max drawdown from equity curve
    peak = initial_equity
    max_dd = 0.0
    for eq in equity_curve:
        peak = max(peak, eq)
        dd = (peak - eq) / max(1e-9, peak) * 100.0
        max_dd = max(max_dd, dd)

    # Sharpe from step returns
    sharpe = 0.0
    if len(equity_curve) >= 3:
        arr = np.array(equity_curve, dtype=float)
        rets = np.diff(arr) / np.maximum(1e-9, arr[:-1])
        std = float(np.std(rets))
        if std > 1e-12:
            sharpe = float((np.mean(rets) / std) * math.sqrt(periods_per_year))

    wins = [t.net_pnl_usdt for t in trades if t.net_pnl_usdt > 0]
    losses = [abs(t.net_pnl_usdt) for t in trades if t.net_pnl_usdt < 0]
    win_rate = (len(wins) / len(trades)) if trades else 0.0
    gross_win = sum(wins)
    gross_loss = sum(losses)
    profit_factor = (gross_win / gross_loss) if gross_loss > 0 else (gross_win if gross_win > 0 else 0.0)

    return BacktestMetrics(
        initial_equity=initial_equity,
        final_equity=round(final_equity, 4),
        total_return_pct=round(total_return_pct, 4),
        sharpe_ratio=round(sharpe, 4),
        profit_factor=round(profit_factor, 4),
        max_drawdown_pct=round(max_dd, 4),
        win_rate=round(win_rate, 4),
        total_trades=len(trades),
        total_fees_usdt=round(sum(t.fees_usdt for t in trades), 4),
        total_funding_usdt=round(sum(t.funding_usdt for t in trades), 4),
        equity_curve=equity_curve,
        trades=trades,
    )


class BacktestEngine:
    """Runs historical candle replay through the identical Validator -> Features -> SignalProducer -> RiskManager -> SimulatedExecutor."""

    def __init__(
        self,
        *,
        exchange_info: ExchangeInfoCache,
        config: RiskAndTradingConfig,
        maker_fee_rate: float = 0.0002,
        taker_fee_rate: float = 0.0005,
        slippage_bps: float = 2.5,
        funding_rate_8h: float = 0.0001,
    ) -> None:
        self.exchange_info = exchange_info
        self.config = config
        self.maker_fee_rate = maker_fee_rate
        self.taker_fee_rate = taker_fee_rate
        self.slippage_bps = slippage_bps
        self.funding_rate_8h = funding_rate_8h

    async def run(
        self,
        symbol: str,
        candles: list[Candle],
        signal_producer: SignalProducer,
        *,
        initial_equity: float = 10_000.0,
        warmup_bars: int = 30,
        htf_candles: list[Candle] | None = None,
        funding_schedule: dict[int, float] | None = None,
    ) -> BacktestMetrics:
        account = AccountState(
            equity_usdt=initial_equity,
            available_balance_usdt=initial_equity,
            day_start_equity_usdt=initial_equity,
            peak_equity_usdt=initial_equity,
            mode=TradingMode.PAPER,
        )
        kill_switch = KillSwitch()
        risk_mgr = RiskManager(kill_switch=kill_switch, exchange_info=self.exchange_info)
        executor = SimulatedExecutor(
            account=account,
            maker_fee_rate=self.maker_fee_rate,
            taker_fee_rate=self.taker_fee_rate,
            slippage_bps=self.slippage_bps,
            mode=TradingMode.PAPER,
        )
        validator = MarketDataValidator()

        history: list[Candle] = []
        equity_curve: list[float] = [initial_equity]
        current_day: int | None = None

        for idx, candle in enumerate(candles):
            val = validator.ingest_and_check_gap(candle, require_closed=True)
            if not val.valid:
                continue

            ts = datetime.fromtimestamp(candle.close_time / 1000.0, tz=timezone.utc)
            if current_day != ts.day:
                current_day = ts.day
                account.day_start_equity_usdt = account.equity_usdt
                account.daily_pnl_usdt = 0.0

            # 1. Update open positions (SL/TP/liq/MAE/MFE)
            await executor.on_candle_update(candle)

            # 2. Apply 8-hour funding every 8h boundary (or scheduled funding)
            if symbol in executor.positions:
                if funding_schedule and idx in funding_schedule:
                    executor.apply_funding(symbol, funding_schedule[idx])
                elif ts.hour in (0, 8, 16) and ts.minute == 0:
                    executor.apply_funding(symbol, self.funding_rate_8h)

            history.append(candle)
            if len(history) < warmup_bars:
                equity_curve.append(account.equity_usdt)
                continue

            # 3. Compute shared features strictly on closed candles up to idx (NO lookahead)
            htf_slice = (
                [c for c in htf_candles if c.close_time <= candle.close_time]
                if htf_candles
                else None
            )
            mkt_ctx = MarketContext(
                symbol=symbol,
                timestamp=ts,
                mark_price=candle.close,
                funding_rate=(
                    funding_schedule[idx]
                    if funding_schedule and idx in funding_schedule
                    else self.funding_rate_8h
                ),
                spread_bps=1.5,
            )
            features = build_feature_snapshot(
                symbol=symbol,
                ltf_candles=history[-200:],
                htf_candles=htf_slice[-100:] if htf_slice else None,
                market_context=mkt_ctx,
            )

            # 4. Manage partial exits & ATR trailing on open position
            pos = executor.positions.get(symbol)
            if pos is not None:
                actions = risk_mgr.evaluate_position_management(pos, candle.close, features.atr, self.config)
                for act in actions:
                    if act.action == "PARTIAL_TP1" and act.reduce_qty > 0:
                        await executor.reduce_position(pos, act.reduce_qty, reason=act.reason)
                        pos.partial_tp1_hit = True
                        if act.new_stop_loss is not None:
                            await executor.replace_stop_loss(pos, act.new_stop_loss)
                    elif act.action == "PARTIAL_TP2" and act.reduce_qty > 0:
                        await executor.reduce_position(pos, act.reduce_qty, reason=act.reason)
                        pos.partial_tp2_hit = True
                    elif act.action == "TRAIL_SL" and act.new_stop_loss is not None:
                        await executor.replace_stop_loss(pos, act.new_stop_loss)

            # 5. Evaluate new signal if no gap pause
            if val.missing_bars == 0:
                signal = signal_producer(features, candle)
                if signal is not None:
                    decision = risk_mgr.evaluate_entry(
                        signal,
                        account,
                        executor.positions,
                        self.config,
                        now=ts,
                    )
                    if decision.approved:
                        await executor.open_position(signal, decision.quantity, decision.leverage, manual_approved=False)

            # Mark-to-market equity
            unreal = sum(p.unrealized_pnl for p in executor.positions.values())
            equity_curve.append(account.equity_usdt + unreal)

        # Close any remaining open position at last close for clean accounting
        if history:
            for pos in list(executor.positions.values()):
                pos.mark_price = history[-1].close
                await executor.close_position(pos, "END_OF_BACKTEST", exit_price=history[-1].close)
            equity_curve.append(account.equity_usdt)

        return compute_performance_metrics(initial_equity, equity_curve, executor.closed_trades)
