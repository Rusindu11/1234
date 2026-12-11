#!/usr/bin/env python3
"""Build the *trading* corpus for the merged model.

The corpus is assembled from three kinds of source, so the model sees both
prose and the real shapes of market data:

1.  **Your own trading material** (``--local`` files / directories): the CSE /
    Colombo Stock Exchange audit report, the Binance bot build guide, the
    architecture documents and the signal + risk text used by the trading UI.
2.  **Permissively licensed trading repositories** from GitHub (``--repos``):
    backtesters, exchange connectors, strategy and risk code.  Licence filter is
    the same allow-list as ``scripts/fetch_github.py``.
3.  **Synthetic OHLCV + trade-log records** (``--synthetic``): candles for the
    usual pairs and timeframes, indicator columns, and closed-trade rows in
    both CSV and JSONL form.  There is no live exchange feed in this sandbox,
    so these records are generated with a seeded random walk and clearly
    labelled as synthetic in the manifest.  They teach the model the *format*
    of market data (``timestamp,open,high,low,close,volume``), not real prices.

Output
------
    data/trading/corpus.txt        concatenated, shuffled, source-tagged
    data/trading/manifest.json     provenance: files, repos, byte counts

Usage
-----
    python scripts/fetch_trading.py                     # local + synthetic
    python scripts/fetch_trading.py --repos             # also fetch repos
    python scripts/fetch_trading.py --target-mb 6 --no-synthetic
"""

from __future__ import annotations

import argparse
import concurrent.futures as futures
import io
import json
import os
import random
import re
import subprocess
import sys
import tarfile
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(ROOT, "data", "trading")
FALLBACK_DIR = os.path.join(ROOT, "data", "trading", "sources")

ALLOWED_LICENSES = {
    "mit", "apache-2.0", "bsd-2-clause", "bsd-3-clause", "isc",
    "mpl-2.0", "unlicense", "0bsd", "cc0-1.0",
}

CODE_EXTENSIONS = {
    ".py", ".js", ".ts", ".tsx", ".go", ".rs", ".java", ".md", ".ipynb",
    ".yaml", ".yml", ".toml", ".sql", ".json",
}
SKIP_DIRS = {
    "node_modules", "vendor", "third_party", "dist", "build", "__pycache__",
    ".git", ".github", "site-packages", "coverage", ".tox", ".venv", "venv",
    "target", "docs/_build", "_build", "testdata", "data", "datasets",
    "notebooks", "examples/data", "site", "docs/images",
}
MAX_FILE_BYTES = 120_000
MIN_FILE_BYTES = 500
MAX_LINE_LEN = 900

SEPARATOR = "\n\n# ===== source: {name} =====\n\n"


# --------------------------------------------------------------------------
# 1. local material
# --------------------------------------------------------------------------
def collect_local(paths: list[str]) -> tuple[list[tuple[str, str]], list[dict]]:
    docs: list[tuple[str, str]] = []
    manifest: list[dict] = []
    for path in paths:
        if not os.path.exists(path):
            print(f"  ! missing local source {path}")
            continue
        text = open(path, encoding="utf-8", errors="replace").read().replace("\r\n", "\n")
        name = os.path.basename(path)
        docs.append((name, text))
        manifest.append({
            "name": name,
            "origin": "local / connected apps (Google Drive export)",
            "bytes": len(text.encode("utf-8")),
            "kind": "prose",
        })
    return docs, manifest


# --------------------------------------------------------------------------
# 2. permissively licensed trading repos
# --------------------------------------------------------------------------
def gh_search(topics: list[str], min_stars: int, per_topic: int) -> list[dict]:
    picked: dict[str, dict] = {}
    taken_per_topic: dict[str, int] = {t: 0 for t in topics}
    for topic in topics:
        query = f"topic:{topic} stars:>{min_stars} archived:false"
        try:
            raw = subprocess.run([
                "gh", "api", "-X", "GET", "search/repositories",
                "-f", f"q={query}", "-f", "sort=stars", "-f", "order=desc",
                "-f", f"per_page={min(per_topic * 3, 60)}",
                "--jq", ".items[] | {full_name, stars: .stargazers_count, "
                        "license: .license.spdx_id, size, default_branch, description}",
            ], capture_output=True, text=True, check=True, timeout=90).stdout
        except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
            print(f"  ! search failed for {topic}: {exc}")
            continue
        for line in raw.strip().splitlines():
            if taken_per_topic[topic] >= per_topic:
                break
            repo = json.loads(line)
            name = repo["full_name"]
            if name in picked:
                continue
            if (repo.get("license") or "").lower() not in ALLOWED_LICENSES:
                continue
            if repo["size"] > 200_000:          # keep downloads modest
                continue
            picked[name] = repo
            taken_per_topic[topic] += 1
    return list(picked.values())


