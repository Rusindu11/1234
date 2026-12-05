"""Phase 4 tests: AI Agents, fail-safe NEUTRAL, Meta-Controller veto/cost/regime/breaker rules, ModelRegistry."""

from __future__ import annotations

import math

import pytest

from trading_system.agents.base import BaseAgent
from trading_system.agents.meta_controller import MetaController
from trading_system.agents.registry import ModelRegistry
from trading_system.agents.trend import TrendAgent
from trading_system.config import RiskAndTradingConfig
from trading_system.data.features import FeatureSnapshot
from trading_system.domain.enums import Regime, RejectionCode, SignalDirection
from trading_system.domain.models import AgentVote


def _feat(**overrides) -> FeatureSnapshot:
    base = dict(
        symbol="ETHUSDT",
        close=3000.0,
        atr=30.0,
        atr_pct=0.01,
        ema_fast=3010.0,
        ema_slow=2990.0,
        ema_trend_slope=0.004,
        rsi=58.0,
        adx=32.0,
        bb_zscore=0.5,
        realized_vol=0.008,
        volume_ratio=1.2,
        return_1=0.003,
        return_5=0.012,
        order_book_imbalance=0.55,
        agg_trade_imbalance=0.50,
        vpin=0.30,
        spread_bps=1.2,
        funding_rate=0.0001,
        funding_zscore=0.2,
        oi_delta_pct=1.0,
        long_short_ratio=1.05,
        htf_trend_dir=0.65,
    )
    base.update(overrides)
    return FeatureSnapshot(**base)


class BrokenAgent(BaseAgent):
    name = "trend"

    def _evaluate(self, features: FeatureSnapshot) -> AgentVote:
        raise RuntimeError("Simulated ML inference crash")


def test_failed_agent_and_nan_input_return_neutral() -> None:
    broken = BrokenAgent()
    v1 = broken.vote(_feat())
    assert v1.direction == SignalDirection.NEUTRAL
    assert v1.failed is True

    trend = TrendAgent()
    v2 = trend.vote(_feat(close=math.nan))
    assert v2.direction == SignalDirection.NEUTRAL
    assert v2.failed is True


def test_meta_controller_trending_consensus_and_ranging_half_size() -> None:
    mc = MetaController()
    cfg = RiskAndTradingConfig()

    # Trending bullish aligned -> LONG signal, full size_multiplier=1.0
    dec = mc.evaluate(_feat(), cfg)
    assert dec.signal is not None
    assert dec.signal.direction == SignalDirection.LONG
    assert dec.regime == Regime.TRENDING
    assert dec.signal.size_multiplier == 1.0
    assert dec.signal.expected_edge_bps > dec.signal.estimated_cost_bps * 2.0

    # Ranging regime (low ADX) with strong bullish scalp -> half size (0.5)
    dec_range = mc.evaluate(_feat(adx=12.0, ema_trend_slope=0.0001, htf_trend_dir=0.0, order_book_imbalance=0.8, agg_trade_imbalance=0.8), cfg)
    assert dec_range.regime == Regime.RANGING
    assert dec_range.signal is not None
    assert dec_range.signal.size_multiplier == pytest.approx(0.5)


def test_meta_controller_mtf_conflict_veto_illiquid_and_black_swan() -> None:
    mc = MetaController()
    cfg = RiskAndTradingConfig()

    # Macro bullish trend vs bearish scalp (moderate confidence) -> MTF_CONFLICT veto
    dec_conflict = mc.evaluate(
        _feat(
            ema_trend_slope=0.003,
            htf_trend_dir=0.5,
            adx=25.0,
            order_book_imbalance=-0.6,
            agg_trade_imbalance=-0.6,
        ),
        cfg,
    )
    assert dec_conflict.signal is None
    assert dec_conflict.rejection is not None
    assert dec_conflict.rejection.code == RejectionCode.MTF_CONFLICT

    # Illiquid spread -> REGIME_ILLIQUID
    dec_ill = mc.evaluate(_feat(spread_bps=25.0), cfg)
    assert dec_ill.signal is None
    assert dec_ill.rejection.code == RejectionCode.REGIME_ILLIQUID

    # Black swan flash crash -> ANOMALY_BLACK_SWAN
    dec_bs = mc.evaluate(_feat(return_1=-0.07, volume_ratio=10.0), cfg)
    assert dec_bs.signal is None
    assert dec_bs.black_swan_detected is True
    assert dec_bs.rejection.code == RejectionCode.ANOMALY_BLACK_SWAN


def test_meta_controller_cost_filter_and_per_agent_circuit_breaker() -> None:
    mc = MetaController(maker_fee_bps=2.0, taker_fee_bps=5.0, estimated_slippage_bps=3.0, min_breaker_samples=5)
    cfg = RiskAndTradingConfig(cost_edge_multiplier=2.0)

    # Very tiny ATR -> tiny expected edge < 2x cost -> INSUFFICIENT_EDGE
    dec_cost = mc.evaluate(_feat(atr=0.5, close=3000.0), cfg)
    assert dec_cost.signal is None
    assert dec_cost.rejection is not None
    assert dec_cost.rejection.code == RejectionCode.INSUFFICIENT_EDGE

    # Trip per-agent circuit breaker for scalping (5 losses -> win rate 0% < 30%)
    for _ in range(5):
        mc.record_agent_outcome("scalping", -20.0)
    assert not mc.health["scalping"].is_active
    assert mc.health["scalping"].effective_weight == 0.0

    # Operator can restore or boost
    mc.set_operator_override("scalping", suspended=False, boost=1.2)
    assert mc.health["scalping"].is_active


def test_model_registry_promote_rollback_and_shadow() -> None:
    reg = ModelRegistry()
    reg.register("trend", "v1.0", "sha_v1", {"sharpe": 1.3}, promote_champion=True)
    reg.register("trend", "v1.1", "sha_v1_1", {"sharpe": 1.6}, set_challenger=True)

    assert reg.get_champion("trend").version == "v1.0"
    assert reg.get_challenger("trend").version == "v1.1"

    reg.record_shadow_comparison("BTCUSDT", "LONG", "LONG", 0.01)
    reg.record_shadow_comparison("BTCUSDT", "LONG", "NEUTRAL", -0.005)
    summary = reg.shadow_summary()
    assert summary["samples"] == 2
    assert summary["agreement_rate"] == pytest.approx(0.5)

    reg.promote("trend", "v1.1")
    assert reg.get_champion("trend").version == "v1.1"
    assert reg.model_changed_since_gate is True

    reg.rollback("trend", "v1.0")
    assert reg.get_champion("trend").version == "v1.0"
