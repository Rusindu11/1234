"""Market News, Financial Sentiment Lexicon, RSS/CryptoPanic Feed Adapters & Macro Blackout Calendar.

Security & safety design:
- External news text is treated strictly as untrusted data — NEVER fed into an unguarded LLM
  that can execute trades (eliminates prompt-injection risk).
- Scoring uses a deterministic, auditable crypto/macro financial lexicon + optional CryptoPanic
  community vote signals.
- Multi-source confirmation: a single source reporting a critical keyword warns and halves size;
  2+ independent sources within 60 minutes trigger a hard NEWS_MACRO_VETO blocking new entries.
- Macro blackout windows (FOMC, US CPI, NFP, PPI) automatically pause new entries around scheduled
  high-impact releases.
"""

from __future__ import annotations

import hashlib
import math
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Any

import httpx

from trading_system.logging_setup import get_logger

logger = get_logger(__name__)

# Symbol keyword mapping (uppercase canonical Binance USD-M symbols)
SYMBOL_ALIASES: dict[str, tuple[str, ...]] = {
    "BTCUSDT": ("bitcoin", "btc", "satoshi", "btc/usdt", "btcusdt"),
    "ETHUSDT": ("ethereum", "ether", "eth", "eth/usdt", "ethusdt", "vitalik"),
    "SOLUSDT": ("solana", "sol", "sol/usdt", "solusdt"),
}

MARKET_WIDE_KEYWORDS: tuple[str, ...] = (
    "fed",
    "fomc",
    "powell",
    "cpi",
    "inflation",
    "nfp",
    "non-farm",
    "interest rate",
    "sec ",
    "cftc",
    "tether",
    "usdt",
    "usdc",
    "binance",
    "crypto market",
    "stablecoin",
    "recession",
    "tariff",
)

# Critical shock keywords — 2+ independent sources trigger hard entry veto
CRITICAL_SHOCK_KEYWORDS: tuple[str, ...] = (
    "hack",
    "hacked",
    "exploit",
    "exploited",
    "insolvency",
    "insolvent",
    "bankrupt",
    "bankruptcy",
    "depeg",
    "depegged",
    "withdrawals halted",
    "withdrawal halt",
    "trading halted",
    "delist",
    "delisting",
    "sec lawsuit",
    "doj indictment",
    "flash crash",
    "emergency maintenance",
    "rug pull",
    "frozen assets",
)

BULLISH_PHRASES: dict[str, float] = {
    "etf approved": 0.75,
    "etf approval": 0.75,
    "spot etf": 0.45,
    "record inflows": 0.65,
    "net inflows": 0.45,
    "inflows": 0.30,
    "rate cut": 0.60,
    "dovish": 0.45,
    "cool cpi": 0.50,
    "cooling inflation": 0.50,
    "institutional adoption": 0.55,
    "institutional buying": 0.55,
    "accumulation": 0.35,
    "upgrade live": 0.40,
    "mainnet upgrade": 0.35,
    "partnership": 0.30,
    "settlement reached": 0.45,
    "charges dropped": 0.55,
    "breakout": 0.30,
    "bullish": 0.35,
    "surge": 0.30,
    "rally": 0.30,
    "all-time high": 0.40,
}

BEARISH_PHRASES: dict[str, float] = {
    "rate hike": -0.60,
    "hawkish": -0.45,
    "hot cpi": -0.55,
    "inflation rises": -0.50,
    "record outflows": -0.60,
    "net outflows": -0.45,
    "outflows": -0.30,
    "liquidation cascade": -0.65,
    "liquidations": -0.35,
    "lawsuit": -0.50,
    "subpoena": -0.45,
    "crackdown": -0.50,
    "ban": -0.50,
    "banned": -0.55,
    "investigation": -0.40,
    "probe": -0.35,
    "sell-off": -0.45,
    "selloff": -0.45,
    "plunge": -0.45,
    "crash": -0.55,
    "bearish": -0.35,
    "warning": -0.25,
    "downgrade": -0.35,
    "delay": -0.25,
}


@dataclass
class NewsItem:
    item_id: str
    source: str
    title: str
    url: str
    published_at: datetime
    symbols: list[str]
    sentiment_score: float  # [-1.0, +1.0]
    is_critical_risk: bool = False
    matched_keywords: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "item_id": self.item_id,
            "source": self.source,
            "title": self.title,
            "url": self.url,
            "published_at": self.published_at.isoformat(),
            "symbols": self.symbols,
            "sentiment_score": round(self.sentiment_score, 4),
            "is_critical_risk": self.is_critical_risk,
            "matched_keywords": self.matched_keywords,
        }


