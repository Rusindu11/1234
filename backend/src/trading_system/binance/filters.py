"""Binance USD-M Futures exchangeInfo parser, precision helpers, and local order validator."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, ROUND_DOWN, ROUND_HALF_UP
from typing import Any

from trading_system.domain.enums import OrderType, PositionMode, PositionSide
from trading_system.domain.models import OrderRequest


class OrderValidationError(ValueError):
    """Raised when an order fails local Binance exchange filter validation."""


@dataclass(frozen=True)
class SymbolFilters:
    symbol: str
    contract_type: str
    status: str
    price_precision: int
    quantity_precision: int
    tick_size: Decimal
    min_price: Decimal
    max_price: Decimal
    step_size: Decimal
    min_qty: Decimal
    max_qty: Decimal
    market_step_size: Decimal
    market_min_qty: Decimal
    market_max_qty: Decimal
    min_notional: Decimal
    trigger_protect: Decimal = Decimal("0.05")

    @property
    def is_tradeable_perpetual(self) -> bool:
        return self.contract_type == "PERPETUAL" and self.status == "TRADING"


def round_price(price: Decimal | float | str, tick_size: Decimal | str) -> Decimal:
    """Round price to the nearest valid tick_size increment without floating-point drift."""
    p = Decimal(str(price))
    tick = Decimal(str(tick_size))
    if tick <= 0:
        raise ValueError(f"Invalid tick_size: {tick}")
    steps = (p / tick).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    result = steps * tick
    return result.quantize(tick.normalize()) if tick < 1 else result


def floor_qty(qty: Decimal | float | str, step_size: Decimal | str) -> Decimal:
    """Floor quantity strictly down to the nearest valid step_size increment."""
    q = Decimal(str(qty))
    step = Decimal(str(step_size))
    if step <= 0:
        raise ValueError(f"Invalid step_size: {step}")
    if q <= 0:
        return Decimal("0")
    steps = (q / step).to_integral_value(rounding=ROUND_DOWN)
    result = steps * step
    return result.quantize(step.normalize()) if step < 1 else result


class ExchangeInfoCache:
    """Parses and caches /fapi/v1/exchangeInfo filters with hourly staleness tracking."""

    def __init__(self, refresh_interval_seconds: int = 3600) -> None:
        self._filters: dict[str, SymbolFilters] = {}
        self._last_refreshed: datetime | None = None
        self._refresh_interval_seconds = refresh_interval_seconds

    @property
    def last_refreshed(self) -> datetime | None:
        return self._last_refreshed

    def needs_refresh(self, now: datetime | None = None) -> bool:
        if self._last_refreshed is None:
            return True
        ref = now or datetime.now(timezone.utc)
        return (ref - self._last_refreshed).total_seconds() >= self._refresh_interval_seconds

    def load_from_exchange_info(self, payload: dict[str, Any], allowlist: list[str] | None = None) -> int:
        allowed_set = {s.upper() for s in allowlist} if allowlist else None
        parsed: dict[str, SymbolFilters] = {}
        for item in payload.get("symbols", []):
            symbol = str(item.get("symbol", "")).upper()
            if not symbol:
                continue
            if allowed_set is not None and symbol not in allowed_set:
                continue

            fmap = {f["filterType"]: f for f in item.get("filters", [])}
            pf = fmap.get("PRICE_FILTER", {})
            lf = fmap.get("LOT_SIZE", {})
            mlf = fmap.get("MARKET_LOT_SIZE", lf)
            mnf = fmap.get("MIN_NOTIONAL", {})

            sf = SymbolFilters(
                symbol=symbol,
                contract_type=str(item.get("contractType", "")),
                status=str(item.get("status", "")),
                price_precision=int(item.get("pricePrecision", 2)),
                quantity_precision=int(item.get("quantityPrecision", 3)),
                tick_size=Decimal(str(pf.get("tickSize", "0.01"))),
                min_price=Decimal(str(pf.get("minPrice", "0.01"))),
                max_price=Decimal(str(pf.get("maxPrice", "10000000"))),
                step_size=Decimal(str(lf.get("stepSize", "0.001"))),
                min_qty=Decimal(str(lf.get("minQty", "0.001"))),
                max_qty=Decimal(str(lf.get("maxQty", "1000000"))),
                market_step_size=Decimal(str(mlf.get("stepSize", lf.get("stepSize", "0.001")))),
                market_min_qty=Decimal(str(mlf.get("minQty", lf.get("minQty", "0.001")))),
                market_max_qty=Decimal(str(mlf.get("maxQty", lf.get("maxQty", "1000000")))),
                min_notional=Decimal(str(mnf.get("notional", mnf.get("minNotional", "5")))),
                trigger_protect=Decimal(str(item.get("triggerProtect", "0.05"))),
            )
            parsed[symbol] = sf

        self._filters = parsed
        self._last_refreshed = datetime.now(timezone.utc)
        return len(parsed)

    def get(self, symbol: str) -> SymbolFilters:
        sf = self._filters.get(symbol.upper())
        if sf is None:
            raise OrderValidationError(f"Symbol {symbol} not present in cached exchangeInfo")
        return sf

    def is_tradeable(self, symbol: str, allowlist: list[str]) -> bool:
        sym = symbol.upper()
        if sym not in {s.upper() for s in allowlist}:
            return False
        sf = self._filters.get(sym)
        return sf is not None and sf.is_tradeable_perpetual

    def normalize_and_validate_order(
        self,
        order: OrderRequest,
        *,
        allowlist: list[str],
        position_mode: PositionMode = PositionMode.ONE_WAY,
        reference_price: Decimal | None = None,
    ) -> OrderRequest:
        """Normalize price/qty using tick/step sizes and validate all Binance filters locally."""
        sym = order.symbol.upper()
        if sym not in {s.upper() for s in allowlist}:
            raise OrderValidationError(f"Symbol {sym} is not in allowlist")

        sf = self.get(sym)
        if not sf.is_tradeable_perpetual:
            raise OrderValidationError(
                f"Symbol {sym} is not an active PERPETUAL TRADING contract "
                f"(contractType={sf.contract_type}, status={sf.status})"
            )

        # Position mode discipline
        if position_mode == PositionMode.HEDGE and order.position_side == PositionSide.BOTH:
            raise OrderValidationError("Hedge mode requires explicit positionSide (LONG or SHORT)")
        if position_mode == PositionMode.ONE_WAY and order.position_side != PositionSide.BOTH:
            raise OrderValidationError("One-way mode requires positionSide=BOTH")

        # Never mix closePosition=true with quantity or reduceOnly (Binance rejects it)
        if order.close_position:
            if order.quantity is not None:
                raise OrderValidationError("Never mix closePosition=true with quantity")
            if order.reduce_only:
                raise OrderValidationError("Never mix closePosition=true with reduceOnly=true")
            if order.order_type not in (OrderType.STOP_MARKET, OrderType.TAKE_PROFIT_MARKET):
                raise OrderValidationError("closePosition=true is only valid for STOP_MARKET / TAKE_PROFIT_MARKET")

        norm_price = order.price
        norm_trigger = order.trigger_price
        norm_qty = order.quantity

        if norm_price is not None:
            norm_price = round_price(norm_price, sf.tick_size)
            if norm_price < sf.min_price or norm_price > sf.max_price:
                raise OrderValidationError(
                    f"Price {norm_price} out of bounds [{sf.min_price}, {sf.max_price}] for {sym}"
                )

        if norm_trigger is not None:
            norm_trigger = round_price(norm_trigger, sf.tick_size)
            if norm_trigger < sf.min_price or norm_trigger > sf.max_price:
                raise OrderValidationError(
                    f"Trigger price {norm_trigger} out of bounds [{sf.min_price}, {sf.max_price}] for {sym}"
                )

        is_market_like = order.order_type in (
            OrderType.MARKET,
            OrderType.STOP_MARKET,
            OrderType.TAKE_PROFIT_MARKET,
        )

        if not order.close_position:
            if norm_qty is None:
                raise OrderValidationError("Order requires quantity unless closePosition=true")
            step = sf.market_step_size if is_market_like else sf.step_size
            min_q = sf.market_min_qty if is_market_like else sf.min_qty
            max_q = sf.market_max_qty if is_market_like else sf.max_qty

            norm_qty = floor_qty(norm_qty, step)
            if norm_qty < min_q or norm_qty > max_q:
                raise OrderValidationError(
                    f"Quantity {norm_qty} out of bounds [{min_q}, {max_q}] for {sym}"
                )

            # Check MIN_NOTIONAL unless reduce_only
            px = norm_price or norm_trigger or reference_price
            if not order.reduce_only and px is not None:
                notional = norm_qty * px
                if notional < sf.min_notional:
                    raise OrderValidationError(
                        f"Order notional {notional} < minNotional {sf.min_notional} for {sym}"
                    )

        return order.model_copy(
            update={
                "symbol": sym,
                "price": norm_price,
                "trigger_price": norm_trigger,
                "quantity": norm_qty,
            }
        )
