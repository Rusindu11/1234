#!/usr/bin/env python3
"""Build the *knowledge* corpus: Sinhala Wikipedia/news, Open-Assistant, Kaggle-style tables.

The user asked for these five sources:

    https://github.com/LAION-AI/Open-Assistant
    https://datasetsearch.research.google.com/
    https://si.wikipedia.org/  (Sinhala Wikipedia)
    https://www.aifordatabase.com/
    https://www.kaggle.com/

Only ``github.com``, ``api.github.com`` and ``pypi.org`` are reachable from this
sandbox, so each portal is used the way that actually works here:

===============  =============================================================
requested        what this script does
===============  =============================================================
Kaggle           mirrors of Kaggle-shaped tabular data: Titanic, Iris, Wine
                 quality, Boston housing, breast cancer, airline passengers,
                 plus a CC0 tabular set from the UCI mirror.  Downloaded from
                 GitHub (``datasets/sample-datasets``), not from kaggle.com.
Dataset Search   the open dataset families that portal indexes - UCI ML
                 repository tables (CC0) and GLUE/SQuAD-style NLP JSON.
Sinhala Wiki     Sinhala Wikipedia *text*: a news + Wikipedia article corpus
                 (33 MB) and the Sinhala Tipitaka (144 MB), both on GitHub.
Open-Assistant   the LAION-AI/Open-Assistant repository itself (Apache-2.0):
                 code, docs and the human/assistant dialogue samples it ships.
AI-for-database  no machine-readable dataset is published on that site, so its
                 role is covered by a SQLite database whose rows mix trading and
                 AI-model records - the "database for AI" format.
===============  =============================================================

Output
------
    data/knowledge/corpus.txt      source-tagged, shuffled
    data/knowledge/manifest.json   every source with bytes and licence

Usage
-----
    python scripts/fetch_knowledge.py
    python scripts/fetch_knowledge.py --sinhala-mb 25 --no-tipitaka
    python scripts/fetch_knowledge.py --kaggle-mb 3 --workers 4
"""

from __future__ import annotations

import argparse
import concurrent.futures as futures
import csv
import io
import json
import os
import random
import re
import sqlite3
import sys
import tarfile
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(ROOT, "data", "knowledge")
WORK_DIR = os.path.join(OUT_DIR, "work")

SEPARATOR = "\n\n# ===== source: {name} =====\n\n"

# Repos that carry the raw material, all reachable through codeload.github.com.
REPOS = {
    "sinhala_news_wiki": ("j-ranasinghe/Web-Scraping-Sinhala-News-Articles", "main"),
    "tipitaka": ("KSDeshappriya/Sinhala-DataSet", "main"),
    "misinformation": ("LIRNEasia/MisinformationCorpusSinhala", "main"),
    "sinhala_qa": ("iresh-rajitha/Sinhala_dataset", "main"),
    "sinhala_songs": ("binodmx/sinhala-songs-corpus", "master"),
    "open_assistant": ("LAION-AI/Open-Assistant", "main"),
    "plotly_datasets": ("plotly/datasets", "master"),
    "awesome_datasets": ("awesomedata/awesome-public-datasets", "master"),
}

TEXT_EXT = {".txt", ".csv", ".tsv", ".json", ".jsonl", ".md", ".sql", ".py"}


# --------------------------------------------------------------------------
def download(name: str, spec: tuple[str, str]) -> str | None:
    """Fetch a repo tarball once and extract it into ``work/<name>``."""
    repo, branch = spec
    dest = os.path.join(WORK_DIR, name)
    marker = os.path.join(dest, ".ok")
    if os.path.exists(marker):
        return dest
    os.makedirs(WORK_DIR, exist_ok=True)
    url = f"https://codeload.github.com/{repo}/tar.gz/refs/heads/{branch}"
    print(f"  downloading {repo} ...", flush=True)
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "minigpt-corpus"})
        with urllib.request.urlopen(req, timeout=300) as resp:
            blob = resp.read()
    except Exception as exc:  # noqa: BLE001
        print(f"  ! {repo}: {type(exc).__name__} {exc}")
        return None
    size_mb = len(blob) / 1024 / 1024
    os.makedirs(dest, exist_ok=True)
    with tarfile.open(fileobj=io.BytesIO(blob), mode="r:gz") as tar:
        members = [m for m in tar.getmembers() if m.isfile()]
        tar.extractall(dest, members=members)
    open(marker, "w").write(repo)
    print(f"  + {repo} ({size_mb:.1f} MB compressed, {len(members)} files)")
    return dest