@dataclass
class MacroEvent:
    event_id: str
    title: str
    scheduled_at: datetime
    impact: str = "HIGH"  # HIGH | MEDIUM
    blackout_before_min: int = 15
    blackout_after_min: int = 15

    def is_in_blackout(self, now: datetime) -> bool:
        if self.impact.upper() != "HIGH":
            return False
        start = self.scheduled_at - timedelta(minutes=self.blackout_before_min)
        end = self.scheduled_at + timedelta(minutes=self.blackout_after_min)
        return start <= now <= end

    def to_dict(self) -> dict[str, Any]:
        return {
            "event_id": self.event_id,
            "title": self.title,
            "scheduled_at": self.scheduled_at.isoformat(),
            "impact": self.impact,
            "blackout_before_min": self.blackout_before_min,
            "blackout_after_min": self.blackout_after_min,
        }


@dataclass
class NewsSnapshot:
    symbol: str
    item_count: int
    sentiment_score: float  # time-decayed weighted score [-1, +1]
    critical_risk_sources: int
    critical_headlines: list[str]
    active_macro_blackout: MacroEvent | None
    recent_items: list[NewsItem]

    def to_dict(self) -> dict[str, Any]:
        return {
            "symbol": self.symbol,
            "item_count": self.item_count,
            "sentiment_score": round(self.sentiment_score, 4),
            "critical_risk_sources": self.critical_risk_sources,
            "critical_headlines": self.critical_headlines,
            "active_macro_blackout": self.active_macro_blackout.to_dict() if self.active_macro_blackout else None,
            "recent_items": [i.to_dict() for i in self.recent_items[:10]],
        }


def extract_symbols(text: str, explicit_symbols: list[str] | None = None) -> list[str]:
    """Identify affected Binance USD-M symbols or MARKET-wide scope from headline text."""
    found: set[str] = set()
    if explicit_symbols:
        for s in explicit_symbols:
            up = s.strip().upper()
            if up in ("BTC", "ETH", "SOL"):
                found.add(f"{up}USDT")
            elif up:
                found.add(up)

    lower = f" {text.lower()} "
    for sym, aliases in SYMBOL_ALIASES.items():
        for alias in aliases:
            if re.search(rf"(?<![a-z0-9]){re.escape(alias)}(?![a-z0-9])", lower):
                found.add(sym)
                break

    if any(kw in lower for kw in MARKET_WIDE_KEYWORDS):
        found.add("MARKET")

    if not found:
        found.add("MARKET")
    return sorted(found)


def score_headline(
    title: str,
    *,
    bullish_votes: int = 0,
    bearish_votes: int = 0,
) -> tuple[float, bool, list[str]]:
    """Deterministic, prompt-injection-proof financial sentiment & critical shock scorer."""
    lower = title.lower()
    matched: list[str] = []
    score = 0.0
    is_critical = False

    for kw in CRITICAL_SHOCK_KEYWORDS:
        if kw in lower:
            is_critical = True
            matched.append(f"CRITICAL:{kw}")
            score -= 0.75

    for phrase, weight in BULLISH_PHRASES.items():
        if phrase in lower:
            matched.append(f"+{phrase}")
            score += weight

    for phrase, weight in BEARISH_PHRASES.items():
        if phrase in lower:
            matched.append(f"-{phrase}")
            score += weight

    # Blend optional CryptoPanic community votes safely (bounded weight)
    total_votes = bullish_votes + bearish_votes
    if total_votes >= 5:
        vote_ratio = (bullish_votes - bearish_votes) / total_votes
        score += 0.35 * vote_ratio

    clamped = float(max(-1.0, min(1.0, score)))
    return clamped, is_critical, matched


def parse_rss_xml(xml_text: str, source_name: str, *, now: datetime | None = None) -> list[NewsItem]:
    """Parse RSS 2.0 or Atom XML feed safely into scored NewsItem entries."""
    ts_fallback = now or datetime.now(timezone.utc)
    items: list[NewsItem] = []
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        logger.warning("rss_parse_failed", source=source_name, error=str(exc))
        return items

    # RSS <channel><item>
    rss_entries = root.findall(".//item")
    # Atom <entry>
    atom_entries = root.findall(".//{http://www.w3.org/2005/Atom}entry")

    for node in rss_entries:
        title = (node.findtext("title") or "").strip()
        link = (node.findtext("link") or "").strip()
        pub_raw = (node.findtext("pubDate") or "").strip()
        if not title:
            continue
        pub_dt = ts_fallback
        if pub_raw:
            try:
                dt = parsedate_to_datetime(pub_raw)
                pub_dt = dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
            except Exception:
                pub_dt = ts_fallback
        items.append(_build_news_item(source_name, title, link, pub_dt))

    for node in atom_entries:
        ns = "{http://www.w3.org/2005/Atom}"
        title = (node.findtext(f"{ns}title") or "").strip()
        link_el = node.find(f"{ns}link")
        link = link_el.attrib.get("href", "").strip() if link_el is not None else ""
        pub_raw = (node.findtext(f"{ns}updated") or node.findtext(f"{ns}published") or "").strip()
        if not title:
            continue
        pub_dt = ts_fallback
        if pub_raw:
            try:
                dt = datetime.fromisoformat(pub_raw.replace("Z", "+00:00"))
                pub_dt = dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
            except Exception:
                pub_dt = ts_fallback
        items.append(_build_news_item(source_name, title, link, pub_dt))

    return items


