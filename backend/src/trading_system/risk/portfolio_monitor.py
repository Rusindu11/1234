"""Portfolio Risk Monitor: Live Rolling Correlation Matrix, Continuous Liquidation Distance Monitor, and AI Performance/Drift Report."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np

from trading_system.agents.meta_controller import MetaController
from trading_system.agents.registry import ModelRegistry
from trading_system.domain.enums import SignalDirection
from trading_system.domain.models import AccountState, Candle, Position


@dataclass
class PositionLiquidationStatus:
    symbol: str
    side: str
    mark_price: float
    liquidation_price: float
    distance_to_liq_pct: float
    leverage: int
    severity: str  # SAFE | CAUTION | DANGER

    def to_dict(self) -> dict[str, Any]:
        return {
            "symbol": self.symbol,
            "side": self.side,
            "mark_price": round(self.mark_price, 4),
            "liquidation_price": round(self.liquidation_price, 4),
            "distance_to_liq_pct": round(self.distance_to_liq_pct, 2),
            "leverage": self.leverage,
            "severity": self.severity,
        }


@dataclass
class PortfolioMonitorSnapshot:
    gross_exposure_usdt: float
    net_exposure_usdt: float
    gross_leverage: float
    margin_ratio_pct: float
    liquidation_statuses: list[PositionLiquidationStatus] = field(default_factory=list)
    danger_positions: list[str] = field(default_factory=list)
    correlation_matrix: dict[str, dict[str, float]] = field(default_factory=dict)
    high_correlation_pairs: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "gross_exposure_usdt": round(self.gross_exposure_usdt, 2),
            "net_exposure_usdt": round(self.net_exposure_usdt, 2),
            "gross_leverage": round(self.gross_leverage, 3),
            "margin_ratio_pct": round(self.margin_ratio_pct, 2),
            "liquidation_statuses": [s.to_dict() for s in self.liquidation_statuses],
            "danger_positions": self.danger_positions,
            "correlation_matrix": self.correlation_matrix,
            "high_correlation_pairs": self.high_correlation_pairs,
        }


def compute_correlation_matrix(
    candle_buffers: dict[tuple[str, str], list[Candle]],
    symbols: list[str],
    *,
    high_corr_threshold: float = 0.80,
) -> tuple[dict[str, dict[str, float]], list[dict[str, Any]]]:
    """Compute pairwise Pearson return correlation matrix across symbols from closed candle buffers."""
    returns_by_sym: dict[str, np.ndarray] = {}
    for sym in symbols:
        s = sym.upper()
        # Pick the richest candle buffer available for this symbol
        best_buf: list[Candle] = []
        for (b_sym, _itv), buf in candle_buffers.items():
            if b_sym.upper() == s and len(buf) > len(best_buf):
                best_buf = buf
        if len(best_buf) >= 10:
            closes = np.array([c.close for c in best_buf[-100:]], dtype=float)
            rets = np.diff(closes) / np.maximum(1e-9, closes[:-1])
            returns_by_sym[s] = rets

    matrix: dict[str, dict[str, float]] = {}
    high_pairs: list[dict[str, Any]] = []
    syms = sorted(returns_by_sym.keys())

    for i, s1 in enumerate(syms):
        matrix[s1] = {}
        for j, s2 in enumerate(syms):
            if i == j:
                matrix[s1][s2] = 1.0
                continue
            r1 = returns_by_sym[s1]
            r2 = returns_by_sym[s2]
            m = min(len(r1), len(r2))
            if m < 5 or np.std(r1[-m:]) < 1e-12 or np.std(r2[-m:]) < 1e-12:
                corr = 0.0
            else:
                corr = float(np.corrcoef(r1[-m:], r2[-m:])[0, 1])
            matrix[s1][s2] = round(corr, 4)
            if j > i and abs(corr) >= high_corr_threshold:
                high_pairs.append({"pair": f"{s1}/{s2}", "correlation": round(corr, 4)})

    return matrix, high_pairs


def build_portfolio_monitor(
    account: AccountState,
    positions: dict[str, Position],
    candle_buffers: dict[tuple[str, str], list[Candle]],
    symbols: list[str],
) -> PortfolioMonitorSnapshot:
    """Compute live liquidation proximity, gross/net exposure, and cross-symbol correlation clusters."""
    gross = 0.0
    net = 0.0
    liq_statuses: list[PositionLiquidationStatus] = []
    danger_syms: list[str] = []

    for sym, pos in positions.items():
        mark = pos.mark_price if pos.mark_price > 0 else pos.entry_price
        notional = float(pos.quantity) * mark
        gross += notional
        net += notional if pos.side == SignalDirection.LONG else -notional

        liq = pos.liquidation_price
        if liq <= 0 and pos.leverage > 0 and pos.entry_price > 0:
            # Conservative isolated-margin liquidation estimate (0.5% MMR)
            mmr = 0.005
            if pos.side == SignalDirection.LONG:
                liq = pos.entry_price * (1.0 - (1.0 / pos.leverage) + mmr)
            else:
                liq = pos.entry_price * (1.0 + (1.0 / pos.leverage) - mmr)

        dist_pct = (abs(mark - liq) / max(1e-9, mark)) * 100.0 if liq > 0 else 100.0
        if dist_pct < 8.0:
            sev = "DANGER"
            danger_syms.append(sym)
        elif dist_pct < 15.0:
            sev = "CAUTION"
        else:
            sev = "SAFE"

        liq_statuses.append(
            PositionLiquidationStatus(
                symbol=sym,
                side=pos.side.value,
                mark_price=mark,
                liquidation_price=max(0.0, liq),
                distance_to_liq_pct=dist_pct,
                leverage=pos.leverage,
                severity=sev,
            )
        )

    eq = max(1e-9, account.equity_usdt)
    corr_matrix, high_pairs = compute_correlation_matrix(candle_buffers, symbols)

    return PortfolioMonitorSnapshot(
        gross_exposure_usdt=gross,
        net_exposure_usdt=net,
        gross_leverage=gross / eq,
        margin_ratio_pct=account.margin_ratio * 100.0,
        liquidation_statuses=liq_statuses,
        danger_positions=danger_syms,
        correlation_matrix=corr_matrix,
        high_correlation_pairs=high_pairs,
    )


def build_ai_performance_report(
    meta_controller: MetaController,
    model_registry: ModelRegistry,
) -> dict[str, Any]:
    """Unified AI Performance & Drift Monitor report with retrain advisory."""
    agents_perf: dict[str, Any] = {}
    retrain_reasons: list[str] = []

    for name, h in meta_controller.health.items():
        sample_count = len(h.recent_outcomes)
        agents_perf[name] = {
            "active": h.is_active,
            "samples": sample_count,
            "rolling_win_rate": round(h.rolling_win_rate, 4),
            "rolling_pnl_usdt": round(h.rolling_pnl, 4),
            "effective_weight": h.effective_weight,
            "suspended_by_breaker": h.suspended_by_breaker,
            "suspension_reason": h.suspension_reason,
        }
        if h.suspended_by_breaker:
            retrain_reasons.append(f"Agent '{name}' tripped circuit breaker ({h.suspension_reason})")
        elif sample_count >= 10 and h.rolling_win_rate < 0.42:
            retrain_reasons.append(f"Agent '{name}' rolling win rate decayed to {h.rolling_win_rate:.1%}")

    shadow = model_registry.shadow_summary()
    if shadow["samples"] >= 20 and shadow["agreement_rate"] < 0.65:
        retrain_reasons.append(
            f"Champion vs Challenger agreement dropped to {shadow['agreement_rate']:.1%} across {shadow['samples']} samples"
        )

    champ = meta_controller.ml_agent.champion
    return {
        "agents": agents_perf,
        "ml_champion": (
            {
                "version": champ.version,
                "symbol": champ.symbol,
                "oos_win_rate": champ.metrics.oos_win_rate,
                "oos_brier_score": champ.metrics.oos_brier_score,
                "oos_expectancy_bps": champ.metrics.oos_expectancy_bps,
            }
            if champ
            else None
        ),
        "shadow": shadow,
        "retrain_recommended": bool(retrain_reasons),
        "retrain_reasons": retrain_reasons,
    }
