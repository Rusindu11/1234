"""5. News sentiment agent - deterministic lexicon scoring of RSS headlines.

Why a lexicon and not an LLM in the loop: the trading path must be
deterministic, auditable and cheap.  Headlines are scored by a weighted
crypto-finance lexicon with negation handling, then decayed with a half-life so
a 40-minute-old headline cannot move size today.

The agent abstains when the feed is stale or the item count is too small to be
statistically meaningful.  Blackout windows are *not* the agent's job - the
meta-controller owns the macro calendar veto.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

from ..schemas import AgentSignal, NewsItem, SentimentScore
from .base import Agent, AgentContext, clip

POSITIVE = {
    "surge": 2.0, "rally": 2.0, "soar": 2.0, "breakout": 1.6, "record high": 2.0,
    "approve": 1.8, "approval": 1.8, "inflow": 1.4, "adoption": 1.3, "partnership": 1.2,
    "upgrade": 1.2, "bullish": 2.0, "gains": 1.2, "rebound": 1.4, "institutional": 1.1,
    "etf": 0.9, "buyback": 1.5, "accumulate": 1.3, "halving": 1.0, "strong": 0.7,
    "beat": 1.1, "optimistic": 1.2, "milestone": 1.0, "whale buying": 1.5,
}
NEGATIVE = {
    "crash": 2.4, "plunge": 2.2, "dump": 1.8, "hack": 2.4, "exploit": 2.2, "ban": 2.0,
    "lawsuit": 1.8, "sec sues": 2.2, "fraud": 2.2, "bankrupt": 2.4, "liquidation": 1.8,
    "bearish": 2.0, "selloff": 2.0, "outflow": 1.4, "down": 0.8, "fear": 1.2,
    "delay": 1.0, "reject": 1.6, "halt": 1.4, "depeg": 2.4, "insolvent": 2.4,
    "slump": 1.8, "warning": 1.2, "probe": 1.3, "subpoena": 1.7, "liquidity crisis": 2.3,
}
NEGATORS = {"not", "no", "never", "without", "denies", "denied", "unlikely", "fails to"}

TOKEN_RE = re.compile(r"[a-z][a-z\- ]{1,30}", re.IGNORECASE)


@dataclass
class _Scored:
    score: float
    weight: float


def score_headline(text: str) -> float:
    """Return a signed sentiment in [-1, 1] for one headline."""
    t = (text or "").lower()
    s = 0.0
    hits = 0
    for phrase, w in {**POSITIVE, **NEGATIVE}.items():
        if phrase in t:
            sign = 1.0 if phrase in POSITIVE else -1.0
            window = t[max(0, t.find(phrase) - 24): t.find(phrase)]
            if any(n in window.split() for n in NEGATORS):
                sign *= -0.8
            s += sign * w
            hits += 1
    if hits == 0:
        return 0.0
    return math.tanh(s / (2.5 * math.sqrt(hits)))


def score_news(items: list[NewsItem], now_ms: int, symbol: str, half_life_min: float = 45.0) -> SentimentScore:
    relevant = []
    base = symbol.replace("USDT", "").upper()
    for it in items:
        blob = f"{it.title} {it.summary}".upper()
        if it.symbols:
            if symbol not in it.symbols:
                continue
        elif base not in blob and "MARKET" not in blob and "CRYPTO" not in blob:
            # general market news still counts at reduced weight
            relevant.append((it, 0.35))
            continue
        relevant.append((it, 1.0))

    if not relevant:
        return SentimentScore(score=0.0, confidence=0.0, n_items=0, as_of=now_ms)

    num = den = 0.0
    pos = neg = 0
    sample: list[str] = []
    for it, base_weight in relevant:
        raw = score_headline(it.title + ". " + it.summary)
        age_min = max(0.0, (now_ms - it.published_at) / 60_000)
        decay = 0.5 ** (age_min / half_life_min)
        w = base_weight * decay
        num += raw * w
        den += w
        if raw > 0.05:
            pos += 1
        elif raw < -0.05:
            neg += 1
        if len(sample) < 5 and abs(raw) > 0.1:
            sample.append(f"[{raw:+.2f}] {it.title[:110]}")

    score = num / den if den > 0 else 0.0
    count_factor = min(1.0, len(relevant) / 6.0)
    agreement = min(1.0, abs(pos - neg) / max(pos + neg, 1))
    confidence = clip((0.25 + 0.75 * agreement) * count_factor, 0, 1)
    return SentimentScore(
        score=clip(score),
        confidence=confidence,
        n_items=len(relevant),
        positives=pos,
        negatives=neg,
        as_of=now_ms,
        sample=sample,
    )


class NewsSentimentAgent(Agent):
    name = "news_sentiment"
    horizon = "30-180m"
    min_bars = 0

    def __init__(self, stale_after_min: float = 180.0, min_items: int = 2) -> None:
        self.stale_after_min = stale_after_min
        self.min_items = min_items

    def _signal(self, ctx: AgentContext) -> AgentSignal:
        s = ctx.sentiment
        if s is None:
            return self.abstain(ctx, "news feed unavailable", 0.0)
        if s.n_items < self.min_items:
            return self.abstain(ctx, f"only {s.n_items} relevant items", 0.0)
        age_min = (ctx.features.as_of - s.as_of) / 60_000
        if age_min > self.stale_after_min:
            return self.abstain(ctx, f"stale news ({age_min:.0f}m old)", 0.0)

        # sentiment is slow: it nudges direction, never dominates it
        direction = clip(s.score * 1.6)
        conf = clip(0.15 + 0.75 * s.confidence * min(1.0, abs(s.score) * 2.5), 0, 1)

        # contrarian fade of euphoria/panic at extremes, book-aware
        if abs(s.score) > 0.75 and s.confidence > 0.6:
            if ctx.orderbook is not None:
                if s.score > 0 and ctx.orderbook.imbalance() < -0.25:
                    direction *= -0.35
                elif s.score < 0 and ctx.orderbook.imbalance() > 0.25:
                    direction *= -0.35

        if abs(direction) < 0.08:
            return self.abstain(ctx, "sentiment neutral", conf * 0.4)

        return AgentSignal(
            agent=self.name,
            symbol=ctx.symbol,
            direction=direction,
            confidence=conf,
            rationale=f"sent={s.score:+.2f} n={s.n_items} pos/neg={s.positives}/{s.negatives}",
            features_used=[],
            meta={"sentiment": s.score, "items": float(s.n_items)},
        )
