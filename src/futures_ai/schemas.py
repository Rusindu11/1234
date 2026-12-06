"""Domain models shared by every stage of the pipeline.

All models are plain pydantic v2 objects so the API layer can serialise them
directly and the audit layer can persist them as canonical JSON.

Design rules
------------
* ``Candle`` is the *only* representation of price data and always carries the
  explicit ``close_time`` so features can prove they only used closed candles.
* ``AgentSignal`` is bounded: every agent returns ``direction`` in [-1, 1] and a
  ``confidence`` in [0, 1].  No agent may emit a size or an order.
* ``TradeProposal`` is the meta-controller output; the risk manager converts it
  to a ``RiskDecision`` with concrete sizing.
"""

from __future__ import annotations

import time
import uuid
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


# --------------------------------------------------------------------------- #
# Time helpers
# --------------------------------------------------------------------------- #
def now_ms() -> int:
    return int(time.time() * 1000)


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:16]}"


# --------------------------------------------------------------------------- #
# Market data
# --------------------------------------------------------------------------- #
class Candle(BaseModel):
    """A single OHLCV bar.  ``close_time`` is inclusive boundary (ms UTC)."""

    model_config = ConfigDict(frozen=True)

    symbol: str
    interval: str
    open_time: int
    close_time: int
    open: float
    high: float
    low: float
    close: float
    volume: float
    quote_volume: float = 0.0
    trades: int = 0
    taker_buy_volume: float = 0.0
    closed: bool = True

    @field_validator("high")
    @classmethod
    def _high_ge_low(cls, v: float, info: Any) -> float:
        if "low" in info.data and v < info.data["low"]:
            raise ValueError("high < low")
        return v

    @property
    def range(self) -> float:
        return max(self.high - self.low, 1e-12)

    @property
    def body(self) -> float:
        return self.close - self.open

    @property
    def mid(self) -> float:
        return (self.high + self.low) / 2

    def is_closed_at(self, ts_ms: int, grace_ms: int = 2000) -> bool:
        return self.closed and ts_ms >= self.close_time + grace_ms


class OrderBookLevel(BaseModel):
    price: float
    qty: float


class OrderBookSnapshot(BaseModel):
    symbol: str
    ts: int
    bids: list[OrderBookLevel]
    asks: list[OrderBookLevel]

    @property
    def best_bid(self) -> float:
        return self.bids[0].price if self.bids else 0.0

    @property
    def best_ask(self) -> float:
        return self.asks[0].price if self.asks else 0.0

    @property
    def mid(self) -> float:
        if self.bids and self.asks:
            return (self.best_bid + self.best_ask) / 2
        return self.best_bid or self.best_ask

    @property
    def spread_bps(self) -> float:
        mid = self.mid
        if mid <= 0 or not self.bids or not self.asks:
            return 0.0
        return (self.best_ask - self.best_bid) / mid * 10_000

    def depth_notional(self, side: Literal["bid", "ask"], levels: int = 10) -> float:
        book = self.bids if side == "bid" else self.asks
        return sum(l.price * l.qty for l in book[:levels])

    def imbalance(self, levels: int = 10) -> float:
        b = self.depth_notional("bid", levels)
        a = self.depth_notional("ask", levels)
        total = b + a
        return (b - a) / total if total > 0 else 0.0


class Trade(BaseModel):
    symbol: str
    ts: int
    price: float
    qty: float
    is_buyer_maker: bool = False


class MarkPrice(BaseModel):
    symbol: str
    ts: int
    mark_price: float
    index_price: float
    funding_rate: float
    next_funding_time: int


# --------------------------------------------------------------------------- #
# Features
# --------------------------------------------------------------------------- #
class FeatureSet(BaseModel):
    """Output of the shared feature engine for a single symbol/bar.

    ``values`` is a flat mapping of the 18 causal features plus derived
    helpers.  ``as_of`` is the close_time of the newest candle used, which makes
    every downstream decision reproducible and backtest-identical.
    """

    symbol: str
    interval: str
    as_of: int
    values: dict[str, float]
    ready: bool = True
    warmup_bars: int = 0

    def get(self, key: str, default: float = 0.0) -> float:
        v = self.values.get(key, default)
        return default if v != v else v  # NaN guard


FEATURE_NAMES: tuple[str, ...] = (
    "ret_1",
    "ret_3",
    "ret_12",
    "ema_slope_9_21",
    "ema_spread_atr",
    "atr_pct",
    "rsi_14",
    "macd_hist_norm",
    "bb_pos",
    "bb_width_pct",
    "donchian_pos",
    "volume_z",
    "taker_buy_ratio",
    "ob_imbalance",
    "spread_bps",
    "funding_rate",
    "vwap_dev_pct",
    "realized_vol_pct",
)
assert len(FEATURE_NAMES) == 18


