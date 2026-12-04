"""Phase 9 tests: Go-Live Gate enforcement, 10% 2-week capital ramp cap, and re-gating on model/config changes."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from trading_system.golive.gate import REQUIRED_CONFIRMATION_PHRASE, GoLiveGate


def _passing_evidence() -> dict:
    return {
        "testnet_days": 14.5,
        "testnet_trades": 225,
        "testnet_sharpe": 1.45,
        "testnet_profit_factor": 1.55,
        "testnet_max_drawdown_pct": 8.2,
        "shadow_days": 5.5,
        "shadow_sharpe": 1.35,  # within +/-25% of 1.45
        "shadow_profit_factor": 1.48,  # within +/-25% of 1.55
        "backtest_days": 90,
        "backtest_purged_cv": True,
        "backtest_realistic_costs": True,
        "backtest_sharpe": 1.38,
        "monte_carlo_p5_ratio": 0.91,
        "stress_flash_crash_passed": True,
        "stress_funding_spike_passed": True,
        "stress_exchange_gap_passed": True,
        "reconciler_kill9_restarts_passed": 3,
        "kill_switch_tested": True,
        "emergency_panel_tested": True,
        "deadman_switch_tested": True,
        "api_key_check_passed": True,
        "daily_loss_limit_pct": 2.0,
        "confirmation_phrase": REQUIRED_CONFIRMATION_PHRASE,
    }


def test_golive_gate_locked_by_default_and_rejects_partial_evidence() -> None:
    gate = GoLiveGate()
    st0 = gate.status(intended_capital_usdt=1000.0)
    assert not st0.unlocked
    assert len(st0.failed_checks) > 10

    # Everything passes EXCEPT exact confirmation phrase
    ev = _passing_evidence()
    ev["confirmation_phrase"] = "I accept risk"
    gate.update_evidence(ev)
    st1 = gate.attempt_unlock(daily_loss_limit_pct=2.0)
    assert not st1.unlocked
    assert st1.failed_checks == ["confirmation_phrase_exact"]

    # Everything passes EXCEPT shadow drifted > 25% from testnet
    ev2 = _passing_evidence()
    ev2["shadow_sharpe"] = 0.80
    gate.update_evidence(ev2)
    st2 = gate.attempt_unlock(daily_loss_limit_pct=2.0)
    assert not st2.unlocked
    assert "shadow_within_25pct_testnet" in st2.failed_checks

    # Everything passes EXCEPT daily loss limit > 2%
    gate.update_evidence(_passing_evidence())
    st3 = gate.attempt_unlock(daily_loss_limit_pct=2.5)
    assert not st3.unlocked
    assert "daily_loss_limit_le_2pct" in st3.failed_checks


def test_golive_unlock_2week_10pct_ramp_cap_and_invalidation() -> None:
    gate = GoLiveGate()
    gate.update_evidence(_passing_evidence())
    t0 = datetime(2026, 12, 4, 0, 0, 0, tzinfo=timezone.utc)

    st = gate.attempt_unlock(daily_loss_limit_pct=2.0, now=t0)
    assert st.unlocked is True
    assert st.failed_checks == []

    # Day 1 -> 10% cap strictly enforced (1000 USDT -> 100 USDT cap)
    day1 = gate.status(intended_capital_usdt=1000.0, daily_loss_limit_pct=2.0, now=t0 + timedelta(days=1))
    assert day1.ramp_cap_active is True
    assert day1.ramp_cap_ratio == 0.10
    assert day1.effective_live_capital_cap_usdt == 100.0

    # Day 13 -> still capped at 10%
    day13 = gate.status(intended_capital_usdt=1000.0, daily_loss_limit_pct=2.0, now=t0 + timedelta(days=13))
    assert day13.ramp_cap_active is True
    assert day13.effective_live_capital_cap_usdt == 100.0

    # Day 15 -> full intended capital unlocked
    day15 = gate.status(intended_capital_usdt=1000.0, daily_loss_limit_pct=2.0, now=t0 + timedelta(days=15))
    assert day15.ramp_cap_active is False
    assert day15.ramp_cap_ratio == 1.0
    assert day15.effective_live_capital_cap_usdt == 1000.0

    # Major config/model change immediately invalidates and re-locks LIVE
    gate.invalidate("Promoted challenger model v2.0")
    after_inv = gate.status(intended_capital_usdt=1000.0, daily_loss_limit_pct=2.0, now=t0 + timedelta(days=16))
    assert after_inv.unlocked is False
    assert "v2.0" in (after_inv.invalidation_reason or "")
