"""Shared feature engineering library used identically for training, backtesting, and live inference.

All candle features are strictly causal (computed on CLOSED candles only -> zero lookahead bias).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from trading_system.domain.models import AggTrade, Candle, MarketContext, OrderBookSnapshot


@dataclass
class FeatureSnapshot:
    symbol: str
    close: float
    atr: float
    atr_pct: float
    ema_fast: float
    ema_slow: float
    ema_trend_slope: float
    rsi: float
    adx: float
    bb_zscore: float
    realized_vol: float
    volume_ratio: float
    return_1: float
    return_5: float
    # Microstructure
    order_book_imbalance: float
    agg_trade_imbalance: float
    vpin: float
    spread_bps: float
    # Derivatives positioning
    funding_rate: float
    funding_zscore: float
    oi_delta_pct: float
    long_short_ratio: float
    # Multi-timeframe context
    htf_trend_dir: float  # -1..+1 from 1h/15m
    # Perpetual futures basis: (mark_price - index_price) / index_price in bps
    basis_bps: float = 0.0
    # Strictly causal price-action & structure pattern signals (-1.0, 0.0, +1.0)
    engulfing_signal: float = 0.0
    pinbar_signal: float = 0.0
    breakout_signal: float = 0.0
    squeeze_release_signal: float = 0.0
    swing_structure_signal: float = 0.0


def compute_order_book_imbalance(ob: OrderBookSnapshot | None, levels: int = 10) -> float:
    """Compute top-N order book imbalance in [-1, 1]."""
    if ob is None or not ob.bids or not ob.asks:
        return 0.0
    bid_vol = sum(q for _, q in ob.bids[:levels])
    ask_vol = sum(q for _, q in ob.asks[:levels])
    total = bid_vol + ask_vol
    if total <= 0:
        return 0.0
    return float((bid_vol - ask_vol) / total)


def compute_agg_trade_flow_and_vpin(trades: list[AggTrade], num_buckets: int = 10) -> tuple[float, float]:
    """Compute signed aggressive trade flow imbalance [-1, 1] and VPIN [0, 1]."""
    if not trades:
        return 0.0, 0.0
    buy_vol = sum(t.quantity for t in trades if not t.is_buyer_maker)
    sell_vol = sum(t.quantity for t in trades if t.is_buyer_maker)
    total_vol = buy_vol + sell_vol
    if total_vol <= 0:
        return 0.0, 0.0
    flow_imb = (buy_vol - sell_vol) / total_vol

    bucket_size = total_vol / max(1, num_buckets)
    buckets_imbalance: list[float] = []
    cur_buy = 0.0
    cur_sell = 0.0
    cur_tot = 0.0
    for t in trades:
        if t.is_buyer_maker:
            cur_sell += t.quantity
        else:
            cur_buy += t.quantity
        cur_tot += t.quantity
        if cur_tot >= bucket_size:
            buckets_imbalance.append(abs(cur_buy - cur_sell) / max(1e-12, cur_tot))
            cur_buy = cur_sell = cur_tot = 0.0
    if cur_tot > 0:
        buckets_imbalance.append(abs(cur_buy - cur_sell) / max(1e-12, cur_tot))
    vpin = float(np.mean(buckets_imbalance)) if buckets_imbalance else 0.0
    return float(flow_imb), min(1.0, max(0.0, vpin))


def candles_to_dataframe(candles: list[Candle]) -> pd.DataFrame:
    """Convert CLOSED candles only into a sorted OHLCV DataFrame."""
    closed = [c for c in candles if c.is_closed]
    if not closed:
        return pd.DataFrame(columns=["open_time", "close_time", "open", "high", "low", "close", "volume"])
    df = pd.DataFrame(
        [
            {
                "open_time": c.open_time,
                "close_time": c.close_time,
                "open": c.open,
                "high": c.high,
                "low": c.low,
                "close": c.close,
                "volume": c.volume,
            }
            for c in closed
        ]
    )
    return df.sort_values("open_time").drop_duplicates("open_time").reset_index(drop=True)


def compute_technical_frame(df: pd.DataFrame) -> pd.DataFrame:
    """Strictly causal technical indicators shared across ML training and live inference."""
    out = df.copy()
    close = out["close"].astype(float)
    high = out["high"].astype(float)
    low = out["low"].astype(float)
    vol = out["volume"].astype(float)

    out["ema_fast"] = close.ewm(span=12, adjust=False).mean()
    out["ema_slow"] = close.ewm(span=26, adjust=False).mean()
    out["ema_trend_slope"] = (out["ema_fast"] - out["ema_slow"]) / close.replace(0, np.nan)

    # True Range & ATR(14)
    prev_close = close.shift(1)
    tr = pd.concat(
        [
            (high - low).abs(),
            (high - prev_close).abs(),
            (low - prev_close).abs(),
        ],
        axis=1,
    ).max(axis=1)
    out["atr"] = tr.ewm(alpha=1.0 / 14.0, adjust=False).mean()
    out["atr_pct"] = out["atr"] / close.replace(0, np.nan)

    # RSI(14) — handle zero-loss rallies (RSI=100) and zero-gain selloffs (RSI=0) accurately
    delta = close.diff()
    gain = delta.clip(lower=0.0).ewm(alpha=1.0 / 14.0, adjust=False).mean()
    loss = (-delta.clip(upper=0.0)).ewm(alpha=1.0 / 14.0, adjust=False).mean()
    rs = gain / loss.replace(0, np.nan)
    rsi = 100.0 - (100.0 / (1.0 + rs))
    rsi = np.where((loss == 0) & (gain > 0), 100.0, np.where((gain == 0) & (loss > 0), 0.0, rsi))
    out["rsi"] = pd.Series(rsi, index=out.index).fillna(50.0)

    # ADX(14)
    up_move = high.diff()
    down_move = -low.diff()
    plus_dm = np.where((up_move > down_move) & (up_move > 0), up_move, 0.0)
    minus_dm = np.where((down_move > up_move) & (down_move > 0), down_move, 0.0)
    atr_safe = out["atr"].replace(0, np.nan)
    plus_di = 100.0 * pd.Series(plus_dm, index=out.index).ewm(alpha=1.0 / 14.0, adjust=False).mean() / atr_safe
    minus_di = 100.0 * pd.Series(minus_dm, index=out.index).ewm(alpha=1.0 / 14.0, adjust=False).mean() / atr_safe
    dx = (100.0 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, np.nan)).fillna(0.0)
    out["adx"] = dx.ewm(alpha=1.0 / 14.0, adjust=False).mean().fillna(0.0)

    # Bollinger Z-score(20)
    sma20 = close.rolling(20, min_periods=5).mean()
    std20 = close.rolling(20, min_periods=5).std().replace(0, np.nan)
    out["bb_zscore"] = ((close - sma20) / std20).fillna(0.0)

    # Returns & Realized Volatility
    out["return_1"] = close.pct_change(1).fillna(0.0)
    out["return_5"] = close.pct_change(5).fillna(0.0)
    out["realized_vol"] = out["return_1"].rolling(20, min_periods=5).std().fillna(0.0)

    # Volume ratio
    vol_ma = vol.rolling(20, min_periods=5).mean().replace(0, np.nan)
    out["volume_ratio"] = (vol / vol_ma).fillna(1.0)

    # Strictly causal candlestick & market-structure pattern signals (closed bars only)
    open_p = out["open"].astype(float)
    prev_open = open_p.shift(1)
    prev_close = close.shift(1)
    body = (close - open_p).abs()
    prev_body = (prev_close - prev_open).abs()
    upper_wick = high - pd.concat([open_p, close], axis=1).max(axis=1)
    lower_wick = pd.concat([open_p, close], axis=1).min(axis=1) - low
    bar_range = (high - low).replace(0, np.nan)

    # 1. Bullish / Bearish Engulfing
    bull_engulf = (
        (prev_close < prev_open)
        & (close > open_p)
        & (open_p <= prev_close)
        & (close >= prev_open)
        & (body > prev_body * 1.05)
    )
    bear_engulf = (
        (prev_close > prev_open)
        & (close < open_p)
        & (open_p >= prev_close)
        & (close <= prev_open)
        & (body > prev_body * 1.05)
    )
    out["engulfing_signal"] = np.where(bull_engulf, 1.0, np.where(bear_engulf, -1.0, 0.0))

    # 2. Pin Bar / Hammer (bullish) & Shooting Star (bearish)
    small_body = (body / bar_range).fillna(1.0) <= 0.35
    bull_pin = small_body & (lower_wick >= body * 2.0) & (upper_wick <= body * 0.8) & (lower_wick > 0)
    bear_pin = small_body & (upper_wick >= body * 2.0) & (lower_wick <= body * 0.8) & (upper_wick > 0)
    out["pinbar_signal"] = np.where(bull_pin, 1.0, np.where(bear_pin, -1.0, 0.0))

    # 3. 20-bar Donchian Breakout (strictly shifted by 1 bar -> no lookahead)
    donchian_high = high.shift(1).rolling(20, min_periods=10).max()
    donchian_low = low.shift(1).rolling(20, min_periods=10).min()
    out["breakout_signal"] = np.where(
        close > donchian_high, 1.0, np.where(close < donchian_low, -1.0, 0.0)
    )

    # 4. Bollinger Volatility Squeeze Release
    bb_width = (4.0 * std20) / sma20.replace(0, np.nan)
    bb_width_q25 = bb_width.shift(1).rolling(20, min_periods=10).quantile(0.25)
    was_squeezed = (bb_width.shift(1) <= bb_width_q25).fillna(False)
    expanding = (bb_width > bb_width.shift(1) * 1.05).fillna(False)
    out["squeeze_release_signal"] = np.where(
        was_squeezed & expanding & (close > open_p),
        1.0,
        np.where(was_squeezed & expanding & (close < open_p), -1.0, 0.0),
    )

    # 5. Swing Structure (5-bar Higher-High/Higher-Low vs Lower-High/Lower-Low)
    hh = high.rolling(5, min_periods=3).max()
    ll = low.rolling(5, min_periods=3).min()
    bull_struct = (hh > hh.shift(5)) & (ll > ll.shift(5))
    bear_struct = (hh < hh.shift(5)) & (ll < ll.shift(5))
    out["swing_structure_signal"] = np.where(bull_struct, 1.0, np.where(bear_struct, -1.0, 0.0))

    return out


def build_feature_snapshot(
    *,
    symbol: str,
    ltf_candles: list[Candle],
    htf_candles: list[Candle] | None = None,
    market_context: MarketContext | None = None,
    funding_history: list[float] | None = None,
) -> FeatureSnapshot:
    """Build a single live or backtest FeatureSnapshot using closed candles only."""
    df = candles_to_dataframe(ltf_candles)
    if len(df) < 20:
        raise ValueError(f"Need at least 20 closed candles for {symbol}, got {len(df)}")
    tech = compute_technical_frame(df)
    last = tech.iloc[-1]

    # Higher timeframe trend direction in [-1, 1]
    htf_dir = 0.0
    if htf_candles and len(htf_candles) >= 20:
        htf_df = compute_technical_frame(candles_to_dataframe(htf_candles))
        if not htf_df.empty:
            slope = float(htf_df.iloc[-1]["ema_trend_slope"])
            htf_dir = float(np.tanh(slope * 200.0))
    else:
        htf_dir = float(np.tanh(float(last["ema_trend_slope"]) * 200.0))

    obi = compute_order_book_imbalance(market_context.order_book) if market_context else 0.0
    flow_imb, vpin = compute_agg_trade_flow_and_vpin(market_context.recent_trades) if market_context else (0.0, 0.0)
    spread_bps = market_context.spread_bps if market_context else 1.5
    funding_rate = market_context.funding_rate if market_context else 0.0001
    ls_ratio = market_context.long_short_ratio if market_context else 1.0

    oi_delta_pct = 0.0
    if market_context and market_context.open_interest_prev > 0:
        oi_delta_pct = (
            (market_context.open_interest - market_context.open_interest_prev)
            / market_context.open_interest_prev
            * 100.0
        )

    basis_bps = 0.0
    if market_context and market_context.index_price > 0 and market_context.mark_price > 0:
        basis_bps = (
            (market_context.mark_price - market_context.index_price)
            / market_context.index_price
            * 10_000.0
        )

    funding_z = 0.0
    if funding_history and len(funding_history) >= 5:
        arr = np.array(funding_history, dtype=float)
        std = float(np.std(arr))
        if std > 1e-9:
            funding_z = float((funding_rate - float(np.mean(arr))) / std)
    else:
        funding_z = float(funding_rate / 0.0003)

    return FeatureSnapshot(
        symbol=symbol.upper(),
        close=float(last["close"]),
        atr=float(last["atr"]),
        atr_pct=float(last["atr_pct"]),
        ema_fast=float(last["ema_fast"]),
        ema_slow=float(last["ema_slow"]),
        ema_trend_slope=float(last["ema_trend_slope"]),
        rsi=float(last["rsi"]),
        adx=float(last["adx"]),
        bb_zscore=float(last["bb_zscore"]),
        realized_vol=float(last["realized_vol"]),
        volume_ratio=float(last["volume_ratio"]),
        return_1=float(last["return_1"]),
        return_5=float(last["return_5"]),
        order_book_imbalance=obi,
        agg_trade_imbalance=flow_imb,
        vpin=vpin,
        spread_bps=spread_bps,
        funding_rate=funding_rate,
        funding_zscore=funding_z,
        oi_delta_pct=oi_delta_pct,
        long_short_ratio=ls_ratio,
        htf_trend_dir=htf_dir,
        basis_bps=round(basis_bps, 4),
        engulfing_signal=float(last.get("engulfing_signal", 0.0)),
        pinbar_signal=float(last.get("pinbar_signal", 0.0)),
        breakout_signal=float(last.get("breakout_signal", 0.0)),
        squeeze_release_signal=float(last.get("squeeze_release_signal", 0.0)),
        swing_structure_signal=float(last.get("swing_structure_signal", 0.0)),
    )
