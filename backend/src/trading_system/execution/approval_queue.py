"""MANUAL_APPROVAL signal queue with configurable expiry (default 60s), execution-time risk re-check, and override stats."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

from trading_system.domain.enums import ApprovalStatus
from trading_system.domain.models import ClosedTrade, PendingApproval, TradeSignal


class ApprovalQueue:
    """Manages pending manual approvals, auto-expiration, and approval-vs-outcome reporting."""

    def __init__(self) -> None:
        self._items: dict[str, PendingApproval] = {}

    def enqueue(
        self,
        *,
        signal: TradeSignal,
        proposed_qty: Decimal,
        risk_usdt: float,
        notional_usdt: float,
        leverage: int,
        timeout_seconds: int = 60,
        now: datetime | None = None,
    ) -> PendingApproval:
        ts = now or datetime.now(timezone.utc)
        item = PendingApproval(
            approval_id=f"apr_{uuid.uuid4().hex[:12]}",
            signal=signal,
            proposed_qty=proposed_qty,
            risk_usdt=risk_usdt,
            notional_usdt=notional_usdt,
            leverage=leverage,
            status=ApprovalStatus.PENDING,
            created_at=ts,
            expires_at=ts + timedelta(seconds=timeout_seconds),
        )
        self._items[item.approval_id] = item
        return item

    def sweep_expired(self, now: datetime | None = None) -> list[PendingApproval]:
        ts = now or datetime.now(timezone.utc)
        expired: list[PendingApproval] = []
        for item in self._items.values():
            if item.status == ApprovalStatus.PENDING and ts >= item.expires_at:
                item.status = ApprovalStatus.EXPIRED
                item.decided_at = ts
                item.decision_note = "Auto-rejected after expiry"
                expired.append(item)
        return expired

    def get(self, approval_id: str) -> PendingApproval | None:
        self.sweep_expired()
        return self._items.get(approval_id)

    def list_pending(self, now: datetime | None = None) -> list[PendingApproval]:
        self.sweep_expired(now=now)
        return [i for i in self._items.values() if i.status == ApprovalStatus.PENDING]

    def list_all(self, limit: int = 100) -> list[PendingApproval]:
        self.sweep_expired()
        return list(self._items.values())[-limit:]

    def reject(self, approval_id: str, actor: str, note: str = "User rejected", now: datetime | None = None) -> PendingApproval:
        ts = now or datetime.now(timezone.utc)
        self.sweep_expired(now=ts)
        item = self._items.get(approval_id)
        if item is None:
            raise KeyError(f"Approval {approval_id} not found")
        if item.status != ApprovalStatus.PENDING:
            raise ValueError(f"Approval {approval_id} is no longer pending (status={item.status.value})")
        item.status = ApprovalStatus.REJECTED
        item.decided_at = ts
        item.decided_by = actor
        item.decision_note = note
        return item

    def mark_approved(self, approval_id: str, actor: str, now: datetime | None = None) -> PendingApproval:
        ts = now or datetime.now(timezone.utc)
        self.sweep_expired(now=ts)
        item = self._items.get(approval_id)
        if item is None:
            raise KeyError(f"Approval {approval_id} not found")
        if item.status != ApprovalStatus.PENDING:
            raise ValueError(f"Approval {approval_id} is no longer pending (status={item.status.value})")
        item.status = ApprovalStatus.APPROVED
        item.decided_at = ts
        item.decided_by = actor
        return item

    def override_stats(self, closed_trades: list[ClosedTrade]) -> dict[str, Any]:
        """Report approval/rejection/expiry counts and outcome stats for approved vs auto trades."""
        self.sweep_expired()
        counts = {s.value: 0 for s in ApprovalStatus}
        for item in self._items.values():
            counts[item.status.value] += 1

        manual_trades = [t for t in closed_trades if t.manual_approved is True]
        auto_trades = [t for t in closed_trades if t.manual_approved is False]

        def _summary(trades: list[ClosedTrade]) -> dict[str, Any]:
            if not trades:
                return {"count": 0, "win_rate": 0.0, "net_pnl_usdt": 0.0, "avg_r": 0.0}
            wins = sum(1 for t in trades if t.net_pnl_usdt > 0)
            return {
                "count": len(trades),
                "win_rate": round(wins / len(trades), 4),
                "net_pnl_usdt": round(sum(t.net_pnl_usdt for t in trades), 4),
                "avg_r": round(sum(t.r_multiple for t in trades) / len(trades), 4),
            }

        return {
            "decision_counts": counts,
            "manual_approved_outcomes": _summary(manual_trades),
            "auto_executed_outcomes": _summary(auto_trades),
        }
