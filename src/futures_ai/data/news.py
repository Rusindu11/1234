"""News RSS ingestion with dedupe and a bounded cache.

The feed poller is resilient by construction: a dead feed logs and returns an
empty list, never raising into the trading loop.  Items are deduplicated by
normalised title hash and retained for a configurable window so sentiment
scoring can decay them properly.
"""

from __future__ import annotations

import asyncio
import hashlib
import html
import logging
import re
import time
from collections import deque

import httpx

from ..config import get_settings
from ..schemas import NewsItem, now_ms

log = logging.getLogger(__name__)

TAG_RE = re.compile(r"<[^>]+>")
WS_RE = re.compile(r"\s+")

SYMBOL_HINTS = {
    "BTCUSDT": ("bitcoin", "btc"),
    "ETHUSDT": ("ethereum", "eth", "ether"),
    "SOLUSDT": ("solana", "sol"),
}


def clean_text(raw: str, limit: int = 400) -> str:
    txt = html.unescape(TAG_RE.sub(" ", raw or ""))
    return WS_RE.sub(" ", txt).strip()[:limit]


def title_key(title: str) -> str:
    norm = re.sub(r"[^a-z0-9 ]", "", (title or "").lower())
    return hashlib.sha1(WS_RE.sub(" ", norm).strip().encode()).hexdigest()


def tag_symbols(text: str) -> list[str]:
    t = (text or "").lower()
    out = []
    for sym, hints in SYMBOL_HINTS.items():
        if any(f" {h} " in f" {t} " or t.startswith(h) for h in hints):
            out.append(sym)
    return out


def parse_feed(xml: bytes | str, source: str = "") -> list[NewsItem]:
    """Parse an RSS/Atom document.  Uses feedparser for robustness."""
    import feedparser

    parsed = feedparser.parse(xml if isinstance(xml, (bytes, str)) else xml)
    items: list[NewsItem] = []
    for e in parsed.entries[:40]:
        title = clean_text(getattr(e, "title", ""), 300)
        if not title:
            continue
        summary = clean_text(getattr(e, "summary", getattr(e, "description", "")))
        ts = 0
        for attr in ("published_parsed", "updated_parsed"):
            t = getattr(e, attr, None)
            if t:
                ts = int(time.mktime(t) * 1000)
                break
        items.append(
            NewsItem(
                title=title,
                url=getattr(e, "link", ""),
                source=source or (parsed.feed.get("title", "") if hasattr(parsed, "feed") else ""),
                published_at=ts or now_ms(),
                summary=summary,
                symbols=tag_symbols(title + " " + summary),
            )
        )
    return items


class NewsFeed:
    def __init__(self, feeds: list[str] | None = None, client: httpx.AsyncClient | None = None, maxlen: int = 600) -> None:
        s = get_settings()
        self.feeds = feeds if feeds is not None else list(s.news_feeds)
        self._client = client or httpx.AsyncClient(
            timeout=8.0, headers={"User-Agent": "futures-ai/0.1 (+research)"}
        )
        self.items: deque[NewsItem] = deque(maxlen=maxlen)
        self._seen: set[str] = set()
        self.last_poll_ms = 0
        self.errors: dict[str, str] = {}

    def _add(self, batch: list[NewsItem]) -> int:
        added = 0
        for it in batch:
            key = title_key(it.title)
            if key in self._seen:
                continue
            self._seen.add(key)
            self.items.append(it)
            added += 1
        if len(self._seen) > 5000:
            self._seen = {title_key(i.title) for i in self.items}
        return added

    async def poll_once(self) -> int:
        total = 0
        for url in self.feeds:
            try:
                r = await self._client.get(url)
                r.raise_for_status()
                total += self._add(parse_feed(r.content, source=url.split("/")[2]))
                self.errors.pop(url, None)
            except Exception as exc:  # noqa: BLE001
                self.errors[url] = str(exc)[:200]
                log.debug("news feed failed %s: %s", url, exc)
        self.last_poll_ms = now_ms()
        if total:
            log.info("news: +%d items (%d cached)", total, len(self.items))
        return total

    async def run(self, interval_s: int = 90) -> None:  # pragma: no cover - loop
        while True:
            await self.poll_once()
            await asyncio.sleep(interval_s)

    def recent(self, within_min: int = 240, symbol: str | None = None) -> list[NewsItem]:
        cutoff = now_ms() - within_min * 60_000
        out = [i for i in self.items if i.published_at >= cutoff]
        if symbol:
            out = [i for i in out if not i.symbols or symbol in i.symbols]
        return sorted(out, key=lambda i: i.published_at, reverse=True)

    def status(self) -> dict:
        return {
            "feeds": len(self.feeds),
            "cached": len(self.items),
            "last_poll_ms": self.last_poll_ms,
            "errors": self.errors,
        }


# --------------------------------------------------------------------------- #
# Static macro calendar
# --------------------------------------------------------------------------- #
#: FOMC 2026 dates (scheduled meeting days, 14:00 ET statement).
FOMC_2026 = (
    "2026-01-28", "2026-03-18", "2026-04-29", "2026-06-17",
    "2026-07-29", "2026-09-16", "2026-11-04", "2026-12-16",
)
#: US CPI release days (typically 08:30 ET, ~13:30 UTC).
CPI_2026 = (
    "2026-01-13", "2026-02-11", "2026-03-11", "2026-04-10", "2026-05-12", "2026-06-10",
    "2026-07-14", "2026-08-12", "2026-09-11", "2026-10-13", "2026-11-12", "2026-12-10",
)
#: US Non-farm payrolls (first Friday-ish, 08:30 ET).
NFP_2026 = (
    "2026-01-09", "2026-02-06", "2026-03-06", "2026-04-03", "2026-05-08", "2026-06-05",
    "2026-07-02", "2026-08-07", "2026-09-04", "2026-10-02", "2026-11-06", "2026-12-04",
)


def _utc_ms(date_str: str, hour_utc: int, minute: int = 0) -> int:
    import datetime as dt

    y, m, d = (int(x) for x in date_str.split("-"))
    return int(dt.datetime(y, m, d, hour_utc, minute, tzinfo=dt.timezone.utc).timestamp() * 1000)


def macro_calendar(now: int | None = None, horizon_h: int = 72) -> list:
    """High-impact events within the look-ahead horizon.

    Scheduled dates are static (published yearly) so the calendar is
    deterministic and testable; it can be overridden from the API by an
    operator for ad-hoc events.
    """
    from ..schemas import MacroEvent

    now = now or now_ms()
    horizon = now + horizon_h * 3_600_000
    out = []
    for d in FOMC_2026:
        at = _utc_ms(d, 19, 0)
        if now - 3_600_000 <= at <= horizon:
            out.append(MacroEvent(id=f"fomc-{d}", name="FOMC rate decision", at=at, impact="high"))
    for d in CPI_2026:
        at = _utc_ms(d, 13, 30)
        if now - 3_600_000 <= at <= horizon:
            out.append(MacroEvent(id=f"cpi-{d}", name="US CPI", at=at, impact="high"))
    for d in NFP_2026:
        at = _utc_ms(d, 13, 30)
        if now - 3_600_000 <= at <= horizon:
            out.append(MacroEvent(id=f"nfp-{d}", name="US Non-farm payrolls", at=at, impact="high"))
    return sorted(out, key=lambda e: e.at)
