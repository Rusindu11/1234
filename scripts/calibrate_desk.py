"""Desk calibration diagnostic.

Runs the *decision* pipeline (features -> agents -> meta gates) over historical
or synthetic bars without executing anything, and prints the distribution of
every gate.  Use it after changing any agent/threshold: a healthy desk should
show, per ~1000 bars:

* participation: 2-4 voting agents on most bars (not 0, not all 7)
* net score:     |net| > 0.22 on roughly 10-25 % of bars
* agreement:     >= 0.28 on most actionable bars
* blocks:        cost filter and MTF veto should be common; anomaly rare (<2 %)

Usage::

    PYTHONPATH=src python scripts/calibrate_desk.py            # synthetic
    PYTHONPATH=src python scripts/calibrate_desk.py --csv bars.csv
"""

from __future__ import annotations

import argparse
import collections
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from futures_ai.agents import build_desk  # noqa: E402
from futures_ai.agents.base import AgentContext  # noqa: E402
from futures_ai.agents.regime import classify  # noqa: E402
from futures_ai.backtest.engine import _SyntheticBook, mtf_bias  # noqa: E402
from futures_ai.backtest.synth import SynthConfig, synthetic_candles  # noqa: E402
from futures_ai.data.store import MarketStore  # noqa: E402
from futures_ai.features.engine import ENGINE  # noqa: E402
from futures_ai.meta.controller import MetaContext, MetaController  # noqa: E402

AGENTS = ("trend", "ml_quant", "scalping", "mean_reversion", "news_sentiment", "regime_classifier", "anomaly_detector")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bars", type=int, default=2000)
    ap.add_argument("--seed", type=int, default=11)
    ap.add_argument("--interval", default="15m")
    args = ap.parse_args()

    candles = synthetic_candles(SynthConfig(bars=args.bars, seed=args.seed, interval=args.interval))
    store = MarketStore()
    desk = build_desk()
    meta = MetaController()

    acts = collections.Counter()
    acts_all: list[str] = []
    hold_codes = collections.Counter()
    vetoes = collections.Counter()
    participate = collections.Counter()
    enters: list[tuple[int, str, float]] = []
    nets: list[float] = []
    signs: list[dict[str, int]] = []
    agreements: list[float] = []
    per_agent_dir = collections.defaultdict(list)
    per_agent_conf = collections.defaultdict(list)
    abstain = collections.Counter()

    from futures_ai.config import BAR_CLOSE_GRACE_S

    grace = int(BAR_CLOSE_GRACE_S * 1000)
    for i in range(120, len(candles)):
        ts = candles[i].close_time + grace
        store.upsert_candle(candles[i])
        visible = store.view("BTCUSDT", args.interval, ts, limit=600)
        if len(visible) < 80:
            continue
        fs = ENGINE.compute("BTCUSDT", args.interval, visible)
        book = _SyntheticBook("BTCUSDT", visible[-1], ts=ts)
        regime = classify(fs)
        ctx = AgentContext(features=fs, orderbook=book, regime=regime, mtf_trend=mtf_bias(visible))
        sigs = [desk[name].evaluate(ctx) for name in AGENTS]
        for s in sigs:
            per_agent_dir[s.agent].append(s.direction)
            per_agent_conf[s.agent].append(s.confidence)
            if s.direction != 0 and s.confidence > 0:
                participate[s.agent] += 1
            if s.direction == 0:
                abstain[s.agent] += 1
        d = meta.decide(sigs, MetaContext(features=fs, orderbook=book, regime=regime, mtf_trend=ctx.mtf_trend, now=ts))
        acts[d.action] += 1
        acts_all.append(d.action)
        hold_codes[d.hold_code or d.action] += 1
        for v in d.vetoes:
            vetoes[v.code] += 1
        agreements.append(d.agreement)
        signs.append({sg.agent: (1 if sg.direction > 0 else -1 if sg.direction < 0 else 0) for sg in sigs})
        if d.action == "enter" and d.proposal:
            enters.append((i, d.proposal.side, d.proposal.net_score))
        if d.proposal:
            nets.append(d.proposal.net_score)

    n = sum(acts.values())
    print(f"bars evaluated: {n}")
    print("\nactions:", dict(acts))
    print("vetoes:  ", dict(vetoes))
    print("\nparticipation rate (share of bars each agent voted):")
    for name in AGENTS:
        print(f"  {name:18s} {participate[name] / max(n,1):6.1%}   |dir| mean={statistics.mean(map(abs, per_agent_dir[name])):.3f} conf mean={statistics.mean(per_agent_conf[name]):.3f}")
    if nets:
        print(f"\nproposals: {len(nets)} ({len(nets)/max(n,1):.1%}) |net| mean={statistics.mean(map(abs,nets)):.3f}")
    print(f"agreement mean={statistics.mean(agreements):.3f} p90={sorted(agreements)[int(.9*len(agreements))]:.3f}")
    # agreement sign analysis
    vote_signs = [sum(1 for a in ("trend","ml_quant","scalping","mean_reversion","news_sentiment","regime_classifier") if s.get(a,0)==1) - sum(1 for a in ("trend","ml_quant","scalping","mean_reversion","news_sentiment","regime_classifier") if s.get(a,0)==-1) for s in signs]
    for lo, hi in ((-9,-2),(-2,-1),(-1,0),(0,1),(1,2),(2,9)):
        idx=[k for k,v in enumerate(vote_signs) if lo <= v < hi]
        if idx:
            ag=[agreements[k] for k in idx]
            print(f"  votes [{lo:+d},{hi:+d}) n={len(idx):4d} agreement mean={statistics.mean(ag):.2f} p90={sorted(ag)[int(.9*len(ag))]:.2f}")
    # forward outcome of the meta action (does 'enter' beat 'hold'?)
    look=12
    def fwd(i):
        return (candles[i+look].close/candles[i].close-1)*10_000 if i+look < len(candles) else None
    hold_idx=[k for k,a in enumerate(acts_all) if a=="hold" and fwd(k) is not None]
    if hold_idx:
        print(f"\nforward {look}-bar move |hold| mean={statistics.mean(abs(fwd(k)) for k in hold_idx):.1f}bps")
    print("\nnon-entry reasons:", dict(hold_codes.most_common()))
    print("\nabstain reasons (top):")
    for name in AGENTS:
        print(f"  {name:18s} abstained {abstain[name]/max(n,1):6.1%}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
