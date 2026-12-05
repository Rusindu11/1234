"""Prometheus metrics, rolling p95 slippage auto-disable (>15 bps), live-vs-backtest decay monitor, and self-anomaly detector."""

from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass

import numpy as np
from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram, generate_latest


class TradingMetrics:
    """Isolated Prometheus metrics registry for clean multi-instance testing and /metrics exposition."""

    def __init__(self, registry: CollectorRegistry | None = None) -> None:
        self.registry = registry or CollectorRegistry()
        self.equity_gauge = Gauge("trader_equity_usdt", "Current account equity in USDT", registry=self.registry)
        self.daily_pnl_gauge = Gauge("trader_daily_pnl_usdt", "Daily PnL in USDT", registry=self.registry)
        self.open_positions_gauge = Gauge("trader_open_positions", "Open futures positions", registry=self.registry)
        self.kill_switch_gauge = Gauge("trader_kill_switch_active", "1 if kill switch is active", registry=self.registry)
        self.clock_drift_gauge = Gauge("trader_clock_drift_ms", "Binance clock drift in ms", registry=self.registry)
        self.orders_total = Counter("trader_orders_total", "Total orders submitted", ["symbol", "order_type"], registry=self.registry)
        self.rejections_total = Counter("trader_rejections_total", "Rejected signals", ["code"], registry=self.registry)
        self.slippage_hist = Histogram(
            "trader_execution_slippage_bps",
            "Execution slippage in bps",
            ["symbol"],
            buckets=(0.5, 1, 2, 5, 10, 15, 25, 50, 100),
            registry=self.registry,
        )

    def render_prometheus(self) -> bytes:
        return generate_latest(self.registry)


@dataclass
class SelfAnomalyAlert:
    anomaly_type: str
    message: str


class SlippageAndDecayMonitor:
    """Auto-disables symbols if rolling p95 slippage > 15 bps, monitors live-vs-backtest decay, and detects runaway orders / stuck agents."""

    def __init__(
        self,
        *,
        p95_slippage_limit_bps: float = 15.0,
        min_slippage_samples: int = 10,
        max_orders_per_minute: int = 20,
        agent_stuck_seconds: float = 300.0,
    ) -> None:
        self.p95_slippage_limit_bps = p95_slippage_limit_bps
        self.min_slippage_samples = min_slippage_samples
        self.max_orders_per_minute = max_orders_per_minute
        self.agent_stuck_seconds = agent_stuck_seconds

        self._slippage_windows: dict[str, deque[float]] = {}
        self._order_timestamps: deque[float] = deque(maxlen=500)
        self._agent_last_tick: dict[str, float] = {}

    def record_slippage(self, symbol: str, slippage_bps: float) -> tuple[bool, float]:
        """Record execution slippage; returns (should_disable_symbol, p95_bps)."""
        sym = symbol.upper()
        win = self._slippage_windows.setdefault(sym, deque(maxlen=50))
        win.append(float(slippage_bps))
        p95 = float(np.percentile(list(win), 95))
        should_disable = len(win) >= self.min_slippage_samples and p95 > self.p95_slippage_limit_bps
        return should_disable, round(p95, 2)

    def record_order_submission(self, now_epoch: float | None = None) -> SelfAnomalyAlert | None:
        now = now_epoch if now_epoch is not None else time.time()
        self._order_timestamps.append(now)
        recent = [t for t in self._order_timestamps if now - t <= 60.0]
        if len(recent) > self.max_orders_per_minute:
            return SelfAnomalyAlert(
                anomaly_type="RUNAWAY_ORDERS",
                message=f"Runaway order rate detected: {len(recent)} orders in last 60s (cap={self.max_orders_per_minute})",
            )
        return None

    def record_agent_heartbeat(self, agent_name: str, now_epoch: float | None = None) -> None:
        self._agent_last_tick[agent_name] = now_epoch if now_epoch is not None else time.time()

    def check_stuck_agents(self, now_epoch: float | None = None) -> list[SelfAnomalyAlert]:
        now = now_epoch if now_epoch is not None else time.time()
        alerts: list[SelfAnomalyAlert] = []
        for name, last in self._agent_last_tick.items():
            elapsed = now - last
            if elapsed > self.agent_stuck_seconds:
                alerts.append(
                    SelfAnomalyAlert(
                        anomaly_type="STUCK_AGENT",
                        message=f"Agent '{name}' stuck: no evaluation for {elapsed:.0f}s",
                    )
                )
        return alerts

    @staticmethod
    def check_live_vs_backtest_decay(
        live_sharpe: float,
        backtest_sharpe: float,
        live_win_rate: float,
        backtest_win_rate: float,
        tolerance: float = 0.25,
    ) -> tuple[bool, str]:
        """Return (is_decayed, message) when live metrics drift beyond +/-tolerance from backtest."""
        if backtest_sharpe > 0 and live_sharpe < backtest_sharpe * (1.0 - tolerance):
            return True, f"Live Sharpe ({live_sharpe:.2f}) decayed >{tolerance:.0%} below backtest ({backtest_sharpe:.2f})"
        if backtest_win_rate > 0 and live_win_rate < backtest_win_rate * (1.0 - tolerance):
            return True, f"Live win rate ({live_win_rate:.1%}) decayed >{tolerance:.0%} below backtest ({backtest_win_rate:.1%})"
        return False, "Live performance within expected backtest envelope"