def _build_news_item(
    source: str,
    title: str,
    url: str,
    published_at: datetime,
    *,
    explicit_symbols: list[str] | None = None,
    bullish_votes: int = 0,
    bearish_votes: int = 0,
) -> NewsItem:
    clean_title = re.sub(r"\s+", " ", title).strip()
    norm_key = f"{source.lower()}|{url.lower() or clean_title.lower()}"
    item_id = hashlib.sha256(norm_key.encode("utf-8")).hexdigest()[:16]
    symbols = extract_symbols(clean_title, explicit_symbols=explicit_symbols)
    score, is_crit, matched = score_headline(
        clean_title,
        bullish_votes=bullish_votes,
        bearish_votes=bearish_votes,
    )
    return NewsItem(
        item_id=item_id,
        source=source.strip() or "unknown",
        title=clean_title,
        url=url.strip(),
        published_at=published_at.astimezone(timezone.utc) if published_at.tzinfo else published_at.replace(tzinfo=timezone.utc),
        symbols=symbols,
        sentiment_score=score,
        is_critical_risk=is_crit,
        matched_keywords=matched,
    )


class NewsFeedAggregator:
    """Stores, deduplicates, polls (RSS + CryptoPanic), and aggregates news & macro blackout state."""

    def __init__(
        self,
        *,
        rss_feeds: list[str] | None = None,
        cryptopanic_token: str = "",
        max_items: int = 500,
        sentiment_half_life_minutes: float = 90.0,
        critical_window_minutes: float = 60.0,
        retention_hours: float = 24.0,
    ) -> None:
        self.rss_feeds = rss_feeds or []
        self.cryptopanic_token = cryptopanic_token
        self.max_items = max_items
        self.sentiment_half_life_minutes = sentiment_half_life_minutes
        self.critical_window_minutes = critical_window_minutes
        self.retention_hours = retention_hours

        self._items_by_id: dict[str, NewsItem] = {}
        self._macro_events: dict[str, MacroEvent] = {}
        self.last_poll_at: datetime | None = None
        self.last_poll_error: str | None = None

    def ingest_headline(
        self,
        *,
        source: str,
        title: str,
        url: str = "",
        published_at: datetime | None = None,
        symbols: list[str] | None = None,
        bullish_votes: int = 0,
        bearish_votes: int = 0,
    ) -> NewsItem:
        ts = published_at or datetime.now(timezone.utc)
        item = _build_news_item(
            source=source,
            title=title,
            url=url,
            published_at=ts,
            explicit_symbols=symbols,
            bullish_votes=bullish_votes,
            bearish_votes=bearish_votes,
        )
        self._items_by_id[item.item_id] = item
        self._prune(ts)
        return item

    def add_macro_event(
        self,
        *,
        title: str,
        scheduled_at: datetime,
        impact: str = "HIGH",
        blackout_before_min: int = 15,
        blackout_after_min: int = 15,
    ) -> MacroEvent:
        ts = scheduled_at.astimezone(timezone.utc) if scheduled_at.tzinfo else scheduled_at.replace(tzinfo=timezone.utc)
        eid = hashlib.sha256(f"{title.lower()}|{ts.isoformat()}".encode("utf-8")).hexdigest()[:12]
        ev = MacroEvent(
            event_id=eid,
            title=title.strip(),
            scheduled_at=ts,
            impact=impact.upper(),
            blackout_before_min=blackout_before_min,
            blackout_after_min=blackout_after_min,
        )
        self._macro_events[eid] = ev
        return ev

    def active_macro_blackout(self, now: datetime | None = None) -> MacroEvent | None:
        ts = now or datetime.now(timezone.utc)
        for ev in self._macro_events.values():
            if ev.is_in_blackout(ts):
                return ev
        return None

    def list_macro_events(self) -> list[MacroEvent]:
        return sorted(self._macro_events.values(), key=lambda e: e.scheduled_at)

    def recent_items(self, symbol: str | None = None, *, limit: int = 50) -> list[NewsItem]:
        all_items = sorted(self._items_by_id.values(), key=lambda x: x.published_at, reverse=True)
        if not symbol:
            return all_items[:limit]
        sym = symbol.upper()
        return [i for i in all_items if sym in i.symbols or "MARKET" in i.symbols][:limit]

    def snapshot_for_symbol(self, symbol: str, *, now: datetime | None = None) -> NewsSnapshot:
        """Build time-decayed sentiment & critical-risk snapshot for a symbol."""
        ts = now or datetime.now(timezone.utc)
        sym = symbol.upper()
        self._prune(ts)

        relevant = [
            i for i in self._items_by_id.values()
            if (sym in i.symbols or "MARKET" in i.symbols) and i.published_at <= ts + timedelta(minutes=5)
        ]
        relevant.sort(key=lambda x: x.published_at, reverse=True)

        weighted_sum = 0.0
        weight_total = 0.0
        crit_sources: set[str] = set()
        crit_headlines: list[str] = []

        decay_lambda = math.log(2.0) / max(1.0, self.sentiment_half_life_minutes)

        for item in relevant:
            age_min = max(0.0, (ts - item.published_at).total_seconds() / 60.0)
            if age_min > self.retention_hours * 60.0:
                continue
            # Symbol-specific headlines weigh 1.0; broad MARKET headlines weigh 0.65
            scope_w = 1.0 if sym in item.symbols else 0.65
            time_w = math.exp(-decay_lambda * age_min)
            w = scope_w * time_w
            weighted_sum += item.sentiment_score * w
            weight_total += w

            if item.is_critical_risk and age_min <= self.critical_window_minutes:
                crit_sources.add(item.source.lower())
                crit_headlines.append(f"[{item.source}] {item.title}")

        agg_sentiment = float(max(-1.0, min(1.0, weighted_sum / weight_total))) if weight_total > 1e-9 else 0.0
        return NewsSnapshot(
            symbol=sym,
            item_count=len(relevant),
            sentiment_score=agg_sentiment,
            critical_risk_sources=len(crit_sources),
            critical_headlines=crit_headlines[:5],
            active_macro_blackout=self.active_macro_blackout(ts),
            recent_items=relevant[:15],
        )

    async def poll_external_feeds(self, http_client: httpx.AsyncClient | None = None) -> dict[str, Any]:
        """Fetch latest items from configured RSS feeds and optional CryptoPanic API."""
        now = datetime.now(timezone.utc)
        fetched = 0
        errors: list[str] = []

        own_client = http_client is None
        client = http_client or httpx.AsyncClient(timeout=10.0, follow_redirects=True)
        try:
            for url in self.rss_feeds:
                try:
                    resp = await client.get(url, headers={"User-Agent": "AIFuturesTrader/1.0"})
                    resp.raise_for_status()
                    source_name = url.split("//")[-1].split("/")[0].replace("www.", "")
                    for item in parse_rss_xml(resp.text, source_name, now=now):
                        self._items_by_id[item.item_id] = item
                        fetched += 1
                except Exception as exc:
                    errors.append(f"RSS({url}): {exc}")

            if self.cryptopanic_token:
                try:
                    cp_url = "https://cryptopanic.com/api/v1/posts/"
                    resp = await client.get(
                        cp_url,
                        params={
                            "auth_token": self.cryptopanic_token,
                            "currencies": "BTC,ETH,SOL",
                            "kind": "news",
                            "public": "true",
                        },
                    )
                    resp.raise_for_status()
                    data = resp.json()
                    for row in data.get("results", []):
                        title = str(row.get("title", "")).strip()
                        if not title:
                            continue
                        src = str((row.get("source") or {}).get("title") or "CryptoPanic")
                        link = str(row.get("url") or "")
                        pub_str = str(row.get("published_at") or "")
                        try:
                            pub_dt = datetime.fromisoformat(pub_str.replace("Z", "+00:00"))
                        except Exception:
                            pub_dt = now
                        votes = row.get("votes") or {}
                        currencies = [c.get("code", "") for c in (row.get("currencies") or []) if isinstance(c, dict)]
                        self.ingest_headline(
                            source=src,
                            title=title,
                            url=link,
                            published_at=pub_dt,
                            symbols=currencies,
                            bullish_votes=int(votes.get("positive", 0)),
                            bearish_votes=int(votes.get("negative", 0)),
                        )
                        fetched += 1
                except Exception as exc:
                    errors.append(f"CryptoPanic: {exc}")
        finally:
            if own_client:
                await client.aclose()

        self._prune(now)
        self.last_poll_at = now
        self.last_poll_error = "; ".join(errors) if errors else None
        return {"fetched": fetched, "errors": errors, "total_stored": len(self._items_by_id)}

    def _prune(self, now: datetime) -> None:
        cutoff = now - timedelta(hours=self.retention_hours)
        stale_ids = [iid for iid, it in self._items_by_id.items() if it.published_at < cutoff]
        for iid in stale_ids:
            self._items_by_id.pop(iid, None)
        if len(self._items_by_id) > self.max_items:
            ordered = sorted(self._items_by_id.values(), key=lambda x: x.published_at, reverse=True)
            self._items_by_id = {x.item_id: x for x in ordered[: self.max_items]}
