"""AI Strategy Comparison Engine: benchmarks individual agents vs the Full Multi-Agent Ensemble on identical cost assumptions."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from trading_system.agents.meta_controller import MetaController
from trading_system.backtest.engine import BacktestEngine
from trading_system.config import RiskAndTradingConfig
from trading_system.domain.models import Candle


@dataclass
class StrategyBenchmarkRow:
    strategy_name: str
    total_return_pct: float
    sharpe_ratio: float
    profit_factor: float
    max_drawdown_pct: float
    win_rate: float
    total_trades: int
    total_fees_usdt: float
    total_funding_usdt: float
    final_equity: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "strategy_name": self.strategy_name,
            "total_return_pct": round(self.total_return_pct, 4),
            "sharpe_ratio": round(self.sharpe_ratio, 4),
            "profit_factor": round(self.profit_factor, 4),
            "max_drawdown_pct": round(self.max_drawdown_pct, 4),
            "win_rate": round(self.win_rate, 4),
            "total_trades": self.total_trades,
            "total_fees_usdt": round(self.total_fees_usdt, 4),
            "total_funding_usdt": round(self.total_funding_usdt, 4),
            "final_equity": round(self.final_equity, 4),
        }


async def compare_ai_strategies(
    engine: BacktestEngine,
    symbol: str,
    candles: list[Candle],
    cfg: RiskAndTradingConfig,
    *,
    initial_equity: float = 10_000.0,
    funding_rate_per_8h: float = 0.0001,
) -> dict[str, Any]:
    """Run identical-cost backtests across single-agent baselines vs Full Multi-Agent Ensemble and rank by Sharpe."""
    all_agents = ("trend", "scalping", "mean_reversion", "pattern_recognition", "ml_quant", "news_sentiment")
    configs: list[tuple[str, set[str]]] = [
        ("full_multi_agent_ensemble", set(all_agents)),
        ("trend_only", {"trend"}),
        ("pattern_only", {"pattern_recognition"}),
        ("scalping_only", {"scalping"}),
        ("mean_reversion_only", {"mean_reversion"}),
    ]

    funding_schedule = {i: funding_rate_per_8h for i in range(0, len(candles), 16)}
    rows: list[StrategyBenchmarkRow] = []

    for strat_name, enabled_agents in configs:
        mc = MetaController()
        for agent_name in all_agents:
            if agent_name not in enabled_agents and agent_name in mc.health:
                mc.set_operator_override(agent_name, suspended=True)

        def _producer(feat, _c, _mc=mc):
            return _mc.evaluate(feat, cfg).signal

        m = await engine.run(
            symbol.upper(),
            candles,
            _producer,
            initial_equity=initial_equity,
            funding_schedule=funding_schedule,
        )
        rows.append(
            StrategyBenchmarkRow(
                strategy_name=strat_name,
                total_return_pct=m.total_return_pct,
                sharpe_ratio=m.sharpe_ratio,
                profit_factor=m.profit_factor,
                max_drawdown_pct=m.max_drawdown_pct,
                win_rate=m.win_rate,
                total_trades=m.total_trades,
                total_fees_usdt=m.total_fees_usdt,
                total_funding_usdt=m.total_funding_usdt,
                final_equity=m.final_equity,
            )
        )

    ranked = sorted(rows, key=lambda r: (r.sharpe_ratio, r.total_return_pct), reverse=True)
    return {
        "symbol": symbol.upper(),
        "bars": len(candles),
        "initial_equity": initial_equity,
        "best_strategy": ranked[0].strategy_name if ranked else None,
        "ranking": [r.to_dict() for r in ranked],
    }
