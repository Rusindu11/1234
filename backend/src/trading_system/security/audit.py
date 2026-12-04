"""Append-only SHA-256 hash-chained audit log for security and compliance."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any

from pydantic import BaseModel


class AuditEntry(BaseModel):
    seq: int
    timestamp: datetime
    actor: str
    action: str
    resource: str
    payload: dict[str, Any]
    prev_hash: str
    entry_hash: str


class AuditLog:
    """Tamper-evident append-only audit log using a SHA-256 hash chain."""

    GENESIS_HASH = "0" * 64

    def __init__(self) -> None:
        self._entries: list[AuditEntry] = []

    @staticmethod
    def _compute_hash(
        seq: int,
        timestamp_iso: str,
        actor: str,
        action: str,
        resource: str,
        payload: dict[str, Any],
        prev_hash: str,
    ) -> str:
        canonical = json.dumps(
            {
                "seq": seq,
                "timestamp": timestamp_iso,
                "actor": actor,
                "action": action,
                "resource": resource,
                "payload": payload,
                "prev_hash": prev_hash,
            },
            sort_keys=True,
            separators=(",", ":"),
            default=str,
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def append(
        self,
        actor: str,
        action: str,
        resource: str,
        payload: dict[str, Any] | None = None,
    ) -> AuditEntry:
        seq = len(self._entries) + 1
        ts = datetime.now(timezone.utc)
        prev_hash = self._entries[-1].entry_hash if self._entries else self.GENESIS_HASH
        body = payload or {}
        entry_hash = self._compute_hash(seq, ts.isoformat(), actor, action, resource, body, prev_hash)
        entry = AuditEntry(
            seq=seq,
            timestamp=ts,
            actor=actor,
            action=action,
            resource=resource,
            payload=body,
            prev_hash=prev_hash,
            entry_hash=entry_hash,
        )
        self._entries.append(entry)
        return entry

    def verify_chain(self) -> tuple[bool, str]:
        prev = self.GENESIS_HASH
        for idx, entry in enumerate(self._entries, start=1):
            if entry.seq != idx:
                return False, f"Sequence break at entry {idx}"
            if entry.prev_hash != prev:
                return False, f"Prev hash mismatch at seq {idx}"
            expected = self._compute_hash(
                entry.seq,
                entry.timestamp.isoformat(),
                entry.actor,
                entry.action,
                entry.resource,
                entry.payload,
                entry.prev_hash,
            )
            if entry.entry_hash != expected:
                return False, f"Hash tampered at seq {idx}"
            prev = entry.entry_hash
        return True, f"Valid chain ({len(self._entries)} entries)"

    def entries(self) -> list[AuditEntry]:
        return list(self._entries)

    def list_entries(self, limit: int = 100) -> list[AuditEntry]:
        return list(self._entries[-limit:])