def fetch_tarball(repo: dict, max_bytes: int) -> list[tuple[str, str]]:
    name = repo["full_name"]
    branch = repo.get("default_branch") or "main"
    url = f"https://codeload.github.com/{name}/tar.gz/refs/heads/{branch}"
    req = urllib.request.Request(url, headers={"User-Agent": "minigpt-corpus"})
    with urllib.request.urlopen(req, timeout=120) as resp:
        blob = resp.read()
    docs: list[tuple[str, str]] = []
    total = 0
    with tarfile.open(fileobj=io.BytesIO(blob), mode="r:gz") as tar:
        for member in tar.getmembers():
            if not member.isfile():
                continue
            parts = member.name.split("/", 1)
            rel = parts[1] if len(parts) > 1 else ""
            if not rel or any(d in rel.split("/")[:-1] for d in SKIP_DIRS):
                continue
            ext = os.path.splitext(rel)[1].lower()
            if ext not in CODE_EXTENSIONS:
                continue
            if not (MIN_FILE_BYTES <= member.size <= MAX_FILE_BYTES):
                continue
            fh = tar.extractfile(member)
            if fh is None:
                continue
            try:
                text = fh.read().decode("utf-8")
            except UnicodeDecodeError:
                continue
            lines = text.splitlines()
            if lines and max(len(line) for line in lines) > MAX_LINE_LEN:
                continue
            if total + len(text) > max_bytes:
                break
            total += len(text)
            docs.append((f"{name}/{rel}", text))
    return docs


