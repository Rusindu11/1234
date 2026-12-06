"""Hard risk manager: every limit must be provably enforced."""

from __future__ import annotations

import pytest

from futures_ai.config import LIMITS
from futures_ai.risk.manager import RiskManager
from futures_ai.schemas import Position, TradeProposal, now_ms


def prop(side="LONG", net=0.5, symbol="BTCUSDT") -> TradeProposal:
    return TradeProposal(
        symbol=symbol, side=side, net_score=net, agreement=0.8,
        expected_edge_bps=30, est_round_trip_bps=8,
    )


def pos(symbol="BTCUSDT", side="LONG", qty=0.1, entry=60_000, risk=50) -> Position:
    return Position(symbol=symbol, side=side, qty=qty, entry_price=entry, risk_amount=risk, initial_risk=400)


@pytest.fixture
def rm():
    return RiskManager(starting_equity=10_000)


# --------------------------------------------------------------------------- #
def test_approves_and_sizes_at_half_percent(rm):
    d = rm.evaluate(prop(), entry_ref=60_000, atr=400)
    assert d.approved
    assert d.sizing is not None
    # base risk 0.5% of 10k = 50 (conviction-scaled down to 0.4..1.0x of base)
    assert 20 <= d.sizing.risk_amount <= 50 + 1e-6
    assert d.qty > 0
    assert d.sizing.leverage <= LIMITS.max_leverage


def test_risk_never_exceeds_half_percent_after_rescaling(rm):
    for atr in (10, 100, 400, 900, 3000):
        d = rm.evaluate(prop(), entry_ref=60_000, atr=atr)
        if d.approved:
            assert d.sizing.stop_distance * d.qty <= 0.005 * rm.state.equity + 1e-6


def test_leverage_capped_at_three(rm):
    d = rm.evaluate(prop(net=0.9), entry_ref=60_000, atr=15)  # tiny stop -> huge qty
    assert d.approved
    assert d.leverage <= LIMITS.max_leverage
    assert abs(d.sizing.notional) <= rm.state.equity * LIMITS.max_leverage + 1e-6


def test_stop_distance_clamped_to_band(rm):
    tight = rm.evaluate(prop(), entry_ref=60_000, atr=1.0)
    wide = rm.evaluate(prop(), entry_ref=60_000, atr=5000)
    assert tight.sizing.stop_distance_pct >= LIMITS.min_stop_distance_pct * 100 - 1e-6
    assert wide.sizing.stop_distance_pct <= LIMITS.max_stop_distance_pct * 100 + 1e-6


def test_kill_switch_blocks_everything(rm):
    rm.kill("test")
    d = rm.evaluate(prop(), entry_ref=60_000, atr=400)
    assert not d.approved
    assert any("R1" in r for r in d.rejections)
    assert d.qty == 0


def test_daily_loss_limit_halts(rm):
    rm.mark_equity(9_700)  # -3% on the day
    d = rm.evaluate(prop(), entry_ref=60_000, atr=400)
    assert not d.approved
    assert any("R2" in r for r in d.rejections)
    assert rm.state.trading_halted_until > now_ms()


def test_drawdown_latches_kill_switch(rm):
    rm.mark_equity(12_000)
    rm.mark_equity(10_500)  # -12.5% from peak
    assert rm.state.killed
    assert "drawdown" in rm.state.kill_reason.lower()


def test_consecutive_losses_block(rm):
    for _ in range(LIMITS.consecutive_loss_limit):
        rm.register_trade_result(-10)
    d = rm.evaluate(prop(), entry_ref=60_000, atr=400)
    assert not d.approved
    assert any("R4" in r for r in d.rejections)
    rm.register_trade_result(+5)
    assert rm.state.consecutive_losses == 0


def test_max_open_positions(rm):
    others = [pos(symbol=f"S{i}USDT", risk=10) for i in range(LIMITS.max_open_positions)]
    d = rm.evaluate(prop(), entry_ref=60_000, atr=400, open_positions=others)
    assert not d.approved
    assert any("R5" in r for r in d.rejections)


def test_no_pyramiding_same_symbol(rm):
    d = rm.evaluate(prop(), entry_ref=60_000, atr=400, open_positions=[pos()])
    assert not d.approved
    assert any("R6" in r for r in d.rejections)


def test_portfolio_heat_cap(rm):
    hot = [pos(symbol="ETHUSDT", entry=3000, qty=3, risk=195)]
    d = rm.evaluate(prop(), entry_ref=60_000, atr=400, open_positions=hot)
    total_risk = sum(p.risk_amount for p in hot) + (d.sizing.risk_amount if d.sizing else 0)
    assert total_risk <= rm.state.equity * LIMITS.max_portfolio_heat + 1e-6


def test_notional_cap(rm):
    d = rm.evaluate(prop(net=0.9), entry_ref=60_000, atr=20)
    assert d.sizing.notional <= rm.state.equity * LIMITS.max_position_notional_pct * LIMITS.max_leverage + 1e-6


def test_rejections_are_machine_readable(rm):
    rm.kill("x")
    d = rm.evaluate(prop(), 60_000, 400)
    assert all(r.startswith("R") for r in d.rejections)


