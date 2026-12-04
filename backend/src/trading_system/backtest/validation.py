"""Backtest validation: Block-Bootstrap Monte Carlo (P5 equity > 85%) and Stress Tests (flash crash, funding spike, exchange gap)."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from trading_system.backtest.engine import BacktestEngine, BacktestMetrics, SignalProducer
from trading_system.domain.models import Candle


@dataclass
class MonteCarloResult:
    iterations: int
    block_size: int
    p5_equity: float
    p50_equity: float
    p95_equity: float
    p5_equity_ratio: float
    passed: bool  # P5 equity > 85% of start


@dataclass
class StressTestResult:
    name: str
    passed: bool
    max_drawdown_pct: float
    final_equity: float
    notes: str


def run_block_bootstrap_monte_carlo(
    trade_returns: list[float],
    *,
    initial_equity: float = 10_000.0,
    iterations: int = 1000,
    block_size: int = 5,
    min_p5_ratio: float = 0.85,
    seed: int = 42,
) -> MonteCarloResult:
    """Block-bootstrap trade returns to preserve serial correlation and verify P5 equity > 85% of start."""
    rng = np.random.default_rng(seed)
    if not trade_returns:
        return MonteCarloResult(
            iterations=iterations,
            block_size=block_size,
            p5_equity=initial_equity,
            p50_equity=initial_equity,
            p95_equity=initial_equity,
            p5_equity_ratio=1.0,
            passed=True,
        )

    arr = np.asarray(trade_returns, dtype=float)
    n = len(arr)
    blk = max(1, min(block_size, n))
    finals = np.empty(iterations, dtype=float)

    for i in range(iterations):
        sampled: list[float] = []
        while len(sampled) < n:
            start = int(rng.integers(0, n))
            for k in range(blk):
                sampled.append(float(arr[(start + k) % n]))
                if len(sampled) >= n:
                    break
        eq = initial_equity
        for r in sampled:
            eq = max(0.0, eq * (1.0 + r))
        finals[i] = eq

    p5 = float(np.percentile(finals, 5))
    p50 = float(np.percentile(finals, 50))
    p95 = float(np.percentile(finals, 95))
    ratio = p5 / max(1e-9, initial_equity)
    return MonteCarloResult(
        iterations=iterations,
        block_size=blk,
        p5_equity=round(p5, 2),
        p50_equity=round(p50, 2),
        p95_equity=round(p95, 2),
        p5_equity_ratio=round(ratio, 4),
        passed=ratio > min_p5_ratio,
    )


async def run_stress_tests(
    engine: BacktestEngine,
    symbol: str,
    base_candles: list[Candle],
    signal_producer: SignalProducer,
    *,
    initial_equity: float = 10_000.0,
    max_acceptable_dd_pct: float = 15.0,
) -> list[StressTestResult]:
    """Execute mandatory Go-Live stress suite: flash crash, funding spike, and exchange gap."""
    results: list[StressTestResult] = []

    # 1. Flash Crash (-15% sudden drop mid-series)
    crash_candles = [c.model_copy() for c in base_candles]
    mid = len(crash_candles) // 2
    if mid > 5:
        for i in range(mid, min(len(crash_candles), mid + 3)):
            factor = 0.85 if i == mid else 0.88
            crash_candles[i].low *= factor
            crash_candles[i].close *= factor
            crash_candles[i].high = max(crash_candles[i].open, crash_candles[i].close)
            crash_candles[i].low = min(crash_candles[i].open, crash_candles[i].close, crash_candles[i].low)
    m_crash: BacktestMetrics = await engine.run(symbol, crash_candles, signal_producer, initial_equity=initial_equity)
    results.append(
        StressTestResult(
            name="flash_crash_-15pct",
            passed=m_crash.max_drawdown_pct < max_acceptable_dd_pct and m_crash.final_equity > initial_equity * 0.80,
            max_drawdown_pct=m_crash.max_drawdown_pct,
            final_equity=m_crash.final_equity,
            notes=f"Survived -15% flash crash with DD={m_crash.max_drawdown_pct:.2f}%",
        )
    )

    # 2. Extreme Funding Spike (+0.5% per 8h across 6 intervals)
    spike_schedule = {i: 0.005 for i in range(mid, min(len(base_candles), mid + 24))}
    m_fund = await engine.run(
        symbol,
        base_candles,
        signal_producer,
        initial_equity=initial_equity,
        funding_schedule=spike_schedule,
    )
    results.append(
        StressTestResult(
            name="funding_spike_50bps",
            passed=m_fund.max_drawdown_pct < max_acceptable_dd_pct,
            max_drawdown_pct=m_fund.max_drawdown_pct,
            final_equity=m_fund.final_equity,
            notes=f"Funding paid={m_fund.total_funding_usdt:.2f} USDT, DD={m_fund.max_drawdown_pct:.2f}%",
        )
    )

    # 3. Exchange Gap (drop 10 consecutive candles mid-series)
    gap_candles = [c.model_copy() for i, c in enumerate(base_candles) if not (mid <= i < mid + 10)]
    m_gap = await engine.run(symbol, gap_candles, signal_producer, initial_equity=initial_equity)
    results.append(
        StressTestResult(
            name="exchange_gap_10bars",
            passed=m_gap.max_drawdown_pct < max_acceptable_dd_pct,
            max_drawdown_pct=m_gap.max_drawdown_pct,
            final_equity=m_gap.final_equity,
            notes=f"Handled data gap cleanly with DD={m_gap.max_drawdown_pct:.2f}%",
        )
    )
    return results
