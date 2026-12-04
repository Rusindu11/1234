"""Core Pydantic domain models used throughout the trading system."""

from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, Field

from trading_system.domain.enums import (
    AlertSeverity,
    ApprovalStatus,
    ExecutionMode,
    OrderStatus,
    OrderType,
    PositionSide,
    Regime,
    RejectionCode,
    Side,
    SignalDirection,
    TimeInForce,
    TradingMode,
)


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Candle(BaseModel):
    symbol: str
    interval: str
    open_time: int  # epoch ms
    close_time: int  # epoch ms
    open: float
    high: float
    low: float
    close: float
    volume: float
    quote_volume: float = 0.0
    trades: int = 0
    is_closed: bool = True


class OrderBookSnapshot(BaseModel):
    symbol: str
    timestamp_ms: int
    bids: list[tuple[float, float]]  # (price, qty)
    asks: list[tuple[float, float]]


class AggTrade(BaseModel):
    symbol: str
    timestamp_ms: int
    price: float
    quantity: float
    is_buyer_maker: bool


class MarketContext(BaseModel):
    symbol: str
    timestamp: datetime = Field(default_factory=utc_now)
    mark_price: float
    index_price: float = 0.0
    funding_rate: float = 0.0
    open_interest: float = 0.0
    open_interest_prev: float = 0.0
    long_short_ratio: float = 1.0
    bid_price: float = 0.0
    ask_price: float = 0.0
    spread_bps: float = 0.0
    order_book: OrderBookSnapshot | None = None
    recent_trades: list[AggTrade] = Field(default_factory=list)


class AgentVote(BaseModel):
    agent_name: str
    direction: SignalDirection
    confidence: float = Field(ge=0.0, le=1.0)
    calibrated_confidence: float = Field(ge=0.0, le=1.0)
    reason: str
    metadata: dict[str, Any] = Field(default_factory=dict)
    failed: bool = False


class TradeSignal(BaseModel):
    signal_id: str
    symbol: str
    direction: SignalDirection
    entry_price: float
    stop_loss: float
    take_profit: float
    atr: float
    confidence: float = Field(ge=0.0, le=1.0)
    expected_edge_bps: float
    estimated_cost_bps: float
    regime: Regime
    size_multiplier: float = 1.0
    agent_votes: list[AgentVote] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=utc_now)


class OrderRequest(BaseModel):
    symbol: str
    side: Side
    order_type: OrderType
    quantity: Decimal | None = None
    price: Decimal | None = None
    trigger_price: Decimal | None = None
    time_in_force: TimeInForce | None = None
    position_side: PositionSide = PositionSide.BOTH
    reduce_only: bool = False
    close_position: bool = False
    working_type: str = "MARK_PRICE"
    price_protect: bool = True
    client_order_id: str


class OrderRecord(BaseModel):
    client_order_id: str
    exchange_order_id: str | None = None
    is_algo: bool = False
    symbol: str
    side: Side
    order_type: OrderType
    position_side: PositionSide = PositionSide.BOTH
    status: OrderStatus = OrderStatus.NEW
    quantity: Decimal | None = None
    filled_qty: Decimal = Decimal("0")
    price: Decimal | None = None
    avg_fill_price: Decimal | None = None
    trigger_price: Decimal | None = None
    close_position: bool = False
    reduce_only: bool = False
    fee_usdt: float = 0.0
    created_at: datetime = Field(default_factory=utc_now)
    updated_at: datetime = Field(default_factory=utc_now)


class Position(BaseModel):
    position_id: str
    symbol: str
    side: SignalDirection  # LONG or SHORT
    position_side: PositionSide = PositionSide.BOTH
    quantity: Decimal
    initial_quantity: Decimal
    entry_price: float
    mark_price: float
    liquidation_price: float
    leverage: int
    isolated_margin: float
    unrealized_pnl: float = 0.0
    realized_pnl: float = 0.0
    stop_loss: float
    take_profit: float
    sl_client_order_id: str | None = None
    tp_client_order_id: str | None = None
    atr_at_entry: float = 0.0
    regime_at_entry: Regime = Regime.TRENDING
    partial_tp1_hit: bool = False
    partial_tp2_hit: bool = False
    mae_usdt: float = 0.0  # Max Adverse Excursion (negative or 0)
    mfe_usdt: float = 0.0  # Max Favorable Excursion (positive or 0)
    fees_usdt: float = 0.0
    funding_usdt: float = 0.0
    slippage_bps: float = 0.0
    agent_votes: list[AgentVote] = Field(default_factory=list)
    opened_at: datetime = Field(default_factory=utc_now)


class ClosedTrade(BaseModel):
    trade_id: str
    symbol: str
    side: SignalDirection
    entry_price: float
    exit_price: float
    quantity: float
    gross_pnl_usdt: float
    fees_usdt: float
    funding_usdt: float
    net_pnl_usdt: float
    r_multiple: float
    mae_usdt: float
    mfe_usdt: float
    slippage_bps: float
    regime_at_entry: Regime
    agent_votes: list[AgentVote] = Field(default_factory=list)
    opened_at: datetime
    closed_at: datetime = Field(default_factory=utc_now)
    exit_reason: str = "SIGNAL"
    mode: TradingMode = TradingMode.PAPER
    manual_approved: bool | None = None


class PendingApproval(BaseModel):
    approval_id: str
    signal: TradeSignal
    proposed_qty: Decimal
    risk_usdt: float
    notional_usdt: float
    leverage: int
    status: ApprovalStatus = ApprovalStatus.PENDING
    created_at: datetime = Field(default_factory=utc_now)
    expires_at: datetime
    decided_at: datetime | None = None
    decided_by: str | None = None
    decision_note: str | None = None
    resulting_trade_id: str | None = None


class RejectionLogEntry(BaseModel):
    timestamp: datetime = Field(default_factory=utc_now)
    symbol: str
    code: RejectionCode
    reason: str
    details: dict[str, Any] = Field(default_factory=dict)


class AlertEvent(BaseModel):
    alert_id: str
    severity: AlertSeverity
    title: str
    message: str
    dedupe_key: str
    timestamp: datetime = Field(default_factory=utc_now)
    metadata: dict[str, Any] = Field(default_factory=dict)


class AccountState(BaseModel):
    equity_usdt: float
    available_balance_usdt: float
    used_margin_usdt: float = 0.0
    margin_ratio: float = 0.0  # maintenance_margin / margin_balance
    day_start_equity_usdt: float
    peak_equity_usdt: float
    daily_pnl_usdt: float = 0.0
    mode: TradingMode = TradingMode.PAPER
    execution_mode: ExecutionMode = ExecutionMode.MANUAL_APPROVAL
    updated_at: datetime = Field(default_factory=utc_now)