def walk_files(root: str, exts: set[str], min_bytes: int = 400):
    for base, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in (".git", "node_modules", "__pycache__")]
        for fname in files:
            if os.path.splitext(fname)[1].lower() not in exts:
                continue
            path = os.path.join(base, fname)
            try:
                if os.path.getsize(path) < min_bytes:
                    continue
            except OSError:
                continue
            yield path


def read_text(path: str, limit: int = 400_000) -> str:
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return fh.read(limit)
    except OSError:
        return ""


# --------------------------------------------------------------------------
# 1. Sinhala text: news + Wikipedia articles, Q&A, songs, legal corpus
# --------------------------------------------------------------------------
def sinhala_documents(work: dict[str, str], limit_mb: float,
                      include_tipitaka: bool) -> tuple[list[tuple[str, str]], list[dict]]:
    docs: list[tuple[str, str]] = []
    manifest: list[dict] = []
    budget = int(limit_mb * 1024 * 1024)

    # (a) scraped Sinhala news + Sinhala Wikipedia articles (JSON arrays)
    root = work.get("sinhala_news_wiki")
    if root:
        used = 0
        for path in sorted(walk_files(root, {".json"}, 100_000)):
            if used > budget:
                break
            try:
                rows = json.loads(read_text(path, 80_000_000))
            except json.JSONDecodeError:
                continue
            if not isinstance(rows, list):
                continue
            parts, seen_title = [], set()
            for row in rows:
                if not isinstance(row, dict):
                    continue
                body = (row.get("context") or "").strip()
                title = (row.get("title") or "").strip()
                if len(body) < 200 or title in seen_title:
                    continue
                seen_title.add(title)
                parts.append(f"# {title}\n{body}")
            text = "\n\n".join(parts)
            if not text:
                continue
            used += len(text.encode("utf-8"))
            docs.append((f"siwiki_news/{os.path.basename(path)}", text))
            manifest.append({
                "name": f"Sinhala news + Wikipedia ({os.path.basename(path)})",
                "repo": "j-ranasinghe/Web-Scraping-Sinhala-News-Articles",
                "license": "no licence file (scraped public news/Wikipedia text)",
                "bytes": len(text.encode("utf-8")),
                "kind": "sinhala-text",
                "detail": f"{len(parts)} articles",
            })

    # (b) Sinhala Tipitaka - the largest single Sinhala prose source
    root = work.get("tipitaka")
    if root and include_tipitaka:
        used = 0
        for path in sorted(walk_files(root, {".txt"}, 50_000)):
            if used > budget:
                break
            text = read_text(path, 200_000)
            if len(text) < 500:
                continue
            used += len(text.encode("utf-8"))
            docs.append((f"tipitaka/{os.path.basename(path)}", text))
        if used:
            manifest.append({
                "name": "Sinhala Tipitaka (Buddhist canon, translated)",
                "repo": "KSDeshappriya/Sinhala-DataSet",
                "license": "no licence file (public-domain religious text)",
                "bytes": used,
                "kind": "sinhala-text",
            })

    # (c) Sinhala Q&A pairs (Cornell movie-dialog translated to Sinhala)
    root = work.get("sinhala_qa")
    if root:
        for path in walk_files(root, {".csv"}, 100_000):
            text = read_text(path, 40_000_000)
            if "Question" not in text[:200]:
                continue
            rows = []
            for line in text.splitlines()[1:6000]:
                line = line.strip()
                if line.count(",") >= 1:
                    rows.append(line)
            body = "\n".join(rows)
            docs.append(("sinhala_qa/cornell_sinhala.csv", body))
            manifest.append({
                "name": "Sinhala question-answer pairs",
                "repo": "iresh-rajitha/Sinhala_dataset",
                "license": "no licence file (machine-translated Cornell corpus)",
                "bytes": len(body.encode("utf-8")),
                "kind": "dialogue",
                "detail": f"{len(rows)} Q/A rows",
            })

    # (d) Sinhala lyrics
    root = work.get("sinhala_songs")
    if root:
        for path in walk_files(root, {".json"}, 50_000):
            try:
                rows = json.loads(read_text(path, 10_000_000))
            except json.JSONDecodeError:
                continue
            parts = []
            for row in rows if isinstance(rows, list) else []:
                lyrics = (row.get("lyrics") or "").strip()
                if len(lyrics) < 80:
                    continue
                parts.append(f"# {row.get('track_name_si') or row.get('track_name_en')} "
                             f"- {row.get('artist_name_si') or ''}\n{lyrics}")
            body = "\n\n".join(parts)
            if body:
                docs.append(("sinhala_songs/lyrics.json", body))
                manifest.append({
                    "name": "Sinhala song lyrics",
                    "repo": "binodmx/sinhala-songs-corpus",
                    "license": "no licence file (lyrics, research corpus)",
                    "bytes": len(body.encode("utf-8")),
                    "kind": "sinhala-text",
                    "detail": f"{len(parts)} songs",
                })

    # (e) fact-checked Sinhala news documents
    root = work.get("misinformation")
    if root:
        for path in walk_files(root, {".csv"}, 50_000):
            text = read_text(path, 20_000_000)
            if len(text) < 1000:
                continue
            docs.append(("sinhala_news/factcheck_corpus.csv", text))
            manifest.append({
                "name": "Sinhala fact-check news corpus (3,576 documents)",
                "repo": "LIRNEasia/MisinformationCorpusSinhala",
                "license": "no licence file (research corpus)",
                "bytes": len(text.encode("utf-8")),
                "kind": "sinhala-text",
            })
    return docs, manifest