# --------------------------------------------------------------------------- #
# Agents
# --------------------------------------------------------------------------- #
class AgentName(str, Enum):
    TREND = "trend"
    ML_QUANT = "ml_quant"
    SCALPING = "scalping"
    MEAN_REVERSION = "mean_reversion"
    NEWS_SENTIMENT = "news_sentiment"
    REGIME = "regime_classifier"
    ANOMALY = "anomaly_detector"


VOTING_AGENTS: tuple[str, ...] = (
    AgentName.TREND.value,
    AgentName.ML_QUANT.value,
    AgentName.SCALPING.value,
    AgentName.MEAN_REVERSION.value,
    AgentName.NEWS_SENTIMENT.value,
    AgentName.REGIME.value,
)


class AgentSignal(BaseModel):
    agent: str
    symbol: str
    direction: float = Field(ge=-1.0, le=1.0)
    confidence: float = Field(ge=0.0, le=1.0)
    horizon: str = "5m"
    rationale: str = ""
    features_used: list[str] = Field(default_factory=list)
    as_of: int = Field(default_factory=now_ms)
    # anomaly detector / veto agents set ``veto`` with a reason
    veto: bool = False
    veto_reason: str = ""
    meta: dict[str, float] = Field(default_factory=dict)

    @property
    def score(self) -> float:
        """Signed conviction used by the meta-controller."""
        return self.direction * self.confidence


class Regime(str, Enum):
    TREND_UP = "trend_up"
    TREND_DOWN = "trend_down"
    RANGE = "range"
    CHAOS = "chaos"
    UNKNOWN = "unknown"


class RegimeAssessment(BaseModel):
    regime: Regime
    confidence: float = 0.0
    vol_z: float = 0.0
    trendiness: float = 0.0
    as_of: int = Field(default_factory=now_ms)
    symbol: str = ""

    @property
    def blocked(self) -> bool:
        return self.regime == Regime.CHAOS


# --------------------------------------------------------------------------- #
# Meta-controller / proposals
# --------------------------------------------------------------------------- #
Side = Literal["LONG", "SHORT"]


class TradeProposal(BaseModel):
    symbol: str
    side: Side
    net_score: float
    agreement: float
    expected_edge_bps: float
    est_round_trip_bps: float
    contribs: dict[str, float] = Field(default_factory=dict)
    rationale: str = ""
    as_of: int = Field(default_factory=now_ms)
    stop_hint: float | None = None
    take_profit_hint: float | None = None

    @property
    def direction(self) -> int:
        return 1 if self.side == "LONG" else -1


class VetoRecord(BaseModel):
    code: str
    detail: str
    severity: Literal["info", "warn", "block"] = "block"


class MetaDecision(BaseModel):
    symbol: str
    action: Literal["enter", "hold", "exit", "block"]
    #: machine-readable reason the action is not ``enter`` (analytics only)
    hold_code: str = ""
    proposal: TradeProposal | None = None
    signals: list[AgentSignal] = Field(default_factory=list)
    vetoes: list[VetoRecord] = Field(default_factory=list)
    regime: RegimeAssessment | None = None
    agreement: float = 0.0
    as_of: int = Field(default_factory=now_ms)
    explain: list[str] = Field(default_factory=list)


# --------------------------------------------------------------------------- #
# Risk
# --------------------------------------------------------------------------- #
class RiskState(BaseModel):
    equity: float
    balance: float
    peak_equity: float
    day_start_equity: float
    daily_pnl: float = 0.0
    drawdown: float = 0.0
    open_risk_pct: float = 0.0
    open_positions: int = 0
    consecutive_losses: int = 0
    killed: bool = False
    kill_reason: str = ""
    trading_halted_until: int = 0
    updated_at: int = Field(default_factory=now_ms)


class SizingBreakdown(BaseModel):
    stop_distance: float
    stop_distance_pct: float
    risk_amount: float
    notional: float
    qty: float
    leverage: float
    margin_required: float
    r_multiple_target: float


class RiskDecision(BaseModel):
    approved: bool
    symbol: str
    side: Side | None = None
    qty: float = 0.0
    entry_ref: float = 0.0
    stop_loss: float = 0.0
    take_profits: list[float] = Field(default_factory=list)
    trailing_atr_mult: float = 0.0
    leverage: float = 0.0
    sizing: SizingBreakdown | None = None
    reasons: list[str] = Field(default_factory=list)
    rejections: list[str] = Field(default_factory=list)
    as_of: int = Field(default_factory=now_ms)
    decision_id: str = Field(default_factory=lambda: new_id("risk"))


