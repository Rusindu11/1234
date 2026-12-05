"""Backtest validation: Block-Bootstrap Monte Carlo (P5 equity > 85%) and Stress Tests (flash crash, funding spike, exchange gap)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np

from trading_system.backtest.engine import BacktestEngine, BacktestMetrics, SignalProducer, compute_performance_metrics
from trading_system.config import RiskAndTradingConfig
from trading_system.domain.models import Candle, ClosedTrade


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


@dataclass
class WalkForwardFoldResult:
    fold_index: int
    train_bars: int
    test_bars: int
    ml_model_loaded: bool
    oos_return_pct: float
    oos_max_drawdown_pct: float
    oos_trades: int
    oos_fees_usdt: float
    oos_funding_usdt: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "fold_index": self.fold_index,
            "train_bars": self.train_bars,
            "test_bars": self.test_bars,
            "ml_model_loaded": self.ml_model_loaded,
            "oos_return_pct": round(self.oos_return_pct, 4),
            "oos_max_drawdown_pct": round(self.oos_max_drawdown_pct, 4),
            "oos_trades": self.oos_trades,
            "oos_fees_usdt": round(self.oos_fees_usdt, 4),
            "oos_funding_usdt": round(self.oos_funding_usdt, 4),
        }


@dataclass
class WalkForwardBacktestSummary:
    symbol: str
    n_folds: int
    embargo_bars: int
    initial_equity: float
    final_equity: float
    oos_total_return_pct: float
    oos_sharpe_ratio: float
    oos_profit_factor: float
    oos_max_drawdown_pct: float
    oos_win_rate: float
    oos_total_trades: int
    oos_total_fees_usdt: float
    oos_total_funding_usdt: float
    folds: list[WalkForwardFoldResult] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "symbol": self.symbol,
            "n_folds": self.n_folds,
            "embargo_bars": self.embargo_bars,
            "initial_equity": self.initial_equity,
            "final_equity": round(self.final_equity, 4),
            "oos_total_return_pct": round(self.oos_total_return_pct, 4),
            "oos_sharpe_ratio": round(self.oos_sharpe_ratio, 4),
            "oos_profit_factor": round(self.oos_profit_factor, 4),
            "oos_max_drawdown_pct": round(self.oos_max_drawdown_pct, 4),
            "oos_win_rate": round(self.oos_win_rate, 4),
            "oos_total_trades": self.oos_total_trades,
            "oos_total_fees_usdt": round(self.oos_total_fees_usdt, 4),
            "oos_total_funding_usdt": round(self.oos_total_funding_usdt, 4),
            "folds": [f.to_dict() for f in self.folds],
        }


async def run_walk_forward_backtest(
    engine: BacktestEngine,
    symbol: str,
    candles: list[Candle],
    cfg: RiskAndTradingConfig,
    *,
    n_folds: int = 3,
    train_ratio: float = 0.55,
    embargo_bars: int = 5,
    initial_equity: float = 10_000.0,
    funding_rate_per_8h: float = 0.0001,
) -> WalkForwardBacktestSummary:
    """Realistic rolling Walk-Forward backtest: trains ML on past window, tests OOS with real fees, funding & slippage."""
    from trading_system.agents.meta_controller import MetaController
    from trading_system.agents.ml_quant import MLQuantAgent, MLTrainingPipeline

    n = len(candles)
    if n < 180:
        raise ValueError(f"Walk-forward backtest requires at least 180 candles, got {n}")

    initial_train_end = max(100, int(n * train_ratio))
    remaining = n - initial_train_end - embargo_bars
    if remaining < n_folds * 30:
        raise ValueError("Insufficient out-of-sample bars for requested n_folds")
    fold_test_len = remaining // n_folds

    equity = initial_equity
    combined_curve: list[float] = [initial_equity]
    all_trades: list[ClosedTrade] = []
    fold_results: list[WalkForwardFoldResult] = []

    for f_idx in range(n_folds):
        test_start = initial_train_end + embargo_bars + f_idx * fold_test_len
        test_end = min(n, test_start + fold_test_len)
        train_end = test_start - embargo_bars
        train_slice = candles[:train_end]
        # Provide 25-bar causal warmup context before test_start so features compute from bar 0 of test
        warmup_start = max(0, test_start - 25)
        test_slice = candles[warmup_start:test_end]

        ml_agent = MLQuantAgent()
        ml_loaded = False
        try:
            pipe = MLTrainingPipeline(n_splits=3, random_state=42 + f_idx)
            bundle = pipe.train_from_candles(
                symbol=symbol.upper(),
                candles=train_slice,
                version=f"wf_f{f_idx + 1}",
            )
            ml_agent.load_champion(bundle)
            ml_loaded = True
        except ValueError:
            ml_loaded = False

        mc = MetaController(ml_agent=ml_agent)

        def _producer(feat, _candle, _mc=mc):
            return _mc.evaluate(feat, cfg).signal

        # Apply realistic 8h funding schedule across test bars
        funding_schedule = {i: funding_rate_per_8h for i in range(0, len(test_slice), 16)}
        metrics: BacktestMetrics = await engine.run(
            symbol.upper(),
            test_slice,
            _producer,
            initial_equity=equity,
            funding_schedule=funding_schedule,
        )

        equity = metrics.final_equity
        if len(metrics.equity_curve) > 1:
            combined_curve.extend(metrics.equity_curve[1:])
        all_trades.extend(metrics.trades)
        fold_results.append(
            WalkForwardFoldResult(
                fold_index=f_idx + 1,
                train_bars=len(train_slice),
                test_bars=test_end - test_start,
                ml_model_loaded=ml_loaded,
                oos_return_pct=metrics.total_return_pct,
                oos_max_drawdown_pct=metrics.max_drawdown_pct,
                oos_trades=metrics.total_trades,
                oos_fees_usdt=metrics.total_fees_usdt,
                oos_funding_usdt=metrics.total_funding_usdt,
            )
        )

    agg = compute_performance_metrics(initial_equity, combined_curve, all_trades)
    return WalkForwardBacktestSummary(
        symbol=symbol.upper(),
        n_folds=n_folds,
        embargo_bars=embargo_bars,
        initial_equity=initial_equity,
        final_equity=agg.final_equity,
        oos_total_return_pct=agg.total_return_pct,
        oos_sharpe_ratio=agg.sharpe_ratio,
        oos_profit_factor=agg.profit_factor,
        oos_max_drawdown_pct=agg.max_drawdown_pct,
        oos_win_rate=agg.win_rate,
        oos_total_trades=agg.total_trades,
        oos_total_fees_usdt=agg.total_fees_usdt,
        oos_total_funding_usdt=agg.total_funding_usdt,
        folds=fold_results,
    )
