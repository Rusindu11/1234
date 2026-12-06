"""Audit chain integrity and the 16-point go-live gate."""

from __future__ import annotations

import pytest

from futures_ai.audit.log import GENESIS, GoLiveGate, JsonlAuditLog, MemoryAuditLog, chain_hash
from futures_ai.config import Settings, get_settings, override_settings
from futures_ai.risk.manager import RiskManager


@pytest.mark.asyncio
async def test_chain_is_valid_and_detects_tampering():
    log = MemoryAuditLog()
    for i in range(6):
        await log.append("test", "kind", "BTCUSDT", {"i": i})
    ok, msg = log.verify()
    assert ok and "6 records" in msg

    recs = log.tail(6)
    recs[2].payload["i"] = 999
    ok, msg = log.verify(recs)
    assert not ok and "hash mismatch" in msg


@pytest.mark.asyncio
async def test_chain_detects_deletion():
    log = MemoryAuditLog()
    for i in range(5):
        await log.append("t", "k", payload={"i": i})
    recs = log.tail(5)
    del recs[1]
    ok, msg = log.verify(recs)
    assert not ok


@pytest.mark.asyncio
async def test_chain_detects_reordering():
    log = MemoryAuditLog()
    for i in range(5):
        await log.append("t", "k", payload={"i": i})
    recs = log.tail(5)
    recs[1], recs[2] = recs[2], recs[1]
    ok, _ = log.verify(recs)
    assert not ok


@pytest.mark.asyncio
async def test_chained_hashes_link_previous():
    log = MemoryAuditLog()
    a = await log.append("t", "a")
    b = await log.append("t", "b")
    assert a.prev_hash == GENESIS
    assert b.prev_hash == a.hash
    assert b.hash == chain_hash(a.hash, b.model_copy(update={"hash": ""}))


@pytest.mark.asyncio
async def test_jsonl_sink_persists_and_restores(tmp_path):
    log = JsonlAuditLog(tmp_path)
    for i in range(3):
        await log.append("t", "k", payload={"i": i})
    files = list(tmp_path.glob("audit-*.jsonl"))
    assert files and len(files[0].read_text().strip().splitlines()) == 3
    reopened = JsonlAuditLog(tmp_path)
    ok, _ = reopened.verify()
    assert ok and reopened.count >= 3


# --------------------------------------------------------------------------- #
# Gate
# --------------------------------------------------------------------------- #
def test_gate_blocks_default_state():
    s = Settings(mode="paper")
    g = GoLiveGate(s, RiskManager(), MemoryAuditLog(), ml_ready=False).evaluate()
    assert not g.passed
    failed = {c.code for c in g.checks if not c.passed}
    assert {"credentials_present", "allow_live_flag", "ml_model_loaded", "two_factor_enabled"} <= failed
    assert len(g.checks) == 16


def test_gate_has_exactly_sixteen_named_checks():
    assert len(GoLiveGate.CODES) == 16
    assert len(set(GoLiveGate.CODES)) == 16


def test_gate_passes_when_fully_configured(tmp_path):
    s = Settings(
        mode="live",
        binance_key="k",
        binance_secret="s",
        allow_live=True,
        require_2fa=True,
        totp_secret="JBSWY3DPEHPK3PXP",
        jwt_secret="x",
    )
    g = GoLiveGate(s, RiskManager(), MemoryAuditLog(), ml_ready=True).evaluate(clock_skew_ms=50)
    assert g.passed, [c.code for c in g.checks if not c.passed]


def test_gate_rejects_clock_skew():
    s = Settings(mode="live", binance_key="k", binance_secret="s", allow_live=True, totp_secret="JBSWY3DPEHPK3PXP")
    g = GoLiveGate(s, RiskManager(), MemoryAuditLog(), ml_ready=True).evaluate(clock_skew_ms=5_000)
    assert not g.passed
    assert any(c.code == "clock_synced" and not c.passed for c in g.checks)


def test_gate_rejects_latched_kill_switch():
    s = Settings(mode="live", binance_key="k", binance_secret="s", allow_live=True, totp_secret="JBSWY3DPEHPK3PXP")
    rm = RiskManager()
    rm.kill("test")
    g = GoLiveGate(s, rm, MemoryAuditLog(), ml_ready=True).evaluate()
    assert not g.passed
    assert any(c.code == "kill_switch_clear" and not c.passed for c in g.checks)


def test_gate_rejects_broken_audit_chain():
    import asyncio

    log = MemoryAuditLog()
    asyncio.run(log.append("t", "k"))
    log.tail(1)[0].payload = {"tampered": True}
    s = Settings(mode="live", binance_key="k", binance_secret="s", allow_live=True, totp_secret="JBSWY3DPEHPK3PXP")
    g = GoLiveGate(s, RiskManager(), log, ml_ready=True).evaluate()
    assert not g.passed
    assert any(c.code == "audit_chain_valid" and not c.passed for c in g.checks)


@pytest.mark.asyncio
async def test_concurrent_appends_stay_chain_ordered(tmp_path):
    """Concurrent writers must not interleave the chain or the file."""
    import asyncio

    log = JsonlAuditLog(tmp_path)

    async def writer(n):
        for i in range(10):
            await log.append("c", f"w{n}", payload={"n": n, "i": i})

    await asyncio.gather(*(writer(n) for n in range(8)))
    ok, msg = log.verify()
    assert ok, msg
    files = list(tmp_path.glob("audit-*.jsonl"))
    lines = [ln for ln in files[0].read_text().splitlines() if ln.strip()]
    assert len(lines) == 80
    # the file order must equal the chain order
    from futures_ai.schemas import AuditRecord

    recs = [AuditRecord.model_validate_json(ln) for ln in lines]
    ok, msg = log.verify(recs)
    assert ok, msg


def test_integrity_report_shape():
    log = MemoryAuditLog()
    rep = log.integrity_report()
    assert set(rep) == {"ok", "detail", "checked", "total_in_memory"}
    assert rep["ok"] is True