# --------------------------------------------------------------------------- #
# Execution
# --------------------------------------------------------------------------- #
class OrderSide(str, Enum):
    BUY = "BUY"
    SELL = "SELL"


class OrderType(str, Enum):
    MARKET = "MARKET"
    LIMIT = "LIMIT"
    STOP_MARKET = "STOP_MARKET"
    TAKE_PROFIT_MARKET = "TAKE_PROFIT_MARKET"


class OrderStatus(str, Enum):
    NEW = "NEW"
    PARTIALLY_FILLED = "PARTIALLY_FILLED"
    FILLED = "FILLED"
    CANCELED = "CANCELED"
    REJECTED = "REJECTED"
    EXPIRED = "EXPIRED"


class OrderRequest(BaseModel):
    symbol: str
    side: OrderSide
    type: OrderType
    qty: float
    price: float | None = None
    stop_price: float | None = None
    reduce_only: bool = False
    close_position: bool = False
    working_type: str = "MARK_PRICE"
    client_order_id: str = Field(default_factory=lambda: new_id("cli"))
    time_in_force: str = "GTC"


class OrderResult(BaseModel):
    client_order_id: str
    exchange_order_id: str = ""
    symbol: str
    side: OrderSide
    type: OrderType
    qty: float
    avg_price: float = 0.0
    status: OrderStatus = OrderStatus.NEW
    fee: float = 0.0
    ts: int = Field(default_factory=now_ms)
    raw: dict[str, Any] = Field(default_factory=dict)


class Position(BaseModel):
    symbol: str
    side: Side
    qty: float
    entry_price: float
    mark_price: float = 0.0
    leverage: float = 1.0
    stop_loss: float | None = None
    take_profits: list[float] = Field(default_factory=list)
    unrealized_pnl: float = 0.0
    realized_pnl: float = 0.0
    opened_at: int = Field(default_factory=now_ms)
    risk_amount: float = 0.0
    initial_risk: float = 0.0
    trailing_ref: float | None = None
    entry_fee: float = 0.0

    def pnl_pct(self, price: float) -> float:
        if self.entry_price <= 0:
            return 0.0
        sign = 1.0 if self.side == "LONG" else -1.0
        return (price - self.entry_price) / self.entry_price * 100 * sign

    def unrealized(self, price: float) -> float:
        sign = 1.0 if self.side == "LONG" else -1.0
        return (price - self.entry_price) * self.qty * sign


class ExecutionReport(BaseModel):
    proposal_symbol: str
    entry: OrderResult | None = None
    protective: list[OrderResult] = Field(default_factory=list)
    position: Position | None = None
    error: str = ""
    ok: bool = True
    ts: int = Field(default_factory=now_ms)


# --------------------------------------------------------------------------- #
# News / macro
# --------------------------------------------------------------------------- #
class NewsItem(BaseModel):
    id: str = Field(default_factory=lambda: new_id("news"))
    title: str
    url: str = ""
    source: str = ""
    published_at: int = Field(default_factory=now_ms)
    summary: str = ""
    symbols: list[str] = Field(default_factory=list)


class SentimentScore(BaseModel):
    score: float = Field(ge=-1.0, le=1.0, default=0.0)
    confidence: float = Field(ge=0.0, le=1.0, default=0.0)
    n_items: int = 0
    positives: int = 0
    negatives: int = 0
    as_of: int = Field(default_factory=now_ms)
    sample: list[str] = Field(default_factory=list)


class MacroEvent(BaseModel):
    id: str
    name: str
    at: int  # ms epoch
    impact: Literal["low", "medium", "high"] = "high"
    country: str = "US"
    symbols: list[str] = Field(default_factory=list)


# --------------------------------------------------------------------------- #
# Audit / health
# --------------------------------------------------------------------------- #
class AuditRecord(BaseModel):
    id: str = Field(default_factory=lambda: new_id("aud"))
    ts: int = Field(default_factory=now_ms)
    stage: str
    kind: str
    symbol: str = ""
    payload: dict[str, Any] = Field(default_factory=dict)
    correlation_id: str = ""
    prev_hash: str = ""
    hash: str = ""


class GateCheck(BaseModel):
    code: str
    label: str
    passed: bool
    detail: str = ""
    required: bool = True


class GateResult(BaseModel):
    mode: str
    passed: bool
    checks: list[GateCheck]
    evaluated_at: int = Field(default_factory=now_ms)


class HealthReport(BaseModel):
    ok: bool
    mode: str
    uptime_s: float
    feeds: dict[str, Any] = Field(default_factory=dict)
    risk: RiskState | None = None
    agents_ready: dict[str, bool] = Field(default_factory=dict)
    deadman_last_beat_ms: int = 0
    version: str = "0.0.0"