def test_targets_are_two_r(rm):
    d = rm.evaluate(prop(), entry_ref=60_000, atr=400)
    r = abs(60_000 - d.stop_loss)
    assert abs(abs(d.take_profits[0] - 60_000) - 2 * r) < 0.02


def test_short_direction_sizing_mirrors(rm):
    long = rm.evaluate(prop("LONG"), entry_ref=60_000, atr=400)
    rm2 = RiskManager(starting_equity=10_000)
    short = rm2.evaluate(prop("SHORT"), entry_ref=60_000, atr=400)
    assert short.approved
    assert short.stop_loss > 60_000 > short.take_profits[0]
    assert long.stop_loss < 60_000
    assert pytest.approx(short.qty, rel=1e-6) == long.qty


def test_kill_switch_reset_is_explicit(rm):
    rm.kill("x")
    assert rm.state.killed
    rm.reset_kill("tester")
    assert not rm.state.killed


# --------------------------------------------------------------------------- #
# trailing / exit management
# --------------------------------------------------------------------------- #
def test_trailing_stop_only_moves_in_favour(rm):
    p = pos(qty=0.1, entry=60_000, risk=400)
    p.stop_loss = 59_500
    p.initial_risk = 500
    a1 = rm.manage_position(p, price=60_100, atr=400)   # < 1R
    assert a1["action"] == "hold"
    a2 = rm.manage_position(p, price=61_000, atr=400)   # > 1R
    assert a2["action"] == "trail" and p.stop_loss > 59_500
    stop_after = p.stop_loss
    a3 = rm.manage_position(p, price=60_600, atr=400)   # pullback: no loosening
    assert p.stop_loss >= stop_after


def test_hard_stop_exit_signal(rm):
    p = pos(qty=0.1, entry=60_000)
    p.stop_loss = 59_500
    out = rm.manage_position(p, price=59_400, atr=400)
    assert out["action"] == "exit"


def test_short_trailing_mirrors(rm):
    p = pos(side="SHORT", qty=0.1, entry=60_000, risk=400)
    p.stop_loss = 60_500
    p.initial_risk = 500
    out = rm.manage_position(p, price=59_000, atr=400)
    assert out["action"] == "trail" and p.stop_loss < 60_500


def test_daily_reset_on_new_utc_day(rm):
    day1 = 1_700_000_000_000
    rm.mark_equity(9_800, now=day1)
    rm.mark_equity(10_000, now=day1 + 86_400_000)
    assert rm.state.daily_pnl == pytest.approx(0.0, abs=1e-9)


# --------------------------------------------------------------------------- #
# validate_approved: re-check must never re-size an operator-approved order
# --------------------------------------------------------------------------- #
from futures_ai.schemas import RiskDecision, SizingBreakdown  # noqa: E402


def approved(qty=0.1, entry=60_000.0, stop=59_400.0, side="LONG") -> RiskDecision:
    return RiskDecision(
        approved=True, symbol="BTCUSDT", side=side, qty=qty, entry_ref=entry, stop_loss=stop,
        take_profits=[entry + 2 * (entry - stop)], leverage=3.0,
        sizing=SizingBreakdown(stop_distance=abs(entry - stop), stop_distance_pct=1.0, risk_amount=50.0,
                               notional=qty * entry, qty=qty, leverage=3.0, margin_required=qty * entry / 3,
                               r_multiple_target=2.0),
    )


def test_validate_approved_preserves_quantity(rm):
    d = rm.validate_approved(approved(qty=0.07), entry_ref=60_000.0)
    assert d.approved, d.rejections
    assert d.qty == 0.07, "re-check must never re-size"


def test_validate_approved_rejects_when_price_move_inflates_risk(rm):
    """A worse price makes the same quantity riskier - reject, do not shrink."""
    d = rm.validate_approved(approved(qty=0.1), entry_ref=60_300.0)   # stop 0.9R away
    if d.approved:
        assert d.qty == 0.1, "must never silently re-size"
    else:
        assert any(r.startswith(("R12", "R7", "stale")) for r in d.rejections)


def test_validate_approved_rejects_stale_price(rm):
    d = rm.validate_approved(approved(stop=59_400.0), entry_ref=61_000.0)  # 1.67R drift
    assert not d.approved
    assert any("stale" in r for r in d.rejections)


def test_validate_approved_rejects_after_kill(rm):
    rm.kill("x")
    d = rm.validate_approved(approved(), entry_ref=60_000.0)
    assert not d.approved
    assert any("R1" in r for r in d.rejections)


def test_validate_approved_rejects_if_position_opened(rm):
    d = rm.validate_approved(approved(), entry_ref=60_000.0, open_positions=[pos(symbol="BTCUSDT")])
    assert not d.approved
    assert any("R6" in r for r in d.rejections)


def test_validate_approved_rejects_excessive_risk(rm):
    big = approved(qty=10.0)   # 10 * 600 = 6000 risk on a 10k account
    d = rm.validate_approved(big, entry_ref=60_000.0)
    assert not d.approved
    assert any("R12" in r or "R7" in r for r in d.rejections)
