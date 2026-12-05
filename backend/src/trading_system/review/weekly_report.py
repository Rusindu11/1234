"""Weekly & on-demand performance report with parameter review suggestions (NEVER auto-applied)."""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any

import numpy as np
from pydantic import BaseModel, Field

from trading_system.domain.models import ClosedTrade, RejectionLogEntry


class WeeklyReport(BaseModel):
    period_start: datetime
    period_end: datetime
    trade_count: int
    net_pnl_usdt: float
    gross_pnl_usdt: float
    total_fees_usdt: float
    total_funding_usdt: float
    sharpe_ratio: float
    max_drawdown_pct: float
    win_rate: float
    profit_factor: float
    per_agent_performance: dict[str, dict[str, Any]]
    biggest_losing_patterns: list[dict[str, Any]]
    rejection_summary: dict[str, int]
    parameter_review_suggestions: list[str]
    auto_applied: bool = False  # Always False; suggestions are advisory only
    generated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class WeeklyReportGenerator:
    """Produces structured exportable weekly or on-demand reports."""

    def generate(
        self,
        trades: list[ClosedTrade],
        rejections: list[RejectionLogEntry],
        *,
        starting_equity: float = 10_000.0,
        period_days: int = 7,
        now: datetime | None = None,
    ) -> WeeklyReport:
        end = now or datetime.now(timezone.utc)
        start = end - timedelta(days=period_days)
        window_trades = [t for t in trades if start <= t.closed_at <= end]
        window_rejs = [r for r in rejections if start <= r.timestamp <= end]

        net_pnl = sum(t.net_pnl_usdt for t in window_trades)
        gross_pnl = sum(t.gross_pnl_usdt for t in window_trades)
        fees = sum(t.fees_usdt for t in window_trades)
        funding = sum(t.funding_usdt for t in window_trades)

        wins = [t.net_pnl_usdt for t in window_trades if t.net_pnl_usdt > 0]
        losses = [abs(t.net_pnl_usdt) for t in window_trades if t.net_pnl_usdt < 0]
        win_rate = (len(wins) / len(window_trades)) if window_trades else 0.0
        profit_factor = (sum(wins) / sum(losses)) if losses else (sum(wins) if wins else 0.0)

        # Equity curve & Sharpe / Max DD
        eq = starting_equity
        peak = eq
        max_dd = 0.0
        rets: list[float] = []
        for t in sorted(window_trades, key=lambda x: x.closed_at):
            prev = max(1e-9, eq)
            eq += t.net_pnl_usdt
            rets.append((eq - prev) / prev)
            peak = max(peak, eq)
            max_dd = max(max_dd, (peak - eq) / max(1e-9, peak) * 100.0)

        sharpe = 0.0
        if len(rets) >= 2:
            std = float(np.std(rets))
            if std > 1e-12:
                sharpe = float((np.mean(rets) / std) * math.sqrt(len(rets) * (365.0 / max(1, period_days))))

        # Per-agent performance
        agent_stats: dict[str, dict[str, Any]] = defaultdict(lambda: {"trades": 0, "wins": 0, "net_pnl_usdt": 0.0})
        for t in window_trades:
            for v in t.agent_votes:
                if v.agent_name in ("regime", "anomaly") or v.direction != t.side:
                    continue
                st = agent_stats[v.agent_name]
                st["trades"] += 1
                st["net_pnl_usdt"] += t.net_pnl_usdt
                if t.net_pnl_usdt > 0:
                    st["wins"] += 1

        per_agent = {
            name: {
                "trades": st["trades"],
                "win_rate": round(st["wins"] / st["trades"], 4) if st["trades"] else 0.0,
                "net_pnl_usdt": round(st["net_pnl_usdt"], 4),
            }
            for name, st in agent_stats.items()
        }

        # Biggest losing patterns grouped by (symbol, regime, exit_reason)
        pattern_losses: dict[tuple[str, str, str], dict[str, Any]] = defaultdict(lambda: {"count": 0, "loss_usdt": 0.0})
        for t in window_trades:
            if t.net_pnl_usdt < 0:
                key = (t.symbol, t.regime_at_entry.value, t.exit_reason)
                pattern_losses[key]["count"] += 1
                pattern_losses[key]["loss_usdt"] += t.net_pnl_usdt
        losing_patterns = sorted(
            [
                {"symbol": k[0], "regime": k[1], "exit_reason": k[2], "count": v["count"], "loss_usdt": round(v["loss_usdt"], 4)}
                for k, v in pattern_losses.items()
            ],
            key=lambda x: x["loss_usdt"],
        )[:5]

        rej_summary = dict(Counter(r.code.value for r in window_rejs))

        # Advisory parameter review suggestions (NEVER auto-applied)
        suggestions: list[str] = []
        if window_trades:
            avg_slip = float(np.mean([t.slippage_bps for t in window_trades]))
            if avg_slip > 10.0:
                suggestions.append(
                    f"Average slippage ({avg_slip:.1f}bps) is elevated; review POST_ONLY offset or widen cost filter."
                )
        if profit_factor < 1.2 and len(window_trades) >= 10:
            suggestions.append("Profit factor < 1.2: review ATR stop multiplier and VOLATILE consensus threshold.")
        for name, st in per_agent.items():
            if st["trades"] >= 5 and st["win_rate"] < 0.40:
                suggestions.append(f"Agent '{name}' win rate is {st['win_rate']:.0%}: review feature calibration or weight.")
        if rej_summary.get("INSUFFICIENT_EDGE", 0) > 20:
            suggestions.append("High INSUFFICIENT_EDGE rejections: market volatility may be compressed; keep patience.")
        if not suggestions:
            suggestions.append("Metrics within nominal bounds; no parameter adjustments suggested.")

        return WeeklyReport(
            period_start=start,
            period_end=end,
            trade_count=len(window_trades),
            net_pnl_usdt=round(net_pnl, 4),
            gross_pnl_usdt=round(gross_pnl, 4),
            total_fees_usdt=round(fees, 4),
            total_funding_usdt=round(funding, 4),
            sharpe_ratio=round(sharpe, 4),
            max_drawdown_pct=round(max_dd, 4),
            win_rate=round(win_rate, 4),
            profit_factor=round(profit_factor, 4),
            per_agent_performance=per_agent,
            biggest_losing_patterns=losing_patterns,
            rejection_summary=rej_summary,
            parameter_review_suggestions=suggestions,
            auto_applied=False,
        )
