#!/usr/bin/env python3
"""Prepare training data.

Usage
-----
    python scripts/prepare_data.py                      # default: bundled corpus
    python scripts/prepare_data.py --input my.txt       # your own text
    python scripts/prepare_data.py --input my.txt --tokenizer char

The corpus is tokenised to ``data/<name>_train.bin`` / ``data/<name>_val.bin``
as raw ``uint16`` files so the training loop can memory-map them.
"""

from __future__ import annotations

import argparse
import os
import sys
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np  # noqa: E402

from minigpt.data import write_tokens  # noqa: E402
from minigpt.tokenizer import ByteTokenizer, CharTokenizer  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_URL = (
    "https://raw.githubusercontent.com/karpathy/char-rnn/master/data/"
    "tinyshakespeare/input.txt"
)


def fetch(url: str, path: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    print(f"downloading {url}")
    with urllib.request.urlopen(url, timeout=60) as resp, open(path, "wb") as fh:
        fh.write(resp.read())
    print(f"saved {path} ({os.path.getsize(path):,} bytes)")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--input", default=os.path.join(ROOT, "data", "corpus.txt"),
                    help="raw text file (downloaded if missing)")
    ap.add_argument("--url", default=DEFAULT_URL, help="fallback download URL")
    ap.add_argument("--tokenizer", choices=["byte", "char"], default="byte")
    ap.add_argument("--name", default="shakespeare", help="prefix for output files")
    ap.add_argument("--val-fraction", type=float, default=0.1)
    args = ap.parse_args()

    if not os.path.exists(args.input):
        fetch(args.url, args.input)

    with open(args.input, "r", encoding="utf-8") as fh:
        text = fh.read()
    print(f"corpus: {len(text):,} characters")

    if args.tokenizer == "char":
        tok = CharTokenizer.from_text(text)
    else:
        tok = ByteTokenizer()

    ids = np.asarray(tok.encode(text), dtype=np.int64)
    print(f"tokens: {len(ids):,}  vocab: {tok.vocab_size}")

    split = int((1.0 - args.val_fraction) * len(ids))
    train_ids, val_ids = ids[:split], ids[split:]

    tok_path = os.path.join(ROOT, "data", f"{args.name}_tokenizer.json")
    tok.save(tok_path)
    train_path = os.path.join(ROOT, "data", f"{args.name}_train.bin")
    val_path = os.path.join(ROOT, "data", f"{args.name}_val.bin")
    write_tokens(train_ids, train_path)
    write_tokens(val_ids, val_path)

    print(f"train tokens: {len(train_ids):,} -> {train_path}")
    print(f"val   tokens: {len(val_ids):,} -> {val_path}")
    print(f"tokenizer    -> {tok_path}")


if __name__ == "__main__":
    main()