def collect_repos(topics: list[str], min_stars: int, per_topic: int,
                  target_bytes: int, workers: int,
                  seed: int = 11) -> tuple[list[tuple[str, str]], list[dict]]:
    repos = gh_search(topics, min_stars, per_topic)
    random.Random(seed).shuffle(repos)
    print(f"  {len(repos)} licensed repos selected")
    docs: list[tuple[str, str]] = []
    manifest: list[dict] = []
    quota = max(60_000, target_bytes // max(1, len(repos)))
    with futures.ThreadPoolExecutor(max_workers=workers) as pool:
        jobs = {pool.submit(fetch_tarball, repo, quota): repo for repo in repos}
        for job in futures.as_completed(jobs):
            repo = jobs[job]
            try:
                got = job.result()
            except Exception as exc:  # noqa: BLE001 - one bad repo must not stop us
                print(f"  ! {repo['full_name']}: {type(exc).__name__} {exc}")
                continue
            size = sum(len(t) for _, t in got)
            docs.extend(got)
            manifest.append({
                "repo": repo["full_name"],
                "language": "mixed",
                "license": repo.get("license"),
                "stars": repo.get("stars"),
                "files": len(got),
                "bytes": size,
                "url": f"https://github.com/{repo['full_name']}",
            })
            print(f"  + {repo['full_name']:<45} {len(got):4d} files {size/1024:8.1f} KB")
            if sum(d["bytes"] for d in manifest) >= target_bytes * 1.2:
                break
    return docs, manifest


# --------------------------------------------------------------------------
# 3. synthetic market data (format teaching, clearly labelled)
# --------------------------------------------------------------------------
SYMBOLS = ["BTCUSDT", "ETHUSDT", "BNBUSDT", "SOLUSDT", "XRPUSDT"]
TIMEFRAMES = ["1m", "5m", "15m", "1h", "4h", "1d"]
BASE_PRICE = {"BTCUSDT": 68_000.0, "ETHUSDT": 3_400.0, "BNBUSDT": 610.0,
              "SOLUSDT": 172.0, "XRPUSDT": 1.85}


def _rsi(closes: list[float], period: int = 14) -> float:
    if len(closes) <= period:
        return 50.0
    gains, losses = 0.0, 0.0
    for prev, cur in zip(closes[-period - 1:-1], closes[-period:]):
        delta = cur - prev
        gains += max(delta, 0.0)
        losses += max(-delta, 0.0)
    if losses == 0:
        return 100.0
    rs = (gains / period) / (losses / period)
    return 100.0 - (100.0 / (1.0 + rs))


def _sma(values: list[float], period: int) -> float:
    window = values[-period:]
    return sum(window) / len(window)


def synthetic_candles(rows: int = 90, seed: int = 3) -> list[tuple[str, str]]:
    """OHLCV tables with indicators, one per symbol/timeframe pair."""
    rng = random.Random(seed)
    docs: list[tuple[str, str]] = []
    step_seconds = {"1m": 60, "5m": 300, "15m": 900, "1h": 3600,
                    "4h": 14400, "1d": 86400}
    for symbol in SYMBOLS:
        for tf in TIMEFRAMES:
            price = BASE_PRICE[symbol] * (1 + rng.uniform(-0.05, 0.05))
            vol = 0.004 if tf in ("1m", "5m") else 0.012 if tf in ("15m", "1h") else 0.03
            ts = 1_700_000_000 - rows * step_seconds[tf]
            closes: list[float] = []
            lines = ["timestamp,open,high,low,close,volume,rsi14,ema20,ema50,atr14"]
            for _ in range(rows):
                ts += step_seconds[tf]
                drift = rng.gauss(0, vol)
                open_ = price
                close = max(1e-8, open_ * (1 + drift))
                high = max(open_, close) * (1 + abs(rng.gauss(0, vol / 2)))
                low = min(open_, close) * (1 - abs(rng.gauss(0, vol / 2)))
                volume = round(rng.uniform(50, 4000), 3)
                closes.append(close)
                ema20 = _sma(closes, 20)
                ema50 = _sma(closes, 50)
                atr = (high - low)
                lines.append(
                    f"{ts},{open_:.2f},{high:.2f},{low:.2f},{close:.2f},{volume},"
                    f"{_rsi(closes):.1f},{ema20:.2f},{ema50:.2f},{atr:.2f}"
                )
                price = close
            header = (f"# symbol={symbol} interval={tf} rows={rows} "
                      f"source=synthetic-random-walk (not live market data)\n")
            docs.append((f"ohlcv_{symbol}_{tf}.csv", header + "\n".join(lines) + "\n"))
    return docs


def synthetic_trades(rows: int = 120, seed: int = 4) -> list[tuple[str, str]]:
    """Closed simulated trades in CSV + JSONL, plus a risk-event log."""
    rng = random.Random(seed)
    csv_lines = ["trade_id,symbol,side,entry_time,exit_time,entry_price,exit_price,"
                 "qty,leverage,fee_usdt,pnl_usdt,pnl_pct,duration_min,exit_reason"]
    jsonl: list[str] = []
    events: list[str] = []
    ts = 1_700_000_000
    for i in range(rows):
        symbol = rng.choice(SYMBOLS)
        side = rng.choice(["BUY", "SELL"])
        entry = BASE_PRICE[symbol] * (1 + rng.uniform(-0.08, 0.08))
        pnl_pct = rng.gauss(0.0, 2.4)
        exit_ = entry * (1 + pnl_pct / 100 * (1 if side == "BUY" else -1))
        qty = round(rng.uniform(0.001, 0.4), 4)
        lev = rng.choice([1, 2, 3, 5])
        fee = round(entry * qty * 0.001, 4)
        pnl = round((exit_ - entry) * qty * (1 if side == "BUY" else -1) - fee, 4)
        dur = rng.randint(3, 1440)
        reason = rng.choice(["take_profit", "stop_loss", "signal_exit", "time_exit"])
        entry_ts = ts
        exit_ts = ts + dur * 60
        ts = exit_ts + rng.randint(30, 900) * 60
        csv_lines.append(
            f"{1000 + i},{symbol},{side},{entry_ts},{exit_ts},{entry:.2f},{exit_:.2f},"
            f"{qty},{lev},{fee},{pnl},{pnl_pct:.2f},{dur},{reason}"
        )
        jsonl.append(json.dumps({
            "trade_id": 1000 + i, "symbol": symbol, "side": side,
            "entry": {"ts": entry_ts, "price": round(entry, 2), "qty": qty},
            "exit": {"ts": exit_ts, "price": round(exit_, 2), "reason": reason},
            "leverage": lev, "fee_usdt": fee, "pnl_usdt": pnl,
            "pnl_pct": round(pnl_pct, 2), "duration_min": dur,
            "risk": {"stop_loss_pct": rng.choice([1.0, 1.5, 2.0]),
                     "take_profit_pct": rng.choice([2.0, 3.0, 5.0]),
                     "max_position_usdt": rng.choice([25, 50, 100])},
        }, ensure_ascii=False))
        if reason == "stop_loss":
            events.append(
                f"{exit_ts} WARN  risk_engine  stop_loss hit on {symbol} "
                f"position {1000 + i} at {exit_:.2f} (entry {entry:.2f}, {pnl_pct:+.2f}%)"
            )
        elif lev >= 5:
            events.append(
                f"{entry_ts} INFO  risk_engine  leverage {lev}x approved on {symbol}, "
                f"liquidation price {entry * (0.8 if side == 'BUY' else 1.2):.2f}"
            )
    if not events:
        events.append(f"{ts} INFO risk_engine no risk events")
    header = "# simulated trades, source=synthetic (no real orders were placed)\n"
    return [
        ("trades_closed.csv", header + "\n".join(csv_lines) + "\n"),
        ("trades_closed.jsonl", header + "\n".join(jsonl) + "\n"),
        ("risk_events.log", "\n".join(events) + "\n"),
    ]


# --------------------------------------------------------------------------
def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--local", nargs="*", default=None,
                    help="extra local text files (default: the three exports in data/trading/sources)")
    ap.add_argument("--repos", action="store_true",
                    help="also download permissively licensed trading repos from GitHub")
    ap.add_argument("--topics", nargs="+",
                    default=["trading", "algorithmic-trading", "backtesting",
                             "quantitative-finance", "cryptocurrency"])
    ap.add_argument("--per-topic", type=int, default=3)
    ap.add_argument("--min-stars", type=int, default=1500)
    ap.add_argument("--target-mb", type=float, default=5.0)
    ap.add_argument("--no-synthetic", dest="synthetic", action="store_false")
    ap.add_argument("--synthetic-rows", type=int, default=90)
    ap.add_argument("--out-dir", default=OUT_DIR)
    ap.add_argument("--seed", type=int, default=7)
    args = ap.parse_args()

    if args.local is None:
        args.local = [os.path.join(FALLBACK_DIR, name) for name in (
            "cse_audit_report.txt", "binance_bot_guide.txt",
            "neuraltrader_docs.txt", "trader_ui_signals.txt",
        )]

    os.makedirs(args.out_dir, exist_ok=True)
    manifest: dict = {
        "created": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "sources": [],
        "synthetic": bool(args.synthetic),
        "notes": [
            "Local documents come from the account's Google Drive exports via the "
            "Drive connector (no live exchange feed exists in this environment).",
            "OHLCV + trade tables are seeded synthetic records: they teach the data "
            "format, not real prices.",
        ],
    }

    docs: list[tuple[str, str]] = []

    local_docs, local_manifest = collect_local(args.local)
    docs.extend(local_docs)
    manifest["sources"].extend(local_manifest)
    print(f"local: {len(local_docs)} files, "
          f"{sum(m['bytes'] for m in local_manifest):,} bytes")

    if args.synthetic:
        syn = synthetic_candles(args.synthetic_rows, seed=args.seed) + \
              synthetic_trades(seed=args.seed + 1)
        docs.extend(syn)
        manifest["sources"].append({
            "name": "synthetic market data",
            "origin": f"synthetic/{args.synthetic_rows} rows per symbol+timeframe",
            "files": len(syn),
            "bytes": sum(len(t) for _, t in syn),
            "kind": "market-data",
        })
        print(f"synthetic: {len(syn)} files, "
              f"{sum(len(t) for _, t in syn):,} bytes")

    if args.repos:
        target = int(args.target_mb * 1024 * 1024)
        repo_docs, repo_manifest = collect_repos(
            args.topics, args.min_stars, args.per_topic, target,
            workers=4, seed=args.seed,
        )
        docs.extend(repo_docs)
        manifest["sources"].extend(repo_manifest)
        manifest["license_policy"] = sorted(ALLOWED_LICENSES)
        print(f"repos: {len(repo_manifest)} repos, {len(repo_docs):,} files, "
              f"{sum(m['bytes'] for m in repo_manifest):,} bytes")

    # De-duplicate on a content fingerprint, then shuffle blocks so the model
    # sees prose, code and tables interleaved instead of one long run of each.
    seen: set[str] = set()
    blocks: list[str] = []
    for name, text in docs:
        key = str(hash(text[:2048] + text[-512:]))
        if key in seen:
            continue
        seen.add(key)
        if len(text.strip()) < 64:
            continue
        blocks.append(SEPARATOR.format(name=name) + text)
    random.Random(args.seed).shuffle(blocks)
    corpus = "".join(blocks)

    corpus_path = os.path.join(args.out_dir, "corpus.txt")
    with open(corpus_path, "w", encoding="utf-8") as fh:
        fh.write(corpus)
    manifest["corpus_bytes"] = len(corpus.encode("utf-8"))
    manifest["documents"] = len(blocks)
    manifest_path = os.path.join(args.out_dir, "manifest.json")
    with open(manifest_path, "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=2, ensure_ascii=False)

    print(f"\ncorpus  -> {corpus_path} ({manifest['corpus_bytes']:,} bytes, "
          f"{len(blocks)} documents)")
    print(f"manifest-> {manifest_path}")
    if manifest["corpus_bytes"] < 200_000:
        print("note: corpus is small relative to the 14.7 MB code corpus; the "
              "merged model will need repetition to learn it. Increase "
              "--synthetic-rows or pass --repos for more volume.", file=sys.stderr)


if __name__ == "__main__":
    main()
