#!/usr/bin/env python3
"""Merge every corpus into the single training set for the unified model.

Before this script there were two models with two corpora.  ``merge_corpora.py``
produces one corpus that contains *all* of it:

    data/corpus.txt                 Tiny Shakespeare   (1.1 MB, prose)
    data/github/corpus.txt          GitHub source code (14.7 MB, 84 repos)
    data/trading/corpus.txt         trading material   (2.9 MB: your documents,
                                    licensed trading repos, market-data tables)
    data/knowledge/corpus.txt       Sinhala Wikipedia/news + Tipitaka + Q&A,
                                    Open-Assistant, Kaggle-style tables,
                                    AI-database dump  (69 MB)

Documents are shuffled so the model does not spend thousands of steps inside a
single domain, and every document keeps a ``# source:`` header so a sample can
always be traced back to where it came from.

Usage
-----
    python scripts/merge_corpora.py
    python scripts/merge_corpora.py --out-dir data/merged --seed 21
"""

from __future__ import annotations

import argparse
import json
import os
import random
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

DEFAULT_INPUTS = [
    ("shakespeare", os.path.join(ROOT, "data", "corpus.txt")),
    ("github", os.path.join(ROOT, "data", "github", "corpus.txt")),
    ("trading", os.path.join(ROOT, "data", "trading", "corpus.txt")),
    ("sinhala", os.path.join(ROOT, "data", "knowledge", "corpus.txt")),
]

SEPARATOR = "\n\n# ===== domain: {domain} | source: {name} =====\n\n"

# The knowledge corpus mixes five kinds of text under one file. Tagging all of it
# as one domain made the model believe ``import aiohttp`` is Sinhala, so each
# document is re-labelled by the prefix of its source name.
DOC_DOMAIN_PREFIXES = {
    "open-assistant": "assistant",
    "kaggle_tables": "tables",
    "database": "database",
    "sinhala_qa": "sinhala",
    "sinhala_news": "sinhala",
    "siwiki_news": "sinhala",
    "tipitaka": "sinhala",
}


def split_documents(text: str, domain: str) -> list[tuple[str, str]]:
    """Split a corpus into (name, body) pairs.

    The GitHub and trading corpora already carry ``# ===== source: x =====``
    markers; Shakespeare is one continuous text, so it is chunked on act and
    scene headings.
    """
    marker = "# ===== source: "
    docs: list[tuple[str, str]] = []
    if marker in text:
        for chunk in text.split(marker)[1:]:
            name, _, body = chunk.partition(" =====\n")
            docs.append((name.strip(), body.lstrip("\n")))
        return docs

    if domain == "shakespeare":
        # Keep whole scenes together when act/scene headings exist; otherwise
        # (this edition has none) fall back to ~40 KB blocks.
        import re
        parts = re.split(r"(?m)^(ACT [IVX]+\.?|SCENE [IVX]+\.)", text)
        if len(parts) == 1:
            return [(f"tinyshakespeare-part{i // 40_000:03d}", text[i:i + 40_000])
                    for i in range(0, len(text), 40_000)]
        buf = parts[0]
        for i in range(1, len(parts), 2):
            heading, body = parts[i], parts[i + 1]
            piece = heading + body
            if len(buf) + len(piece) > 40_000 and buf.strip():
                docs.append(("tinyshakespeare", buf))
                buf = ""
            buf += piece
        if buf.strip():
            docs.append(("tinyshakespeare", buf))
        return docs

    for i in range(0, len(text), 60_000):
        docs.append((f"{domain}-part{i // 60_000:03d}", text[i:i + 60_000]))
    return docs


def document_domain(domain: str, name: str) -> str:
    """Return the domain a single document belongs to."""
    if domain != "sinhala":
        return domain
    prefix = name.split("/", 1)[0]
    return DOC_DOMAIN_PREFIXES.get(prefix, domain)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out-dir", default=os.path.join(ROOT, "data", "combined"))
    ap.add_argument("--seed", type=int, default=17)
    ap.add_argument("--inputs", nargs="*", default=None,
                    help="override the default domain=path pairs (domain:path)")
    args = ap.parse_args()

    inputs = DEFAULT_INPUTS
    if args.inputs:
        inputs = []
        for item in args.inputs:
            domain, _, path = item.partition(":")
            inputs.append((domain, path))

    blocks: list[str] = []
    report: dict[str, dict] = {}
    for domain, path in inputs:
        if not os.path.exists(path):
            print(f"  ! missing corpus for {domain}: {path}")
            continue
        text = open(path, encoding="utf-8", errors="replace").read()
        docs = split_documents(text, domain)
        counts: dict[str, int] = {}
        sizes: dict[str, int] = {}
        for name, body in docs:
            doc_domain = document_domain(domain, name)
            counts[doc_domain] = counts.get(doc_domain, 0) + 1
            sizes[doc_domain] = sizes.get(doc_domain, 0) + len(body.encode("utf-8"))
            blocks.append(SEPARATOR.format(domain=doc_domain, name=name) + body)
        report[domain] = {
            "path": os.path.relpath(path, ROOT),
            "documents": len(docs),
            "bytes": len(text.encode("utf-8")),
            "by_domain": counts,
        }
        for doc_domain, n in sorted(counts.items()):
            print(f"  {doc_domain:<12} {sizes[doc_domain]:>12,} bytes  {n:>5} documents")

    # One global shuffle with a fixed seed: reproducible, and it mixes the five
    # domains well enough that the validation tail contains all of them.
    random.Random(args.seed).shuffle(blocks)
    corpus = "".join(blocks)

    os.makedirs(args.out_dir, exist_ok=True)
    corpus_path = os.path.join(args.out_dir, "corpus.txt")
    with open(corpus_path, "w", encoding="utf-8") as fh:
        fh.write(corpus)

    split_totals: dict[str, dict] = {}
    for domain, info in report.items():
        for doc_domain, n in info.get("by_domain", {domain: info["documents"]}).items():
            entry = split_totals.setdefault(doc_domain, {"documents": 0, "bytes": 0})
            entry["documents"] += n
    for block in blocks:
        doc_domain = block.split("domain: ", 1)[-1].split(" |", 1)[0]
        if doc_domain in split_totals:
            split_totals[doc_domain]["bytes"] += len(block.encode("utf-8"))

    manifest = {
        "created": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "corpus_bytes": len(corpus.encode("utf-8")),
        "documents": len(blocks),
        "domains": report,
        "domains_split": split_totals,
        "notes": [
            "One corpus for one model: Shakespeare prose + GitHub code + trading "
            "documents, licensed trading repositories and market-data tables.",
            "Shuffled with the same seed for every rebuild so runs stay reproducible.",
        ],
    }
    with open(os.path.join(args.out_dir, "manifest.json"), "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=2)

    print(f"\nmerged corpus -> {corpus_path}")
    print(f"{manifest['corpus_bytes']:,} bytes, {manifest['documents']} documents")


if __name__ == "__main__":
    main()
