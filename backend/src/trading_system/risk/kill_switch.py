"""Kill switch state machine: daily loss halt, max drawdown full stop (manual re-arm), black-swan 30m pause."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone


@dataclass
class KillSwitchStatus:
    active: bool
    reason: str | None = None
    requires_manual_rearm: bool = False
    expires_at: datetime | None = None
    triggered_at: datetime | None = None
    entries_paused_recovery: bool = False


class KillSwitch:
    """Hard trading halt controller that AI agents cannot disable."""

    def __init__(self) -> None:
        self._active = False
        self._reason: str | None = None
        self._requires_manual_rearm = False
        self._expires_at: datetime | None = None
        self._triggered_at: datetime | None = None
        self._entries_paused_recovery = False

    def trigger_daily_loss(self, daily_loss_pct: float, limit_pct: float, now: datetime | None = None) -> None:
        ts = now or datetime.now(timezone.utc)
        next_midnight = (ts + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
        self._active = True
        self._reason = f"Daily loss limit reached ({daily_loss_pct:.2f}% >= {limit_pct:.2f}%)"
        self._triggered_at = ts
        # Daily halt lasts until next UTC day unless escalated by drawdown
        if not self._requires_manual_rearm:
            self._expires_at = next_midnight

    def trigger_max_drawdown(self, drawdown_pct: float, limit_pct: float, now: datetime | None = None) -> None:
        ts = now or datetime.now(timezone.utc)
        self._active = True
        self._reason = f"Max drawdown stop reached ({drawdown_pct:.2f}% >= {limit_pct:.2f}%)"
        self._requires_manual_rearm = True
        self._expires_at = None
        self._triggered_at = ts

    def trigger_black_swan(self, reason: str = "Black-swan anomaly detected", minutes: int = 30, now: datetime | None = None) -> None:
        ts = now or datetime.now(timezone.utc)
        self._active = True
        self._reason = reason
        self._triggered_at = ts
        if not self._requires_manual_rearm:
            until = ts + timedelta(minutes=minutes)
            if self._expires_at is None or until > self._expires_at:
                self._expires_at = until

    def trigger_manual(self, actor: str, reason: str = "Manual emergency kill switch", now: datetime | None = None) -> None:
        ts = now or datetime.now(timezone.utc)
        self._active = True
        self._reason = f"{reason} (by {actor})"
        self._requires_manual_rearm = True
        self._expires_at = None
        self._triggered_at = ts

    def pause_entries_for_recovery(self, reason: str = "Post-recovery confirmation required") -> None:
        self._entries_paused_recovery = True
        if not self._reason:
            self._reason = reason

    def confirm_recovery_resume(self) -> None:
        self._entries_paused_recovery = False

    def manual_rearm(self, actor: str) -> None:
        self._active = False
        self._reason = None
        self._requires_manual_rearm = False
        self._expires_at = None
        self._triggered_at = None
        self._entries_paused_recovery = False

    def status(self, now: datetime | None = None) -> KillSwitchStatus:
        ts = now or datetime.now(timezone.utc)
        if self._active and not self._requires_manual_rearm and self._expires_at is not None and ts >= self._expires_at:
            self._active = False
            self._reason = None
            self._expires_at = None
            self._triggered_at = None
        return KillSwitchStatus(
            active=self._active or self._entries_paused_recovery,
            reason=self._reason,
            requires_manual_rearm=self._requires_manual_rearm,
            expires_at=self._expires_at,
            triggered_at=self._triggered_at,
            entries_paused_recovery=self._entries_paused_recovery,
        )

    def is_blocked(self, now: datetime | None = None) -> tuple[bool, str | None]:
        st = self.status(now)
        if st.entries_paused_recovery:
            return True, "Entries paused pending operator recovery confirmation"
        return st.active, st.reason