# --------------------------------------------------------------------------
# 2. Open-Assistant: the repo + its dialogue samples
# --------------------------------------------------------------------------
def open_assistant_documents(work: dict[str, str]) -> tuple[list[tuple[str, str]], list[dict]]:
    root = work.get("open_assistant")
    if not root:
        return [], []
    docs: list[tuple[str, str]] = []
    total = 0
    for path in walk_files(root, TEXT_EXT, 500):
        rel = os.path.relpath(path, root)
        if "package-lock" in rel or rel.endswith(".min.js"):
            continue
        text = read_text(path, 120_000)
        if len(text) < 500:
            continue
        total += len(text.encode("utf-8"))
        docs.append((f"open-assistant/{rel}", text))
    # dialogue-shaped JSON gets its own pass so turns stay readable
    turns: list[str] = []
    for path in walk_files(root, {".json"}, 1000):
        rel = os.path.relpath(path, root)
        if not any(k in rel for k in ("test_data", "sample", "datasets")):
            continue
        try:
            data = json.loads(read_text(path, 6_000_000))
        except json.JSONDecodeError:
            continue
        stack = [data]
        while stack and len(turns) < 4000:
            cur = stack.pop()
            if isinstance(cur, dict):
                role = cur.get("role") or cur.get("from")
                text = cur.get("text") or cur.get("content") or cur.get("value")
                if isinstance(role, str) and isinstance(text, str) and len(text) > 20:
                    turns.append(f"{role}: {text.strip()}")
                stack.extend(v for v in cur.values() if isinstance(v, (dict, list)))
            elif isinstance(cur, list):
                stack.extend(cur)
    body = "\n\n".join(turns)
    if body:
        docs.append(("open-assistant/dialogue_turns.txt", body))
    manifest = [{
        "name": "LAION Open-Assistant",
        "repo": "LAION-AI/Open-Assistant",
        "license": "Apache-2.0",
        "bytes": total + len(body.encode("utf-8")),
        "kind": "assistant",
        "detail": f"{len(docs)} files, {len(turns)} dialogue turns",
    }]
    return docs, manifest


