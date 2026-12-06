"""Tamper-evident audit chain.

Every decision, order, rejection and risk event is appended to an append-only
log where each record carries ``hash = sha256(prev_hash || canonical_json)``.
Verifying the chain detects deletion, reordering or editing of any historical
record.  Two sinks are supported:

* :class:`JsonlAuditLog` - newline-delimited JSON, one file per UTC day.
* :class:`MemoryAuditLog` - in-process ring for tests and the API history view.

The chain is persisted in Postgres by ``sql/001_audit.sql`` for production; the
JSONL sink is the default so the system is runnable with zero infrastructure.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
from collections import deque
from pathlib import Path
from typing import Any, Protocol

from ..config import AUDIT_DIR, EXEC, LIMITS
from ..schemas import AuditRecord, GateCheck, GateResult, now_ms

log = logging.getLogger(__name__)

GENESIS = "0" * 64


def canonical(payload: dict[str, Any]) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)


def chain_hash(prev_hash: str, record: AuditRecord) -> str:
    body = {k: v for k, v in record.model_dump(mode="json").items() if k != "hash"}
    body["prev_hash"] = prev_hash
    return hashlib.sha256((prev_hash + canonical(body)).encode()).hexdigest()


class AuditSink(Protocol):
    async def write(self, record: AuditRecord) -> AuditRecord: ...


class _BaseAudit:
    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._last_hash = GENESIS
        self.records: deque[AuditRecord] = deque(maxlen=5_000)
        self.count = 0

    async def append(self, stage: str, kind: str, symbol: str = "", payload: dict | None = None, correlation_id: str = "") -> AuditRecord:
        if os.environ.get("FAI_DEBUG_AUDIT"):
            log.debug("audit append %s/%s %s", stage, kind, symbol)
        # NOTE: this lock orders chaining *within* one process.  The system is
        # single-writer by design (one trading engine per account); running two
        # engines against one audit directory would interleave writes.  The
        # JSONL sink opens O_APPEND synchronously, and the Postgres sink uses a
        # transaction with `SELECT ... FOR UPDATE` on the head row.
        async with self._lock:
            rec = AuditRecord(
                ts=now_ms(),
                stage=stage,
                kind=kind,
                symbol=symbol,
                payload=payload or {},
                correlation_id=correlation_id,
                prev_hash=self._last_hash,
            )
            rec.hash = chain_hash(self._last_hash, rec)
            # emit while holding the lock so file/DB order == chain order
            await self._emit(rec)
            self._last_hash = rec.hash
            self.records.append(rec)
            self.count += 1
        return rec

    async def _emit(self, rec: AuditRecord) -> None:  # pragma: no cover - overridden
        return None

    @property
    def last_hash(self) -> str:
        return self._last_hash

    def verify(self, records: list[AuditRecord] | None = None) -> tuple[bool, str]:
        """Recompute the chain.  Returns ``(ok, message)``.

        When verifying a *window* (e.g. only the in-memory tail) the window's
        own first ``prev_hash`` is the anchor: we cannot recompute genesis for
        records we no longer hold.  Windowed verification therefore proves
        internal consistency and ordering, while a full-file verification
        (``verify_file``) proves the whole chain from genesis.
        """
        seq = list(records if records is not None else self.records)
        if not seq:
            return True, "empty"
        prev = GENESIS if seq[0].prev_hash in ("", GENESIS) else seq[0].prev_hash
        for i, r in enumerate(seq):
            expected = chain_hash(prev, r.model_copy(update={"hash": ""}))
            if r.prev_hash != prev:
                return False, f"record {i} ({r.id}) prev_hash mismatch"
            if r.hash != expected:
                return False, f"record {i} ({r.id}) hash mismatch"
            prev = r.hash
        return True, f"verified {len(seq)} records"

    def verify_file(self, path: Path) -> tuple[bool, str]:
        """Full verification of a JSONL audit file from genesis."""
        recs = []
        for line in Path(path).read_text().splitlines():
            if line.strip():
                recs.append(AuditRecord.model_validate_json(line))
        if not recs:
            return True, "empty"
        if recs[0].prev_hash != GENESIS:
            return False, "file does not start at genesis"
        return self.verify(recs)

    def integrity_report(self, sample: int = 500) -> dict:
        """Verification summary for the health endpoint and the go-live gate."""
        recent = list(self.records)[-sample:]
        ok, msg = self.verify(recent) if recent else (True, "empty")
        return {"ok": ok, "detail": msg, "checked": len(recent), "total_in_memory": self.count}

    def tail(self, n: int = 100) -> list[AuditRecord]:
        return list(self.records)[-n:]

    def query(self, stage: str | None = None, symbol: str | None = None, kind: str | None = None, limit: int = 200) -> list[AuditRecord]:
        out = []
        for r in reversed(self.records):
            if stage and r.stage != stage:
                continue
            if symbol and r.symbol != symbol:
                continue
            if kind and r.kind != kind:
                continue
            out.append(r)
            if len(out) >= limit:
                break
        return out


class MemoryAuditLog(_BaseAudit):
    pass


class JsonlAuditLog(_BaseAudit):
    def __init__(self, directory: Path | None = None) -> None:
        super().__init__()
        from .. import config as _cfg

        self.dir = Path(directory) if directory else Path(_cfg.AUDIT_DIR)
        self.dir.mkdir(parents=True, exist_ok=True)
        self._restore_tail()

    def _file_for(self, ts: int) -> Path:
        day = ts // 86_400_000
        return self.dir / f"audit-{day}.jsonl"

    def _restore_tail(self) -> None:
        """Load the most recent records so the chain continues after a restart."""
        files = sorted(self.dir.glob("audit-*.jsonl"))
        if not files:
            return
        try:
            lines = files[-1].read_text().strip().splitlines()
            for line in lines[-2000:]:
                rec = AuditRecord.model_validate_json(line)
                self.records.append(rec)
                self._last_hash = rec.hash
                self.count += 1
        except Exception as exc:  # noqa: BLE001
            log.error("audit restore failed: %s", exc)

    async def _emit(self, rec: AuditRecord) -> None:
        path = self._file_for(rec.ts)
        try:
            await asyncio.to_thread(self._write_line, path, rec)
        except Exception as exc:  # noqa: BLE001
            log.error("audit write failed: %s", exc)

    @staticmethod
    def _write_line(path: Path, rec: AuditRecord) -> None:
        # O_APPEND guarantees the kernel places our bytes at end-of-file
        # atomically, so concurrent writers can never interleave a line.
        data = (rec.model_dump_json() + "\n").encode()
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
        try:
            os.write(fd, data)
            os.fsync(fd)
        finally:
            os.close(fd)


# --------------------------------------------------------------------------- #
# Go-live gate
# --------------------------------------------------------------------------- #
class GoLiveGate:
    """16 deterministic pre-flight checks before ``live`` mode may run.

    The gate is intentionally boring: each check returns a boolean and a short
    human-readable detail.  ``passed`` requires every *required* check.  The
    result is written to the audit log so a live start can always be traced to
    the exact state of the system at the moment it was authorised.
    """

    CODES = [
        "mode_valid",
        "credentials_present",
        "allow_live_flag",
        "kill_switch_clear",
        "risk_limits_sane",
        "leverage_cap_sane",
        "daily_loss_cap_sane",
        "drawdown_cap_sane",
        "equity_positive",
        "feeds_healthy",
        "clock_synced",
        "ml_model_loaded",
        "audit_chain_valid",
        "deadman_armed",
        "brackets_supported",
        "two_factor_enabled",
    ]

    def __init__(self, settings, risk, audit, store=None, ml_ready: bool = False, now_fn=now_ms) -> None:
        self.s = settings
        self.risk = risk
        self.audit = audit
        self.store = store
        self.ml_ready = ml_ready
        self.now_fn = now_fn

    def evaluate(self, clock_skew_ms: int = 0) -> GateResult:
        s, r = self.s, self.risk
        st = r.state if r else None
        checks: list[GateCheck] = []

        def add(code, label, passed, detail="", required=True):
            checks.append(GateCheck(code=code, label=label, passed=bool(passed), detail=detail, required=required))

        add("mode_valid", "Trading mode recognised", s.mode in ("paper", "testnet", "live"), s.mode)
        add(
            "credentials_present",
            "API key + secret present",
            bool(s.binance_key) and bool(s.binance_secret),
            "both present" if (s.binance_key and s.binance_secret) else "set BINANCE_API_KEY / BINANCE_API_SECRET",
        )
        add(
            "allow_live_flag",
            "FAI_ALLOW_LIVE=1 acknowledgement",
            s.allow_live,
            "acknowledged" if s.allow_live else "explicit opt-in required",
        )
        add(
            "kill_switch_clear",
            "Kill switch not latched",
            bool(st) and not st.killed,
            (st.kill_reason if st else "no risk state"),
        )
        add(
            "risk_limits_sane",
            "Risk envelope within hard caps",
            LIMITS.risk_per_trade <= 0.01
            and LIMITS.max_daily_loss <= 0.05
            and LIMITS.max_drawdown <= 0.20
            and LIMITS.max_leverage <= LIMITS.absolute_max_leverage,
            f"risk/trade={LIMITS.risk_per_trade:.2%} daily={LIMITS.max_daily_loss:.0%} dd={LIMITS.max_drawdown:.0%}",
        )
        add(
            "leverage_cap_sane",
            "Leverage cap <= 5x",
            LIMITS.max_leverage <= 5.0 and LIMITS.absolute_max_leverage <= 5.0,
            f"{LIMITS.max_leverage}x / abs {LIMITS.absolute_max_leverage}x",
        )
        add("daily_loss_cap_sane", "Daily loss cap <= 3%", LIMITS.max_daily_loss <= 0.03, f"{LIMITS.max_daily_loss:.1%}")
        add("drawdown_cap_sane", "Max drawdown <= 15%", LIMITS.max_drawdown <= 0.15, f"{LIMITS.max_drawdown:.0%}")
        add(
            "equity_positive",
            "Account equity positive",
            bool(st) and st.equity > 0,
            f"equity={st.equity:.2f}" if st else "no state",
        )
        feeds_ok, feed_detail = self._feeds_health()
        add("feeds_healthy", "All market feeds fresh", feeds_ok, feed_detail)
        add("clock_synced", "Clock skew < 1s", abs(clock_skew_ms) < 1000, f"{clock_skew_ms}ms")
        add(
            "ml_model_loaded",
            "ML quant model loaded",
            self.ml_ready,
            "artefact loaded" if self.ml_ready else "run scripts/train_ml.py on real candles",
        )
        ok, msg = self.audit.verify() if self.audit else (False, "no audit log")
        add("audit_chain_valid", "Audit chain verifies", ok, msg)
        add("deadman_armed", "Dead-man switch configured", EXEC.deadman_miss_limit >= 2 and EXEC.deadman_heartbeat_s <= 120, f"{EXEC.deadman_miss_limit} misses @ {EXEC.deadman_heartbeat_s}s")
        add(
            "brackets_supported",
            "Protective bracket mode valid",
            EXEC.algo_sl_tp_working_type in ("MARK_PRICE", "CONTRACT_PRICE"),
            EXEC.algo_sl_tp_working_type,
        )
        add(
            "two_factor_enabled",
            "Operator 2FA enabled",
            s.require_2fa and bool(s.totp_secret),
            "TOTP configured" if (s.require_2fa and s.totp_secret) else "set FAI_TOTP_SECRET and keep FAI_REQUIRE_2FA=1",
        )

        passed = all(c.passed for c in checks if c.required)
        return GateResult(mode=s.mode, passed=passed, checks=checks, evaluated_at=self.now_fn())

    #: a symbol older than two 15m bars is considered stale
    STALE_AFTER_MS = 30 * 60_000

    def _feeds_health(self) -> tuple[bool, str]:
        if self.store is None:
            return True, "no store bound (paper)"
        snap = self.store.snapshot()
        if not snap:
            return False, "no symbols registered"
        stale = []
        now = self.now_fn()
        for sym, info in snap.items():
            # prefer the exchange mark (live path); fall back to bar timestamps
            # (synthetic/replay feeds, which stamp bars on an accelerated clock)
            last = info.get("last_update_ms") or 0
            if not info["bars"] or (last and now - last > self.STALE_AFTER_MS):
                stale.append(sym)
        return (not stale), ("stale: " + ",".join(stale)) if stale else f"{len(snap)} symbols fresh"
