"""Backend-enforced Go-Live Gate (Section 9) with 2-week 10% capital ramp cap and invalidation on major changes."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from pydantic import BaseModel

REQUIRED_CONFIRMATION_PHRASE = "I can afford to lose this capital."


class GoLiveEvidence(BaseModel):
    # 1. Testnet soak
    testnet_days: float = 0.0
    testnet_trades: int = 0
    testnet_sharpe: float = 0.0
    testnet_profit_factor: float = 0.0
    testnet_max_drawdown_pct: float = 100.0
    # 2. Shadow mode on live feed
    shadow_days: float = 0.0
    shadow_sharpe: float = 0.0
    shadow_profit_factor: float = 0.0
    # 3. 90-day Purged-CV backtest + Monte Carlo + Stress tests
    backtest_days: int = 0
    backtest_purged_cv: bool = False
    backtest_realistic_costs: bool = False
    backtest_sharpe: float = 0.0
    monte_carlo_p5_ratio: float = 0.0
    stress_flash_crash_passed: bool = False
    stress_funding_spike_passed: bool = False
    stress_exchange_gap_passed: bool = False
    # 4. Reliability drills
    reconciler_kill9_restarts_passed: int = 0  # must be >= 3
    kill_switch_tested: bool = False
    emergency_panel_tested: bool = False
    deadman_switch_tested: bool = False
    # 5. Security & risk
    api_key_check_passed: bool = False
    daily_loss_limit_pct: float = 2.0
    # 6. Explicit human acknowledgement
    confirmation_phrase: str = ""


class GoLiveGateStatus(BaseModel):
    unlocked: bool
    checks: dict[str, bool]
    failed_checks: list[str]
    unlocked_at: datetime | None = None
    ramp_cap_active: bool = False
    ramp_cap_ratio: float = 1.0
    effective_live_capital_cap_usdt: float = 0.0
    invalidation_reason: str | None = None


class GoLiveGate:
    """Strictly locks LIVE mode until EVERY Section 9 requirement passes.

    After unlock:
    - First 14 days are backend-capped at 10% of intended capital.
    - Any model promotion or major config change immediately re-locks LIVE until re-verified.
    """

    def __init__(self) -> None:
        self.evidence = GoLiveEvidence()
        self._unlocked: bool = False
        self._unlocked_at: datetime | None = None
        self._invalidation_reason: str | None = None

    def update_evidence(self, updates: dict[str, Any]) -> GoLiveEvidence:
        merged = {**self.evidence.model_dump(), **updates}
        self.evidence = GoLiveEvidence(**merged)
        return self.evidence

    def invalidate(self, reason: str) -> None:
        """Re-lock LIVE after any model or major config change."""
        self._unlocked = False
        self._unlocked_at = None
        self._invalidation_reason = reason

    @staticmethod
    def _within_25pct(shadow_val: float, testnet_val: float) -> bool:
        if testnet_val <= 0:
            return False
        return abs(shadow_val - testnet_val) / abs(testnet_val) <= 0.25

    def evaluate_checks(self, daily_loss_limit_pct: float | None = None) -> dict[str, bool]:
        e = self.evidence
        dll = daily_loss_limit_pct if daily_loss_limit_pct is not None else e.daily_loss_limit_pct
        return {
            "testnet_duration_14d": e.testnet_days >= 14.0,
            "testnet_trades_200": e.testnet_trades >= 200,
            "testnet_sharpe_gt_1": e.testnet_sharpe > 1.0,
            "testnet_pf_gt_1_3": e.testnet_profit_factor > 1.3,
            "testnet_dd_lt_15pct": e.testnet_max_drawdown_pct < 15.0,
            "shadow_duration_5d": e.shadow_days >= 5.0,
            "shadow_within_25pct_testnet": (
                self._within_25pct(e.shadow_sharpe, e.testnet_sharpe)
                and self._within_25pct(e.shadow_profit_factor, e.testnet_profit_factor)
            ),
            "backtest_90d_purged_cv_costs": (
                e.backtest_days >= 90 and e.backtest_purged_cv and e.backtest_realistic_costs
            ),
            "backtest_sharpe_gt_1": e.backtest_sharpe > 1.0,
            "monte_carlo_p5_gt_85pct": e.monte_carlo_p5_ratio > 0.85,
            "stress_tests_passed": (
                e.stress_flash_crash_passed
                and e.stress_funding_spike_passed
                and e.stress_exchange_gap_passed
            ),
            "reconciler_kill9_3x": e.reconciler_kill9_restarts_passed >= 3,
            "safety_drills_passed": (
                e.kill_switch_tested and e.emergency_panel_tested and e.deadman_switch_tested
            ),
            "api_key_check_passed": e.api_key_check_passed,
            "daily_loss_limit_le_2pct": dll <= 2.0,
            "confirmation_phrase_exact": e.confirmation_phrase.strip() == REQUIRED_CONFIRMATION_PHRASE,
        }

    def attempt_unlock(
        self,
        *,
        daily_loss_limit_pct: float,
        now: datetime | None = None,
    ) -> GoLiveGateStatus:
        checks = self.evaluate_checks(daily_loss_limit_pct=daily_loss_limit_pct)
        failed = [k for k, v in checks.items() if not v]
        if not failed:
            self._unlocked = True
            self._unlocked_at = now or datetime.now(timezone.utc)
            self._invalidation_reason = None
        else:
            self._unlocked = False
        return self.status(intended_capital_usdt=100.0, daily_loss_limit_pct=daily_loss_limit_pct, now=now)

    def effective_capital_cap(self, intended_capital_usdt: float, now: datetime | None = None) -> tuple[bool, float, float]:
        """During first 14 days after unlock, enforce hard 10% cap of intended capital."""
        if not self._unlocked or self._unlocked_at is None:
            return False, 0.0, 0.0
        ts = now or datetime.now(timezone.utc)
        if ts < self._unlocked_at + timedelta(days=14):
            return True, 0.10, round(intended_capital_usdt * 0.10, 4)
        return False, 1.0, round(intended_capital_usdt, 4)

    def status(
        self,
        *,
        intended_capital_usdt: float,
        daily_loss_limit_pct: float | None = None,
        now: datetime | None = None,
    ) -> GoLiveGateStatus:
        checks = self.evaluate_checks(daily_loss_limit_pct=daily_loss_limit_pct)
        failed = [k for k, v in checks.items() if not v]
        if failed:
            self._unlocked = False
        ramp_active, ratio, cap_usdt = self.effective_capital_cap(intended_capital_usdt, now=now)
        return GoLiveGateStatus(
            unlocked=self._unlocked,
            checks=checks,
            failed_checks=failed,
            unlocked_at=self._unlocked_at,
            ramp_cap_active=ramp_active,
            ramp_cap_ratio=ratio,
            effective_live_capital_cap_usdt=cap_usdt,
            invalidation_reason=self._invalidation_reason,
        )