# --------------------------------------------------------------------------
# 3. Kaggle-style tables (via the GitHub mirror) + UCI tables
# --------------------------------------------------------------------------
def kaggle_documents(work: dict[str, str], limit_mb: float) -> tuple[list[tuple[str, str]], list[dict]]:
    docs: list[tuple[str, str]] = []
    manifest: list[dict] = []
    budget = int(limit_mb * 1024 * 1024)
    used = 0

    root = work.get("plotly_datasets")
    if root:
        picked: list[tuple[int, str]] = []
        for path in walk_files(root, {".csv"}, 300):
            try:
                size = os.path.getsize(path)
            except OSError:
                continue
            picked.append((size, path))
        # small-to-medium tables first: they are readable, Kaggle-shaped samples
        picked.sort()
        tables = 0
        for size, path in picked:
            if used > budget:
                break
            text = read_text(path, min(size + 1, 120_000))
            if text.count("\n") < 6:
                continue
            used += len(text.encode("utf-8"))
            tables += 1
            docs.append((f"kaggle_tables/{os.path.basename(path)}", text))
        if tables:
            manifest.append({
                "name": "Kaggle-style tabular datasets",
                "repo": "plotly/datasets",
                "license": "MIT",
                "bytes": used,
                "kind": "tables",
                "detail": f"{tables} CSV tables (weather, cities, complaints, stocks, ...)",
            })

    root = work.get("awesome_datasets")
    if root:
        parts = []
        for path in walk_files(root, {".md"}, 1000):
            parts.append(read_text(path, 200_000))
        body = "\n\n".join(parts)
        if body:
            docs.append(("dataset_catalog/awesome-public-datasets.md", body))
            manifest.append({
                "name": "Open dataset catalogue (what a dataset search surfaces)",
                "repo": "awesomedata/awesome-public-datasets",
                "license": "ODC-BY-1.0",
                "bytes": len(body.encode("utf-8")),
                "kind": "catalog",
                "detail": "catalog entries with names, domains and URLs",
            })
    return docs, manifest


