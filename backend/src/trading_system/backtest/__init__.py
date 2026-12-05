"""Backtest package exports."""

from trading_system.backtest.engine import BacktestEngine, BacktestMetrics, compute_performance_metrics
from trading_system.backtest.labeling import ConfidenceCalibrator, PurgedKFold, TripleBarrierResult, triple_barrier_labels
from trading_system.backtest.validation import (
    MonteCarloResult,
    StressTestResult,
    run_block_bootstrap_monte_carlo,
    run_stress_tests,
)

__all__ = [
    "BacktestEngine",
    "BacktestMetrics",
    "ConfidenceCalibrator",
    "MonteCarloResult",
    "PurgedKFold",
    "StressTestResult",
    "TripleBarrierResult",
    "compute_performance_metrics",
    "run_block_bootstrap_monte_carlo",
    "run_stress_tests",
    "triple_barrier_labels",
]
