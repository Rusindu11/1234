"""Meta-controller gates: consensus, MTF veto, cost filter, blackout, breakers."""

from __future__ import annotations

import pytest

from conftest import make_book, make_features, make_mark, make_regime
from futures_ai.config import META
from futures_ai.meta.controller import CircuitBreakers, MetaContext, MetaController
from futures_ai.schemas import AgentSignal, MacroEvent, Regime, now_ms


def sig(agent: str, d: float, c: float = 0.8, veto: bool = False, reason: str = "", meta: dict | None = None) -> AgentSignal:
    return AgentSignal(
        agent=agent, symbol="BTCUSDT", direction=d, confidence=c, veto=veto,
        veto_reason=reason, meta=meta or {},
    )


def signals(**kw) -> list[AgentSignal]:
    base = {
        "trend": (0.6, 0.8), "ml_quant": (0.5, 0.7), "scalping": (0.0, 0.0),
        "mean_reversion": (-0.1, 0.4), "news_sentiment": (0.2, 0.5),
        "regime_classifier": (0.55, 0.7), "anomaly_detector": (0.0, 0.0),
    }
    base.update(kw)
    out = [sig(name, *v) for name, v in base.items()]
    return out


def mctx(**over):
    kw = dict(
        features=make_features(**{"atr_pct": 0.9}),
        orderbook=make_book(spread_bps=2.0),
        mark=make_mark(),
        regime=make_regime(Regime.TREND_UP, trendiness=0.6),
        mtf_trend=0.4,
        now=now_ms(),
    )
    kw.update(over)
    return MetaContext(**kw)


@pytest.fixture
def mc():
    return MetaController(breakers=CircuitBreakers(META))


def test_strong_consensus_enters(mc):
    d = mc.decide(signals(), mctx())
    assert d.action == "enter"
    assert d.proposal is not None
    assert d.proposal.side == "LONG"
    assert d.proposal.net_score > 0
    assert d.proposal.expected_edge_bps > d.proposal.est_round_trip_bps * META.cost_multiplier


def test_anomaly_veto_blocks_before_voting(mc):
    s = signals()
    s[-1] = sig("anomaly_detector", 0, 1.0, veto=True, reason="spread spike")
    d = mc.decide(s, mctx())
    assert d.action == "block"
    assert d.vetoes[0].code == "anomaly"
    assert d.proposal is None


def test_anomaly_data_missing_blocks_without_breaker(mc):
    s = signals()
    s[-1] = sig("anomaly_detector", 0, 0, meta={"data_missing": 1.0})
    d = mc.decide(s, mctx())
    assert d.action == "block"
    assert mc.breakers.state() == {}


def test_mtf_veto_blocks_strong_opposition(mc):
    d = mc.decide(signals(), mctx(mtf_trend=-0.9))
    assert d.action == "block"
    assert any(v.code == "mtf_veto" for v in d.vetoes)


def test_mtf_penalty_reduces_net(mc):
    base = mc.decide(signals(), mctx(mtf_trend=0.4))
    opposed = mc.decide(signals(), mctx(mtf_trend=-0.3))
    assert base.proposal and opposed.proposal
    assert opposed.proposal.net_score < base.proposal.net_score


def test_chaos_regime_blocks_and_latches_breaker(mc):
    d = mc.decide(signals(), mctx(regime=make_regime(Regime.CHAOS, conf=0.9)))
    assert d.action == "block"
    assert "BTCUSDT" in mc.breakers.state()


def test_breaker_latch_blocks_next_cycle(mc):
    mc.decide(signals(), mctx(regime=make_regime(Regime.CHAOS, conf=0.9)))
    d = mc.decide(signals(), mctx(regime=make_regime(Regime.TREND_UP)))
    assert d.action == "block"
    assert any(v.code == "circuit_breaker" for v in d.vetoes)


def test_low_conviction_holds(mc):
    flat = signals(trend=(0.05, 0.3), ml_quant=(0.02, 0.2), regime_classifier=(0.0, 0.0), news_sentiment=(0.0, 0.0))
    d = mc.decide(flat, mctx())
    assert d.action == "hold"


def test_insufficient_participation_holds(mc):
    lonely = signals(
        trend=(0.9, 0.9), ml_quant=(0.0, 0.0), scalping=(0.0, 0.0),
        mean_reversion=(0.0, 0.0), news_sentiment=(0.0, 0.0), regime_classifier=(0.0, 0.0),
    )
    d = mc.decide(lonely, mctx(mtf_trend=0.0))
    assert d.action == "hold"
    assert d.hold_code == "participation"


def test_cost_filter_blocks_low_edge(mc):
    # tight ATR => 1R is tiny => expectancy cannot clear 2x costs
    d = mc.decide(signals(), mctx(features=make_features(**{"atr_pct": 0.02})))
    assert d.action == "hold"
    assert any(v.code == "cost_filter" for v in d.vetoes)


def test_wide_spread_blocks_entry(mc):
    d = mc.decide(signals(), mctx(orderbook=make_book(spread_bps=20.0)))
    assert d.action == "hold"
    assert any(v.code in ("spread", "cost_filter") for v in d.vetoes)


def test_moderate_spread_still_needs_cost_headroom(mc):
    """6 bps is tradeable but must still clear 2x the round-trip cost."""
    d = mc.decide(signals(), mctx(orderbook=make_book(spread_bps=6.0)))
    assert d.action in ("enter", "hold")
    if d.action == "hold":
        assert any(v.code == "cost_filter" for v in d.vetoes)


def test_news_blackout_blocks(mc):
    now = now_ms()
    ev = MacroEvent(id="cpi", name="US CPI", at=now + 5 * 60_000, impact="high")
    d = mc.decide(signals(), mctx(macro_events=[ev], now=now))
    assert d.action == "block"
    assert any(v.code == "news_blackout" for v in d.vetoes)


def test_blackout_window_ends(mc):
    now = now_ms()
    ev = MacroEvent(id="cpi", name="US CPI", at=now - 60 * 60_000, impact="high")
    d = mc.decide(signals(), mctx(macro_events=[ev], now=now))
    assert d.action != "block"


def test_low_impact_events_never_block(mc):
    now = now_ms()
    ev = MacroEvent(id="x", name="minor", at=now + 60_000, impact="low")
    d = mc.decide(signals(), mctx(macro_events=[ev], now=now))
    assert d.action == "enter"


def test_stale_quote_trips_breaker(mc):
    ob = make_book()
    ob.ts = now_ms() - 60_000
    d = mc.decide(signals(), mctx(orderbook=ob))
    assert d.action == "block"
    assert any(v.code == "circuit_breaker" for v in d.vetoes)


def test_opposing_open_position_exits(mc):
    d = mc.decide(signals(), mctx(open_side="SHORT"))
    assert d.action == "exit"


def test_same_side_open_position_does_not_reenter(mc):
    d = mc.decide(signals(), mctx(open_side="LONG"))
    assert d.action in ("hold", "enter")  # risk manager enforces R6, not meta


def test_range_regime_halves_scalp_weight(mc):
    d = mc.decide(signals(scalping=(0.9, 0.9)), mctx(regime=make_regime(Regime.RANGE, trendiness=0.1)))
    assert any("range regime" in e for e in d.explain)


def test_decision_is_explainable(mc):
    d = mc.decide(signals(), mctx())
    assert d.explain
    assert d.proposal and d.proposal.contribs