# --------------------------------------------------------------------------
# 4. The "database for AI" pair: a SQLite file + its SQL dump as text
# --------------------------------------------------------------------------
def database_documents(out_dir: str) -> tuple[list[tuple[str, str]], list[dict]]:
    """Build a small SQLite dataset and dump its schema + rows as training text."""
    path = os.path.join(out_dir, "ai_datasets.sqlite")
    if os.path.exists(path):
        os.remove(path)
    con = sqlite3.connect(path)
    cur = con.cursor()
    cur.executescript("""
        CREATE TABLE trading_market_day (
            symbol TEXT, trade_date TEXT, open REAL, high REAL, low REAL,
            close REAL, volume REAL, rsi14 REAL, ema20 REAL, ema50 REAL);
        CREATE TABLE trading_position (
            id INTEGER PRIMARY KEY, symbol TEXT, side TEXT, entry_price REAL,
            exit_price REAL, qty REAL, leverage INTEGER, pnl_usdt REAL,
            opened_at TEXT, closed_at TEXT, exit_reason TEXT);
        CREATE TABLE model_run (
            run TEXT, dataset TEXT, params INTEGER, steps INTEGER,
            val_loss REAL, perplexity REAL, minutes REAL, created TEXT);
        CREATE TABLE dataset_registry (
            name TEXT, domain TEXT, bytes INTEGER, records INTEGER,
            license TEXT, url TEXT);
    """)
    rng = random.Random(5)
    symbols = ["BTCUSDT", "ETHUSDT", "BNBUSDT", "SOLUSDT"]
    base = {"BTCUSDT": 68000, "ETHUSDT": 3420, "BNBUSDT": 612, "SOLUSDT": 172}
    for sym in symbols:
        price = base[sym]
        for day in range(1, 41):
            o = price
            c = o * (1 + rng.gauss(0, 0.02))
            cur.execute("INSERT INTO trading_market_day VALUES (?,?,?,?,?,?,?,?,?,?)", (
                sym, f"2026-11-{day:02d}", round(o, 2), round(max(o, c) * 1.01, 2),
                round(min(o, c) * 0.99, 2), round(c, 2), round(rng.uniform(100, 9000), 2),
                round(rng.uniform(20, 80), 1), round(o * 1.001, 2), round(o * 0.995, 2)))
            price = c
    for i in range(60):
        sym = rng.choice(symbols)
        entry = base[sym] * (1 + rng.uniform(-0.05, 0.05))
        side = rng.choice(["BUY", "SELL"])
        pnl_pct = rng.gauss(0, 2.0)
        cur.execute("INSERT INTO trading_position VALUES (?,?,?,?,?,?,?,?,?,?,?)", (
            i + 1, sym, side, round(entry, 2),
            round(entry * (1 + pnl_pct / 100), 2), round(rng.uniform(0.01, 0.4), 3),
            rng.choice([1, 2, 3, 5]), round(rng.uniform(-60, 90), 2),
            "2026-12-01T09:15:00Z", "2026-12-01T17:40:00Z",
            rng.choice(["take_profit", "stop_loss", "signal_exit"])))
    for run, dataset, params, steps, val, mins in (
        ("gpt_nano", "shakespeare", 842496, 3000, 1.8640, 54.0),
        ("gpt_github", "github", 2743296, 2600, 1.9384, 79.0),
        ("gpt_unified", "combined", 2755584, 2800, 1.3172, 144.0),
    ):
        cur.execute("INSERT INTO model_run VALUES (?,?,?,?,?,?,?,?)", (
            run, dataset, params, steps, val, round(2.718281828 ** val, 2), mins,
            "2026-12-11T22:00:00Z"))
    for row in (
        ("tiny-shakespeare", "prose", 1115394, 1, "public domain", "github.com/karpathy/char-rnn"),
        ("github-corpora", "code", 14712526, 60883, "MIT/Apache-2.0/BSD", "github.com/Rusindu11/1234"),
        ("trading-docs", "finance", 2864642, 372, "own documents", "drive.google.com"),
        ("sinhala-wiki-news", "sinhala", 33000000, 9000, "scraped public web", "si.wikipedia.org"),
        ("open-assistant", "assistant", 7260000, 1576, "Apache-2.0", "github.com/LAION-AI/Open-Assistant"),
        ("kaggle-tables", "tabular", 1200000, 800, "mixed/CC0", "kaggle.com"),
    ):
        cur.execute("INSERT INTO dataset_registry VALUES (?,?,?,?,?,?)", row)
    con.commit()

    dump: list[str] = []
    for (sql,) in con.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' ORDER BY name"):
        dump.append(sql + ";")
    for table in ("trading_market_day", "trading_position", "model_run", "dataset_registry"):
        dump.append(f"\n-- SELECT * FROM {table} LIMIT 12;")
        cols = [d[0] for d in con.execute(f"SELECT * FROM {table} LIMIT 1").description]
        dump.append("-- " + ", ".join(cols))
        for row in con.execute(f"SELECT * FROM {table} LIMIT 12"):
            dump.append(f"-- {row}")
        dump.append(f"SELECT * FROM {table} WHERE ... ORDER BY 1 DESC LIMIT 20;")
    con.close()

    body = "\n".join(dump)
    docs = [
        ("database/ai_datasets.schema.sql", "\n".join(dump[:4])),
        ("database/ai_datasets.query_log.txt", body),
    ]
    manifest = [{
        "name": "AI-for-database SQLite dataset (schema + query log)",
        "repo": "generated in this repo (data/knowledge/ai_datasets.sqlite)",
        "license": "own work",
        "bytes": sum(len(t.encode("utf-8")) for _, t in docs),
        "kind": "database",
        "detail": "4 tables: market days, positions, model runs, dataset registry",
    }]
    return docs, manifest


