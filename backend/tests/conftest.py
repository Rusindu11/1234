"""Shared test fixtures for the AI Futures Trading System."""

from __future__ import annotations

from typing import Any

import pytest

from trading_system.binance.filters import ExchangeInfoCache


def sample_exchange_info_payload() -> dict[str, Any]:
    return {
        "symbols": [
            {
                "symbol": "BTCUSDT",
                "contractType": "PERPETUAL",
                "status": "TRADING",
                "pricePrecision": 2,
                "quantityPrecision": 3,
                "triggerProtect": "0.05",
                "filters": [
                    {"filterType": "PRICE_FILTER", "minPrice": "556.80", "maxPrice": "4529764", "tickSize": "0.10"},
                    {"filterType": "LOT_SIZE", "minQty": "0.001", "maxQty": "1000", "stepSize": "0.001"},
                    {"filterType": "MARKET_LOT_SIZE", "minQty": "0.001", "maxQty": "120", "stepSize": "0.001"},
                    {"filterType": "MIN_NOTIONAL", "notional": "100"},
                ],
            },
            {
                "symbol": "ETHUSDT",
                "contractType": "PERPETUAL",
                "status": "TRADING",
                "pricePrecision": 2,
                "quantityPrecision": 3,
                "triggerProtect": "0.05",
                "filters": [
                    {"filterType": "PRICE_FILTER", "minPrice": "39.86", "maxPrice": "306177", "tickSize": "0.01"},
                    {"filterType": "LOT_SIZE", "minQty": "0.001", "maxQty": "10000", "stepSize": "0.001"},
                    {"filterType": "MARKET_LOT_SIZE", "minQty": "0.001", "maxQty": "2000", "stepSize": "0.001"},
                    {"filterType": "MIN_NOTIONAL", "notional": "20"},
                ],
            },
            {
                "symbol": "SOLUSDT",
                "contractType": "PERPETUAL",
                "status": "TRADING",
                "pricePrecision": 3,
                "quantityPrecision": 1,
                "triggerProtect": "0.05",
                "filters": [
                    {"filterType": "PRICE_FILTER", "minPrice": "1.000", "maxPrice": "10000", "tickSize": "0.01"},
                    {"filterType": "LOT_SIZE", "minQty": "0.1", "maxQty": "100000", "stepSize": "0.1"},
                    {"filterType": "MARKET_LOT_SIZE", "minQty": "0.1", "maxQty": "5000", "stepSize": "0.1"},
                    {"filterType": "MIN_NOTIONAL", "notional": "5"},
                ],
            },
            {
                "symbol": "BTCUSDT_261225",
                "contractType": "CURRENT_QUARTER",
                "status": "TRADING",
                "pricePrecision": 2,
                "quantityPrecision": 3,
                "filters": [
                    {"filterType": "PRICE_FILTER", "minPrice": "1", "maxPrice": "1000000", "tickSize": "0.1"},
                    {"filterType": "LOT_SIZE", "minQty": "0.001", "maxQty": "1000", "stepSize": "0.001"},
                    {"filterType": "MIN_NOTIONAL", "notional": "5"},
                ],
            },
        ]
    }


@pytest.fixture
def exchange_info_cache() -> ExchangeInfoCache:
    cache = ExchangeInfoCache()
    cache.load_from_exchange_info(sample_exchange_info_payload())
    return cache
