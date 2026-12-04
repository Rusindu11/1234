"""Tests for NewsSentimentAgent, RSS/CryptoPanic Feed Aggregator, Multi-Source Shock Veto, and Macro Blackout Shield."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import httpx
import pyotp
import pytest
from fastapi.testclient import TestClient

from trading_system.agents.meta_controller import MetaController
from trading_system.agents.news_sentiment import NewsSentimentAgent
from trading_system.api.main import create_app
from trading_system.config import RiskAndTradingConfig, Settings
from trading_system.data.features import FeatureSnapshot
from trading_system.data.news_feed import NewsFeedAggregator, extract_symbols, parse_rss_xml, score_headline
from trading_system.domain.enums import RejectionCode, SignalDirection


def _bullish_features(symbol: str = "BTCUSDT") -> FeatureSnapshot:
    return FeatureSnapshot(
        symbol=symbol,
        close=65000.0,
        atr=650.0,
        atr_pct=0.01,
        ema_fast=65100.0,
        ema_slow=64600.0,
        ema_trend_slope=0.0032,
        rsi=61.0,
        adx=31.5,
        bb_zscore=0.9,
        realized_vol=0.012,
        volume_ratio=1.6,
        return_1=0.0025,
        return_5=0.008,
        order_book_imbalance=0.52,
        agg_trade_imbalance=0.48,
        vpin=0.32,
        spread_bps=2.0,
        funding_rate=0.0001,
        funding_zscore=0.4,
        oi_delta_pct=1.2,
        long_short_ratio=1.08,
        htf_trend_dir=0.72,
    )


def _neutral_features(symbol: str = "BTCUSDT") -> FeatureSnapshot:
    return FeatureSnapshot(
        symbol=symbol,
        close=65000.0,
        atr=650.0,
        atr_pct=0.01,
        ema_fast=65000.0,
        ema_slow=65000.0,
        ema_trend_slope=0.0,
        rsi=50.0,
        adx=12.0,
        bb_zscore=0.0,
        realized_vol=0.008,
        volume_ratio=1.0,
        return_1=0.0,
        return_5=0.0,
        order_book_imbalance=0.0,
        agg_trade_imbalance=0.0,
        vpin=0.20,
        spread_bps=2.0,
        funding_rate=0.0001,
        funding_zscore=0.0,
        oi_delta_pct=0.0,
        long_short_ratio=1.0,
        htf_trend_dir=0.0,
    )


def test_headline_scoring_and_symbol_extraction() -> None:
    s_bull, crit_b, kw_b = score_headline("Bitcoin Spot ETF Approved as Record Inflows Surge")
    assert s_bull > 0.6
    assert crit_b is False
    assert "BTCUSDT" in extract_symbols("Bitcoin Spot ETF Approved as Record Inflows Surge")
    assert kw_b

    s_crit, crit_c, kw_c = score_headline("Major Exchange Hacked and Withdrawals Halted Amid Insolvency Fears")
    assert s_crit <= -0.9
    assert crit_c is True
    assert any(k.startswith("CRITICAL:") for k in kw_c)


@pytest.mark.asyncio
async def test_rss_and_cryptopanic_polling_with_mock_http() -> None:
    rss_xml = """<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0"><channel><title>CryptoNews</title>
      <item>
        <title>Ethereum Mainnet Upgrade Live With Institutional Buying</title>
        <link>https://example.com/eth-upgrade</link>
        <pubDate>Fri, 04 Dec 2026 12:00:00 GMT</pubDate>
      </item>
    </channel></rss>"""

    cp_json = {
        "results": [
            {
                "title": "Solana Spot ETF Net Inflows Hit Weekly High",
                "url": "https://cryptopanic.com/news/123",
                "published_at": datetime.now(timezone.utc).isoformat(),
                "source": {"title": "CoinDesk"},
                "currencies": [{"code": "SOL"}],
                "votes": {"positive": 25, "negative": 2},
            }
        ]
    }

    def handler(request: httpx.Request) -> httpx.Response:
        if "rss" in str(request.url):
            return httpx.Response(200, text=rss_xml)
        if "cryptopanic.com" in str(request.url):
            return httpx.Response(200, json=cp_json)
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    agg = NewsFeedAggregator(rss_feeds=["https://news.example.com/rss"], cryptopanic_token="test-token")
    async with httpx.AsyncClient(transport=transport) as client:
        res = await agg.poll_external_feeds(http_client=client)

    assert res["fetched"] == 2
    assert res["errors"] == []
    assert len(parse_rss_xml(rss_xml, "TestRSS")) == 1
    sol_snap = agg.snapshot_for_symbol("SOLUSDT")
    assert sol_snap.item_count >= 1
    assert sol_snap.sentiment_score > 0.4


def test_single_source_warning_vs_multi_source_critical_veto() -> None:
    now = datetime.now(timezone.utc)
    agg = NewsFeedAggregator()
    agent = NewsSentimentAgent(aggregator=agg)
    mc = MetaController(news_agent=agent)
    cfg = RiskAndTradingConfig()
    feat = _bullish_features("BTCUSDT")

    # 1 source critical rumor -> should NOT hard veto, but halves position size multiplier (0.5x)
    agg.ingest_headline(source="RandomBlog", title="Unconfirmed rumor of Bitcoin exchange hack", published_at=now)
    dec1 = mc.evaluate(feat, cfg, now=now)
    assert dec1.signal is not None
    assert dec1.signal.size_multiplier <= 0.5

    # 2nd independent source confirms -> hard NEWS_MACRO_VETO!
    agg.ingest_headline(source="Reuters", title="Exchange confirms hack and withdrawals halted for BTC", published_at=now)
    dec2 = mc.evaluate(feat, cfg, now=now)
    assert dec2.signal is None
    assert dec2.rejection is not None
    assert dec2.rejection.code == RejectionCode.NEWS_MACRO_VETO


def test_macro_blackout_veto_and_anti_solo_news_trade_guard() -> None:
    now = datetime.now(timezone.utc)
    agg = NewsFeedAggregator()
    agent = NewsSentimentAgent(aggregator=agg)
    mc = MetaController(news_agent=agent)
    cfg = RiskAndTradingConfig()

    # Schedule HIGH-impact FOMC decision 5 minutes from now -> inside ±15m blackout
    agg.add_macro_event(title="FOMC Interest Rate Decision", scheduled_at=now + timedelta(minutes=5), impact="HIGH")
    dec_blackout = mc.evaluate(_bullish_features("BTCUSDT"), cfg, now=now)
    assert dec_blackout.signal is None
    assert dec_blackout.rejection is not None
    assert dec_blackout.rejection.code == RejectionCode.NEWS_MACRO_VETO

    # 45 minutes later (outside blackout), even super bullish news CANNOT open a trade when market agents are NEUTRAL
    later = now + timedelta(minutes=45)
    agg.ingest_headline(source="CoinDesk", title="Bitcoin Spot ETF Approved With Record Inflows", published_at=later)
    agg.ingest_headline(source="Bloomberg", title="Institutional Adoption Surge Drives Bitcoin Rally", published_at=later)

    dec_solo = mc.evaluate(_neutral_features("BTCUSDT"), cfg, now=later)
    assert dec_solo.signal is None
    assert dec_solo.rejection is not None
    assert dec_solo.rejection.code == RejectionCode.LOW_CONSENSUS

    # With market confirmation, bullish news supports LONG signal cleanly
    dec_confirmed = mc.evaluate(_bullish_features("BTCUSDT"), cfg, now=later)
    assert dec_confirmed.signal is not None
    assert dec_confirmed.signal.direction == SignalDirection.LONG
    news_votes = [v for v in dec_confirmed.votes if v.agent_name == "news_sentiment"]
    assert len(news_votes) == 1
    assert news_votes[0].direction == SignalDirection.LONG


def test_news_api_endpoints_end_to_end() -> None:
    settings = Settings(require_https=False)
    app = create_app(settings=settings)
    state = app.state.ctx
    client = TestClient(app)

    totp = pyotp.TOTP(state.admin_totp_secret).now()
    login = client.post(
        "/api/v1/auth/login",
        json={"username": state.admin_username, "password": "ChangeMeStrongPass!2026", "totp_code": totp},
    )
    assert login.status_code == 200
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

    # Ingest a bullish BTC headline
    r1 = client.post(
        "/api/v1/news/ingest",
        headers=headers,
        json={"source": "CoinDesk", "title": "Bitcoin Spot ETF Approved With Record Inflows"},
    )
    assert r1.status_code == 200
    assert r1.json()["sentiment_score"] > 0.5
    assert "BTCUSDT" in r1.json()["symbols"]

    # Schedule upcoming US CPI macro blackout
    ev_time = (datetime.now(timezone.utc) + timedelta(minutes=5)).isoformat()
    r2 = client.post(
        "/api/v1/news/macro-events",
        headers=headers,
        json={"title": "US CPI YoY", "scheduled_at": ev_time, "impact": "HIGH"},
    )
    assert r2.status_code == 200
    assert r2.json()["title"] == "US CPI YoY"

    # Fetch overview -> shows active macro blackout and BTC sentiment
    r3 = client.get("/api/v1/news", headers=headers)
    assert r3.status_code == 200
    body = r3.json()
    assert body["active_macro_blackout"]["title"] == "US CPI YoY"
    assert body["snapshots"]["BTCUSDT"]["item_count"] >= 1
    assert body["snapshots"]["BTCUSDT"]["sentiment_score"] > 0.5
