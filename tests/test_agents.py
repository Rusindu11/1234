"""Agent contract tests: bounds, determinism, abstention, veto semantics."""

from __future__ import annotations

import pytest

from conftest import make_book, make_features, make_mark, make_regime
from futures_ai.agents import build_desk
from futures_ai.agents.anomaly import AnomalyDetectorAgent
from futures_ai.agents.base import AgentContext
from futures_ai.agents.mean_reversion import MeanReversionAgent
from futures_ai.agents.ml_quant import MLQuantAgent
from futures_ai.agents.news_sentiment import NewsSentimentAgent, score_headline, score_news
from futures_ai.agents.regime import RegimeClassifierAgent, classify
from futures_ai.agents.scalping import ScalpingAgent
from futures_ai.agents.trend import TrendAgent
from futures_ai.schemas import AgentSignal, NewsItem, Regime, now_ms

ALL = [TrendAgent(), ScalpingAgent(), MeanReversionAgent(), NewsSentimentAgent(), RegimeClassifierAgent(), AnomalyDetectorAgent()]


def ctx(regime=None, **over):
    """Build an AgentContext; ``over`` overrides raw feature values."""
    return AgentContext(
        features=make_features(**over),
        orderbook=make_book(),
        mark=make_mark(),
        regime=regime or make_regime(),
    )


@pytest.mark.parametrize("agent", ALL, ids=lambda a: a.name)
def test_signal_contract(agent):
    sig = agent.evaluate(ctx())
    assert isinstance(sig, AgentSignal)
    assert -1.0 <= sig.direction <= 1.0
    assert 0.0 <= sig.confidence <= 1.0
    assert sig.agent == agent.name


@pytest.mark.parametrize("agent", ALL, ids=lambda a: a.name)
def test_deterministic_for_same_snapshot(agent):
    c = ctx()
    a, b = agent.evaluate(c), agent.evaluate(c)
    assert (a.direction, a.confidence, a.veto) == (b.direction, b.confidence, b.veto)


@pytest.mark.parametrize("agent", ALL, ids=lambda a: a.name)
def test_abstains_during_warmup(agent):
    fs = make_features()
    fs = fs.model_copy(update={"ready": False})
    sig = agent.evaluate(AgentContext(features=fs))
    assert sig.direction == 0.0 and sig.confidence == 0.0


@pytest.mark.parametrize("agent", ALL, ids=lambda a: a.name)
def test_agent_exception_becomes_abstain(agent, monkeypatch):
    def boom(_):
        raise RuntimeError("kaboom")

    monkeypatch.setattr(agent, "_signal", boom)
    sig = agent.evaluate(ctx())
    assert sig.direction == 0.0
    assert "kaboom" in sig.rationale


# --------------------------------------------------------------------------- #
def test_trend_follows_ema_structure():
    up = TrendAgent().evaluate(ctx(**{"ema_spread_atr": 2.0, "ema_slope_9_21": 0.6, "macd_hist_norm": 1.0, "donchian_pos": 0.95}))
    down = TrendAgent().evaluate(ctx(**{"ema_spread_atr": -2.0, "ema_slope_9_21": -0.6, "macd_hist_norm": -1.0, "donchian_pos": 0.05}))
    assert up.direction > 0.3 and down.direction < -0.3


def test_trend_weakens_when_mtf_disagrees():
    base = ctx(**{"ema_spread_atr": 2.0, "ema_slope_9_21": 0.6, "macd_hist_norm": 1.0})
    aligned = AgentContext(**{**base.__dict__, "mtf_trend": 1.0})
    opposed = AgentContext(**{**base.__dict__, "mtf_trend": -1.0})
    a, o = TrendAgent().evaluate(aligned), TrendAgent().evaluate(opposed)
    assert a.direction > o.direction


def test_scalping_abstains_when_spread_wide():
    c = ctx()
    c.orderbook = make_book(spread_bps=40)
    sig = ScalpingAgent().evaluate(c)
    assert sig.direction == 0.0
    assert "spread" in sig.rationale