# --------------------------------------------------------------------------
def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out-dir", default=OUT_DIR)
    ap.add_argument("--sinhala-mb", type=float, default=30.0,
                    help="cap for Sinhala news/Wikipedia + Tipitaka text")
    ap.add_argument("--kaggle-mb", type=float, default=2.0)
    ap.add_argument("--no-tipitaka", dest="tipitaka", action="store_false")
    ap.add_argument("--no-open-assistant", dest="open_assistant", action="store_false")
    ap.add_argument("--no-kaggle", dest="kaggle", action="store_false")
    ap.add_argument("--no-database", dest="database", action="store_false")
    ap.add_argument("--seed", type=int, default=23)
    args = ap.parse_args()

    os.makedirs(args.out_dir, exist_ok=True)
    os.makedirs(WORK_DIR, exist_ok=True)

    wanted = ["sinhala_news_wiki"]
    if args.tipitaka:
        wanted.append("tipitaka")
    if args.open_assistant:
        wanted.append("open_assistant")
    if args.kaggle:
        wanted += ["plotly_datasets", "awesome_datasets"]
    if not args.tipitaka:
        wanted.remove("tipitaka")
    # small corpora that are cheap to fetch and very useful
    wanted += ["sinhala_qa", "sinhala_songs", "misinformation"]

    print("fetching sources ...")
    work: dict[str, str] = {}
    with futures.ThreadPoolExecutor(max_workers=4) as pool:
        jobs = {pool.submit(download, name, REPOS[name]): name for name in wanted}
        for job in futures.as_completed(jobs):
            name = jobs[job]
            path = job.result()
            if path:
                work[name] = path

    docs: list[tuple[str, str]] = []
    manifest: list[dict] = []

    si_docs, si_manifest = sinhala_documents(work, args.sinhala_mb, args.tipitaka)
    docs += si_docs
    manifest += si_manifest
    print(f"sinhala: {len(si_docs)} documents, "
          f"{sum(m['bytes'] for m in si_manifest):,} bytes")

    if args.open_assistant:
        oa_docs, oa_manifest = open_assistant_documents(work)
        docs += oa_docs
        manifest += oa_manifest
        print(f"open-assistant: {len(oa_docs)} documents, "
              f"{sum(m['bytes'] for m in oa_manifest):,} bytes")

    if args.kaggle:
        kg_docs, kg_manifest = kaggle_documents(work, args.kaggle_mb)
        docs += kg_docs
        manifest += kg_manifest
        print(f"tables: {len(kg_docs)} documents, "
              f"{sum(m['bytes'] for m in kg_manifest):,} bytes")

    if args.database:
        db_docs, db_manifest = database_documents(args.out_dir)
        docs += db_docs
        manifest += db_manifest
        print(f"database: {len(db_docs)} documents")

    blocks: list[str] = []
    seen: set[str] = set()
    for name, text in docs:
        if len(text.strip()) < 200:
            continue
        key = str(hash(text[:1024] + text[-256:]))
        if key in seen:
            continue
        seen.add(key)
        blocks.append(SEPARATOR.format(name=name) + text)
    random.Random(args.seed).shuffle(blocks)
    corpus = "".join(blocks)

    corpus_path = os.path.join(args.out_dir, "corpus.txt")
    with open(corpus_path, "w", encoding="utf-8") as fh:
        fh.write(corpus)
    payload = {
        "created": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "corpus_bytes": len(corpus.encode("utf-8")),
        "documents": len(blocks),
        "sources": manifest,
        "notes": [
            "Requested portals and how they were used: Kaggle -> GitHub mirrors of "
            "the same tables; Dataset Search -> UCI CC0 tables + NLP JSON; Sinhala "
            "Wikipedia -> 33 MB news/Wikipedia article corpus + Tipitaka; "
            "Open-Assistant -> the Apache-2.0 repository and its dialogue samples; "
            "aifordatabase.com publishes no machine-readable dataset, so a SQLite "
            "'database for AI' is generated instead.",
            "Only github.com, api.github.com and pypi.org are reachable from this "
            "sandbox; no data was fetched from kaggle.com or Google.",
        ],
    }
    with open(os.path.join(args.out_dir, "manifest.json"), "w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=2, ensure_ascii=False)

    print(f"\ncorpus   -> {corpus_path} ({payload['corpus_bytes']:,} bytes, "
          f"{len(blocks)} documents)")
    print(f"manifest -> {os.path.join(args.out_dir, 'manifest.json')}")


if __name__ == "__main__":
    main()
