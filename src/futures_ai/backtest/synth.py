"""Deterministic synthetic market data for tests, demos and CI.

Why synthetic data exists here: CI must never depend on the exchange being
reachable, and unit tests need price paths with *known* structure.  The
generator produces:

* volatility clustering (GARCH-like),
* mean-reverting and trending regimes that alternate,
* occasional volatility shocks,
* bars whose OHLC is internally consistent (``low <= open,close <= high``).

It is explicitly **not** representative of real crypto microstructure; results
on synthetic data prove the plumbing works, not that the strategy is
profitable on BTC.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass

from ..config import BAR_CLOSE_GRACE_S
from ..schemas import Candle

INTERVAL_MS = {"1m": 60_000, "5m": 300_000, "15m": 900_000, "1h": 3_600_000, "4h": 14_400_000}


@dataclass
class SynthConfig:
    symbol: str = "BTCUSDT"
    interval: str = "15m"
    bars: int = 1500
    seed: int = 7
    start_price: float = 60_000.0
    base_vol: float = 0.0035        # per-bar log-return stdev
    vol_persistence: float = 0.92
    drift_strength: float = 0.00015
    regime_len: int = 90
    shock_prob: float = 0.004
    start_ms: int = 1_700_000_000_000


def synthetic_candles(cfg: SynthConfig | None = None) -> list[Candle]:
    import numpy as np

    cfg = cfg or SynthConfig()
    rng = np.random.default_rng(cfg.seed)
    tf = INTERVAL_MS.get(cfg.interval, 900_000)
    t0 = (cfg.start_ms // tf) * tf

    # regime: +1 trend up, -1 trend down, 0 mean-revert
    regime = 0
    price = cfg.start_price
    variance = cfg.base_vol**2
    anchor = math.log(cfg.start_price)
    out: list[Candle] = []
    drift = 0.0

    for i in range(cfg.bars):
        if i % cfg.regime_len == 0:
            regime = int(rng.choice([-1, 0, 0, 1]))
            anchor = math.log(price)
        variance = 0.94 * variance + 0.06 * (cfg.base_vol**2) * (0.6 + 0.8 * rng.random())
        if rng.random() < cfg.shock_prob:
            variance *= 12.0
        sigma = math.sqrt(variance)

        if regime == 0:
            drift = -0.06 * (math.log(price) - anchor)          # OU pull to anchor
        else:
            drift = regime * cfg.drift_strength

        ret = drift + sigma * rng.standard_normal()
        new_price = price * math.exp(ret)

        # intrabar path: open = previous close, then a 3-step random path
        o = price
        wick_up = abs(rng.standard_normal()) * sigma * 0.7
        wick_dn = abs(rng.standard_normal()) * sigma * 0.7
        h = max(o, new_price) * math.exp(wick_up)
        low = min(o, new_price) * math.exp(-wick_dn)
        vol = float(abs(rng.lognormal(mean=math.log(1200), sigma=0.45)))
        taker_buy = vol * float(min(0.95, max(0.05, 0.5 + 0.12 * rng.standard_normal())))

        out.append(
            Candle(
                symbol=cfg.symbol,
                interval=cfg.interval,
                open_time=t0 + i * tf,
                close_time=t0 + i * tf + tf - 1,
                open=round(o, 6),
                high=round(h, 6),
                low=round(low, 6),
                close=round(new_price, 6),
                volume=round(vol, 4),
                quote_volume=round(vol * new_price, 2),
                trades=int(vol / 3) + 1,
                taker_buy_volume=round(taker_buy, 4),
                closed=True,
            )
        )
        price = new_price
    return out


def synthetic_news(n: int = 8, seed: int = 3) -> list[dict]:
    """Headline samples for sentiment tests (deterministic)."""
    random.seed(seed)
    positive = [
        "Bitcoin surges past resistance as ETF inflows hit record high",
        "Institutional adoption accelerates; analysts turn bullish on BTC",
        "Ethereum upgrade ships, developers optimistic about lower fees",
    ]
    negative = [
        "Exchange hack drains funds, traders fear liquidation cascade",
        "Regulator sues major exchange over alleged fraud",
        "Crypto market plunges as SEC rejects spot ETF application",
    ]
    neutral = [
        "Analysts split on next move as volume dries up",
        "Trading desks await Friday's CPI print",
    ]
    out = []
    for i in range(n):
        bucket = random.choice([positive, positive, negative, neutral])
        out.append({"title": random.choice(bucket), "age_min": random.randint(1, 120)})
    return out


def as_of_grace_ms() -> int:
    return int(BAR_CLOSE_GRACE_S * 1000)