def test_scalping_requires_edge_over_cost():
    c = ctx(**{"ret_1": 0.0001, "ob_imbalance": 0.0, "taker_buy_ratio": 0.5})
    sig = ScalpingAgent().evaluate(c)
    assert sig.direction == 0.0


def test_mean_reversion_fades_stretch_in_range():
    c = ctx(regime=make_regime(Regime.RANGE, trendiness=0.05), **{"bb_pos": 1.4, "rsi_14": 85, "vwap_dev_pct": 2.0})
    sig = MeanReversionAgent().evaluate(c)
    assert sig.direction < -0.2


def test_mean_reversion_disabled_in_strong_trend():
    c = ctx(regime=make_regime(Regime.TREND_UP, trendiness=0.9), **{"bb_pos": 1.4, "rsi_14": 85})
    c.mtf_trend = 0.9
    sig = MeanReversionAgent().evaluate(c)
    assert sig.direction == 0.0
    assert "trend" in sig.rationale


def test_regime_classifier_veto_in_chaos():
    c = ctx(**{"bb_width_pct": 20.0, "atr_pct": 0.5, "realized_vol_pct": 3.0, "ema_spread_atr": 0.1, "macd_hist_norm": 0.05, "donchian_pos": 0.5})
    ra = classify(c.features)
    assert ra.regime == Regime.CHAOS
    sig = RegimeClassifierAgent().evaluate(AgentContext(features=c.features, regime=ra))
    assert sig.veto and "chaos" in sig.veto_reason


def test_anomaly_vetoes_thin_book():
    c = ctx()
    c.orderbook = make_book(depth=5_000)
    sig = AnomalyDetectorAgent().evaluate(c)
    assert sig.veto and "thin book" in sig.veto_reason


def test_anomaly_vetoes_volume_spike():
    sig = AnomalyDetectorAgent().evaluate(ctx(**{"volume_z": 6.0}))
    assert sig.veto and "volume" in sig.veto_reason


def test_anomaly_data_missing_is_not_a_market_veto():
    c = ctx()
    c.orderbook = None
    sig = AnomalyDetectorAgent().evaluate(c)
    assert not sig.veto
    assert sig.meta.get("data_missing") == 1.0


def test_anomaly_clean_market_passes():
    sig = AnomalyDetectorAgent().evaluate(ctx())
    assert not sig.veto and sig.direction == 0.0


# --------------------------------------------------------------------------- #
def test_headline_sentiment_polarity():
    assert score_headline("Bitcoin surges to record high on ETF inflows") > 0.4
    assert score_headline("Exchange hack triggers liquidation cascade") < -0.4
    assert abs(score_headline("Trading desks await Friday CPI print")) < 0.15


def test_negation_flips_sentiment():
    pos = score_headline("Market rallies on approval news")
    neg = score_headline("Market not rallies on approval news")
    assert pos > 0 and neg < pos


def test_news_decay_reduces_confidence():
    now = now_ms()
    fresh = [NewsItem(title="Bitcoin surges to record high", published_at=now - 60_000) for _ in range(6)]
    old = [NewsItem(title="Bitcoin surges to record high", published_at=now - 6 * 3600_000) for _ in range(6)]
    # unique titles avoided: dedupe is the feed's job, scoring accepts a list
    s_fresh = score_news(fresh, now, "BTCUSDT")
    s_old = score_news(old, now, "BTCUSDT")
    assert s_fresh.score > 0.5
    assert abs(s_old.score) <= abs(s_fresh.score)


def test_news_agent_abstains_without_feed():
    sig = NewsSentimentAgent().evaluate(ctx())
    assert sig.direction == 0.0


def test_ml_agent_abstains_without_model(tmp_path):
    agent = MLQuantAgent(model_path=tmp_path / "nope.joblib")
    sig = agent.evaluate(ctx())
    assert sig.direction == 0.0
    assert "no trained model" in sig.rationale


def test_desk_has_seven_agents(tmp_path):
    desk = build_desk(ml_model_path=tmp_path / "none.joblib")
    assert len(desk) == 7
    assert set(desk) == {
        "trend", "ml_quant", "scalping", "mean_reversion", "news_sentiment", "regime_classifier", "anomaly_detector",
    }
