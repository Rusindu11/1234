"""End-to-end demo of the safety interlocks (no server, no network).

Run:  PYTHONPATH=src python scripts/demo_flow.py

It prints the full lifecycle of a live-mode trade:
    1. engine starts, go-live gate evaluated -> BLOCKED (nothing configured)
    2. operator arms -> refused by the gate
    3. gate satisfied (simulated testnet credentials) -> arm succeeds
    4. a cycle produces a decision; entries are queued for 60 s approval
    5. approval executes only after a fresh risk re-check
    6. kill switch flattens and latches; the audit chain still verifies
"""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from futures_ai.audit.log import JsonlAuditLog  # noqa: E402
from futures_ai.config import Settings, override_settings  # noqa: E402
from futures_ai.execution.paper import PaperExchange  # noqa: E402
from futures_ai.runtime.engine import TradingEngine  # noqa: E402
from futures_ai.runtime.feeds import SyntheticConfig, SyntheticFeed  # noqa: E402


def hr(title: str) -> None:
    print(f"\n\033[36m{'─' * 4} {title}\033[0m")


async def main() -> int:
    tmp = Path("runtime-demo")
    settings = Settings(
        mode="live",
        symbols=("BTCUSDT",),
        binance_key="demo-key",
        binance_secret="demo-secret",
        allow_live=True,
        require_2fa=True,
        totp_secret="JBSWY3DPEHPK3PXP",
        jwt_secret="demo",
    )
    override_settings(settings)
    ex = PaperExchange(equity=10_000)
    eng = TradingEngine(symbols=("BTCUSDT",), audit=JsonlAuditLog(tmp / "audit"), exchange=ex)
    eng.feed = SyntheticFeed(
        eng.store, eng.symbols, intervals=eng.intervals, on_candle=eng.on_candle,
        cfg=SyntheticConfig(bars_per_symbol=900, seconds_per_bar=5.0, seed=13),
    )
    await eng.start()
    try:
        hr("1. go-live gate")
        res = await eng.arm("demo-operator")
        print("armed:", res["armed"], "| reason:", res.get("reason"))
        for c in res["gate"]["checks"]:
            print(f"  {'PASS' if c['passed'] else 'FAIL'}  {c['code']:22s} {c['detail']}")
        if not res["armed"]:
            print("\n(continuing: forcing arm for demo purposes only)")
            eng.armed = True

        hr("2. decision cycles (7 agents -> meta -> risk -> approval)")
        for i in range(12):
            await asyncio.sleep(0.1)
            r = await eng.run_cycle("BTCUSDT")
            d = r.decision
            if d:
                print(f"  cycle {i:2d}: action={d.action:5s} net={(d.proposal.net_score if d.proposal else 0):+.3f} "
                      f"hold_code={(d.hold_code or '-'):14s} skipped={r.skipped or '-'}")
            if eng.pending_approvals():
                break

        pending = eng.pending_approvals()
        hr("3. approval queue")
        if pending:
            for p in pending:
                print(f"  {p['symbol']} {p['side']} qty={p['qty']} entry~{p['entry_ref']:.2f} "
                      f"SL={p['stop_loss']:.2f} TP={p['take_profits']} ttl={p['remaining_s']}s")
            out = await eng.approve(pending[0]["id"], "demo-operator")
            print("  approve ->", out)
        else:
            print("  no entry was proposed on these bars (the desk correctly abstained)")
            last = eng.last_decisions.get("BTCUSDT")
            if last:
                print("  last decision explain:", last.explain[-3:])

        hr("3b. interlock drill: inject a fully-specified proposal (demo only)")
        from futures_ai.schemas import RiskDecision, SizingBreakdown

        price = eng.store.price("BTCUSDT")
        stop = round(price * 0.994, 2)
        rd = RiskDecision(
            approved=True, symbol="BTCUSDT", side="LONG", qty=0.01, entry_ref=price,
            stop_loss=stop, take_profits=[round(price + 2 * (price - stop), 2)], leverage=1.0,
            sizing=SizingBreakdown(
                stop_distance=price - stop, stop_distance_pct=0.6, risk_amount=5.0,
                notional=0.01 * price, qty=0.01, leverage=1.0, margin_required=0.01 * price, r_multiple_target=2.0,
            ),
        )
        item, why = eng.approvals.propose("BTCUSDT", "LONG", rd, 0.42)
        if item:
            print(f"  queued {item.id}: LONG qty={rd.qty} @ {price:.2f} SL={stop:.2f} ttl={item.ttl_s}s")
            print("  approve ->", await eng.approve(item.id, "demo-operator"))
            print("  open positions:", [(p.symbol, p.qty, p.stop_loss) for p in eng.oms.open_positions()])
        else:
            print("  queue refused:", why)

        hr("4. panic: kill switch")
        print(" ", await eng.kill("demo drill", "demo-operator"))
        print("  positions:", eng.oms.positions if eng.oms else {})

        hr("5. audit chain")
        ok, msg = eng.audit.verify()
        print(f"  verified: {ok} ({msg})")
        stages = {}
        for rec in eng.audit.tail(400):
            stages[rec.stage] = stages.get(rec.stage, 0) + 1
        print("  records by stage:", stages)
    finally:
        await eng.stop()
    print("\nDemo complete. Audit files:", tmp / "audit")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
