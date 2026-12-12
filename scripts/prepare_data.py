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
from minigpt.bpetok import BPETokenizer  # noqa: E402
from minigpt.tokenizer import ByteTokenizer, CharTokenizer  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_URL = (
    "https://raw.githubusercontent.com/karpathy/char-rnn/master/data/"
    "tinyshakespeare/input.txt"
)


def write_chunk(fh, ids: list[int]) -> None:
    """Append ints to an open binary file as uint16 (vocab sizes here are < 64k)."""
    np.asarray(ids, dtype=np.uint16).tofile(fh)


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
    ap.add_argument("--tokenizer", choices=["byte", "char", "bpe"], default="byte",
                    help="bpe learns character-safe merges (recommended for Sinhala)")
    ap.add_argument("--vocab-size", type=int, default=4096,
                    help="vocabulary size for --tokenizer bpe")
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
    elif args.tokenizer == "bpe":
        print(f"learning {args.vocab_size}-token BPE over {len(text):,} characters ...")
        tok = BPETokenizer.train(text, vocab_size=args.vocab_size)
        print(f"learned {tok.vocab_size} tokens "
              f"({len(tok.chars)} base characters, {len(tok.merges)} merges)")
    else:
        tok = ByteTokenizer()

    tok_path = os.path.join(ROOT, "data", f"{args.name}_tokenizer.json")
    tok.save(tok_path)
    train_path = os.path.join(ROOT, "data", f"{args.name}_train.bin")
    val_path = os.path.join(ROOT, "data", f"{args.name}_val.bin")

    if args.tokenizer == "bpe":
        # A 55 M-character corpus is ~100 M Python ints if encoded in one go,
        # which does not fit in this box's 3 GB. Encode it in chunks and stream
        # each chunk straight to disk, splitting train/val on the byte boundary
        # of the corpus.
        total_chars = len(text)
        split_char = int((1.0 - args.val_fraction) * total_chars)
        chunk_chars = 250_000
        train_ids: list[int] = []
        val_ids: list[int] = []
        buf: list[int] = []
        buf_kind = "train"
        with open(train_path, "wb") as f_train, open(val_path, "wb") as f_val:
            for start in range(0, total_chars, chunk_chars):
                piece = text[start:start + chunk_chars]
                kind = "train" if start < split_char else "val"
                if kind != buf_kind and buf:
                    write_chunk(f_train if buf_kind == "train" else f_val, buf)
                    (train_ids if buf_kind == "train" else val_ids).append(len(buf))
                    buf = []
                buf_kind = kind
                buf.extend(tok.encode(piece))
                if len(buf) >= 1_000_000:
                    write_chunk(f_train if kind == "train" else f_val, buf)
                    (train_ids if kind == "train" else val_ids).append(len(buf))
                    buf = []
            if buf:
                write_chunk(f_train if buf_kind == "train" else f_val, buf)
                (train_ids if buf_kind == "train" else val_ids).append(len(buf))
        n_train, n_val = sum(train_ids), sum(val_ids)
    else:
        ids = np.asarray(tok.encode(text), dtype=np.int64)
        print(f"tokens: {len(ids):,}  vocab: {tok.vocab_size}")
        split = int((1.0 - args.val_fraction) * len(ids))
        n_train, n_val = split, len(ids) - split
        write_tokens(ids[:split], train_path)
        write_tokens(ids[split:], val_path)

    print(f"train tokens: {n_train:,} -> {train_path}")
    print(f"val   tokens: {n_val:,} -> {val_path}")
    print(f"tokenizer    -> {tok_path}")


if __name__ == "__main__":
    main()
