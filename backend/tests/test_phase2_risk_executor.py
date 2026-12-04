"""Phase 2 tests: Risk Manager, Kill Switch, BinanceExecutor safe SL replacement, SimulatedExecutor, ApprovalQueue."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
import httpx
import pytest

from trading_system.binance.client import BinanceFuturesClient
from trading_system.binance.filters import ExchangeInfoCache
from trading_system.config import ConfigManager, RiskAndTradingConfig
from trading_system.domain.enums import ApprovalStatus, Regime, RejectionCode, SignalDirection
from trading_system.domain.models import AccountState, Candle, Position, TradeSignal
from trading_system.execution.approval_queue import ApprovalQueue
from trading_system.execution.binance_executor import BinanceExecutor
from trading_system.execution.simulated_executor import SimulatedExecutor
from trading_system.risk.kill_switch import KillSwitch
from trading_system.risk.manager import RiskManager


def _make_signal(
    symbol: str = "ETHUSDT",
    direction: SignalDirection = SignalDirection.LONG,
    entry: float = 3000.0,
    sl: float = 2940.0,
    tp: float = 3180.0,
    atr: float = 30.0,
    regime: Regime = Regime.TRENDING,
    size_mult: float = 1.0,
) -> TradeSignal:
    return TradeSignal(
        signal_id="sig_001",
        symbol=symbol,
        direction=direction,
        entry_price=entry,
        stop_loss=sl,
        take_profit=tp,
        atr=atr,
        confidence=0.80,
        expected_edge_bps=40.0,
        estimated_cost_bps=12.0,
        regime=regime,
        size_multiplier=size_mult,
    )


def _make_account(equity: float = 10000.0, margin_ratio: float = 0.1) -> AccountState:
    return AccountState(
        equity_usdt=equity,
        available_balance_usdt=equity,
        margin_ratio=margin_ratio,
        day_start_equity_usdt=equity,
        peak_equity_usdt=equity,
    )


def test_atr_position_sizing_and_ai_cannot_scale_up(exchange_info_cache: ExchangeInfoCache) -> None:
    ks = KillSwitch()
    rm = RiskManager(kill_switch=ks, exchange_info=exchange_info_cache)
    cfg = RiskAndTradingConfig(risk_per_trade_pct=0.5, atr_stop_multiplier=2.0, leverage_cap=3)
    acct = _make_account(equity=10000.0)
    # AI attempts to pass size_multiplier=5.0 -> Risk Manager MUST cap multiplier at 1.0!
    sig = _make_signal(entry=3000.0, sl=2940.0, atr=30.0, size_mult=5.0)
    dec = rm.evaluate_entry(sig, acct, {}, cfg)
    assert dec.approved
    # risk$ = 10000 * 0.5% = 50 USDT; k*ATR = 2*30 = 60 -> raw qty = 50/60 = 0.8333 -> floored 0.833
    assert dec.quantity == Decimal("0.833")
    assert dec.risk_usdt <= 50.0 + 1e-6


def test_daily_loss_and_max_drawdown_kill_switches(exchange_info_cache: ExchangeInfoCache) -> None:
    ks = KillSwitch()
    rm = RiskManager(kill_switch=ks, exchange_info=exchange_info_cache)
    cfg = RiskAndTradingConfig(daily_loss_limit_pct=2.0, max_drawdown_pct=10.0)

    # 2.5% daily loss -> kill switch active for the day
    acct = AccountState(
        equity_usdt=9750.0,
        available_balance_usdt=9750.0,
        day_start_equity_usdt=10000.0,
        peak_equity_usdt=10000.0,
    )
    dec = rm.evaluate_entry(_make_signal(), acct, {}, cfg)
    assert not dec.approved
    assert dec.rejection_code == RejectionCode.DAILY_LOSS_LIMIT
    assert ks.status().active

    # 11% drawdown -> full stop requiring manual re-arm
    acct_dd = AccountState(
        equity_usdt=8900.0,
        available_balance_usdt=8900.0,
        day_start_equity_usdt=9000.0,
        peak_equity_usdt=10000.0,
    )
    ks2 = KillSwitch()
    rm2 = RiskManager(kill_switch=ks2, exchange_info=exchange_info_cache)
    dec2 = rm2.evaluate_entry(_make_signal(), acct_dd, {}, cfg)
    assert not dec2.approved
    assert dec2.rejection_code == RejectionCode.MAX_DRAWDOWN_STOP
    assert ks2.status().requires_manual_rearm


def test_liquidation_guard_and_margin_ratio_guard(exchange_info_cache: ExchangeInfoCache) -> None:
    ks = KillSwitch()
    rm = RiskManager(kill_switch=ks, exchange_info=exchange_info_cache)
    cfg = RiskAndTradingConfig(leverage_cap=5, risk_per_trade_pct=0.5)
    acct = _make_account(equity=10000.0)

    # At 5x leverage, liq distance ~ 19.5% of entry (~585). If SL distance = 350 -> 2x SL = 700 > 585 -> REJECT!
    wide_sl_sig = _make_signal(entry=3000.0, sl=2650.0, atr=175.0)
    dec = rm.evaluate_entry(wide_sl_sig, acct, {}, cfg)
    assert not dec.approved
    assert dec.rejection_code == RejectionCode.LIQUIDATION_GUARD

    # Margin ratio > 60% -> REJECT!
    high_margin_acct = _make_account(equity=10000.0, margin_ratio=0.65)
    dec_mr = rm.evaluate_entry(_make_signal(), high_margin_acct, {}, cfg)
    assert not dec_mr.approved
    assert dec_mr.rejection_code == RejectionCode.MARGIN_RATIO_HIGH


def test_correlation_cluster_cap_and_scale_in_rules(exchange_info_cache: ExchangeInfoCache) -> None:
    ks = KillSwitch()
    rm = RiskManager(kill_switch=ks, exchange_info=exchange_info_cache)
    cfg = RiskAndTradingConfig(correlation_cluster_cap_pct=100.0, max_net_exposure_pct=200.0)
    acct = _make_account(equity=10000.0)

    # Existing BTCUSDT long already using 9000 notional (90% of equity) in BTC_CLUSTER
    existing = {
        "BTCUSDT": Position(
            position_id="p1",
            symbol="BTCUSDT",
            side=SignalDirection.LONG,
            quantity=Decimal("0.15"),
            initial_quantity=Decimal("0.15"),
            entry_price=60000.0,
            mark_price=60000.0,
            liquidation_price=40000.0,
            leverage=3,
            isolated_margin=3000.0,
            stop_loss=58800.0,
            take_profit=63600.0,
            unrealized_pnl=-100.0,
        )
    }
    # Adding ETHUSDT (same BTC_CLUSTER) ~2500 notional pushes cluster to 115% > 100% -> REJECT
    dec_cluster = rm.evaluate_entry(_make_signal(symbol="ETHUSDT"), acct, existing, cfg)
    assert not dec_cluster.approved
    assert dec_cluster.rejection_code == RejectionCode.CORRELATION_CLUSTER_CAP

    # Scale-in on BTCUSDT while in loss -> REJECT
    dec_scale_loss = rm.evaluate_entry(
        _make_signal(symbol="BTCUSDT", entry=60000.0, sl=59000.0, tp=63000.0, atr=500.0),
        acct,
        existing,
        cfg,
    )
    assert not dec_scale_loss.approved
    assert dec_scale_loss.rejection_code == RejectionCode.SCALE_IN_NOT_IN_PROFIT

    # Pyramid against initial direction (SHORT while LONG open) -> REJECT
    dec_against = rm.evaluate_entry(
        _make_signal(symbol="BTCUSDT", direction=SignalDirection.SHORT, entry=60000.0, sl=61000.0, tp=57000.0, atr=500.0),
        acct,
        existing,
        cfg,
    )
    assert not dec_against.approved
    assert dec_against.rejection_code == RejectionCode.NO_PYRAMID_AGAINST_TREND


def test_partial_exits_and_atr_trailing_and_black_swan(exchange_info_cache: ExchangeInfoCache) -> None:
    ks = KillSwitch()
    rm = RiskManager(kill_switch=ks, exchange_info=exchange_info_cache)
    cfg = RiskAndTradingConfig(atr_stop_multiplier=2.0, atr_trail_multiplier=1.5)

    pos = Position(
        position_id="p1",
        symbol="ETHUSDT",
        side=SignalDirection.LONG,
        quantity=Decimal("1.000"),
        initial_quantity=Decimal("1.000"),
        entry_price=3000.0,
        mark_price=3060.0,
        liquidation_price=2100.0,
        leverage=3,
        isolated_margin=1000.0,
        stop_loss=2940.0,  # 1R = 60
        take_profit=3180.0,
        atr_at_entry=30.0,
    )
    # At +1R (3060) -> PARTIAL_TP1 (33% = 0.330) + breakeven SL + trail
    actions_1r = rm.evaluate_position_management(pos, current_price=3065.0, current_atr=30.0, cfg=cfg)
    assert any(a.action == "PARTIAL_TP1" and a.reduce_qty == Decimal("0.330") and a.new_stop_loss == 3000.0 for a in actions_1r)

    pos.partial_tp1_hit = True
    pos.quantity = Decimal("0.670")
    pos.stop_loss = 3000.0
    # At +2R (3125) -> PARTIAL_TP2 (0.330) + TRAIL_SL (3125 - 45 = 3080 > 3000)
    actions_2r = rm.evaluate_position_management(pos, current_price=3125.0, current_atr=30.0, cfg=cfg)
    assert any(a.action == "PARTIAL_TP2" and a.reduce_qty == Decimal("0.330") for a in actions_2r)
    assert any(a.action == "TRAIL_SL" and a.new_stop_loss == pytest.approx(3080.0) for a in actions_2r)

    # Black-swan playbook
    pb = rm.black_swan_playbook({"ETHUSDT": pos})
    assert pb["kill_switch_minutes"] == 30
    assert ks.status().active
    assert len(pb["reduction_orders"]) == 1
    assert pb["reduction_orders"][0]["reduce_only"] is True


@pytest.mark.asyncio
async def test_binance_executor_places_new_sl_before_canceling_old(exchange_info_cache: ExchangeInfoCache) -> None:
    event_order: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path == "/fapi/v1/algoOrder":
            event_order.append("PLACE_NEW_SL")
            return httpx.Response(200, json={"algoId": 9002, "algoStatus": "NEW"})
        if request.method == "DELETE" and request.url.path == "/fapi/v1/algoOrder":
            event_order.append("CANCEL_OLD_SL")
            return httpx.Response(200, json={"algoStatus": "CANCELED"})
        return httpx.Response(200, json={})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="https://testnet.binancefuture.com") as hc:
        client = BinanceFuturesClient(
            base_url="https://testnet.binancefuture.com",
            api_key="k",
            api_secret="s",
            exchange_info=exchange_info_cache,
            http_client=hc,
        )
        ex = BinanceExecutor(client=client, config_manager=ConfigManager(), positions={})
        pos = Position(
            position_id="p_live_1",
            symbol="ETHUSDT",
            side=SignalDirection.LONG,
            quantity=Decimal("0.500"),
            initial_quantity=Decimal("0.500"),
            entry_price=3000.0,
            mark_price=3060.0,
            liquidation_price=2100.0,
            leverage=3,
            isolated_margin=500.0,
            stop_loss=2940.0,
            take_profit=3180.0,
            sl_client_order_id="old_sl_cid",
        )
        await ex.replace_stop_loss(pos, 3000.0)
        assert event_order == ["PLACE_NEW_SL", "CANCEL_OLD_SL"]
        assert pos.stop_loss == 3000.0
        assert pos.sl_client_order_id != "old_sl_cid"


@pytest.mark.asyncio
async def test_simulated_executor_and_approval_queue() -> None:
    acct = _make_account(equity=10000.0)
    sim = SimulatedExecutor(account=acct, maker_fee_rate=0.0002, taker_fee_rate=0.0005, slippage_bps=2.0)
    sig = _make_signal(entry=3000.0, sl=2940.0, tp=3120.0)

    pos, recs = await sim.open_position(sig, Decimal("0.500"), leverage=3, manual_approved=True)
    assert len(recs) == 3
    assert "ETHUSDT" in sim.positions

    # Apply funding
    cost = sim.apply_funding("ETHUSDT", 0.0001)
    assert cost > 0

    # Candle hits TP
    candle = Candle(
        symbol="ETHUSDT",
        interval="5m",
        open_time=1_700_000_000_000,
        close_time=1_700_000_300_000,
        open=3010.0,
        high=3130.0,
        low=2990.0,
        close=3110.0,
        volume=100.0,
    )
    closed = await sim.on_candle_update(candle)
    assert closed is not None
    assert closed.exit_reason == "TAKE_PROFIT"
    assert closed.net_pnl_usdt > 0
    assert closed.fees_usdt > 0
    assert closed.funding_usdt > 0

    # ApprovalQueue expiry + override stats
    q = ApprovalQueue()
    t0 = datetime(2026, 12, 4, 12, 0, 0, tzinfo=timezone.utc)
    item = q.enqueue(signal=sig, proposed_qty=Decimal("0.5"), risk_usdt=30.0, notional_usdt=1500.0, leverage=3, timeout_seconds=60, now=t0)
    assert len(q.list_pending(now=t0 + timedelta(seconds=30))) == 1
    expired = q.sweep_expired(now=t0 + timedelta(seconds=61))
    assert len(expired) == 1
    assert expired[0].status == ApprovalStatus.EXPIRED
    stats = q.override_stats(sim.closed_trades)
    assert stats["decision_counts"]["EXPIRED"] == 1
    assert stats["manual_approved_outcomes"]["count"] == 1
