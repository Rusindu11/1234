#!/usr/bin/env python3
"""
Turn the raw text sources into a clean, deduplicated Sinhala/English corpus.

Pipeline
--------
1. read the plain-text sources produced by data/fetch_data.py
2. split into paragraphs, normalise whitespace
3. deduplicate paragraphs
     - exact duplicates by hash
     - near duplicates by a 6-hash MinHash signature (repeated news boilerplate,
       chorus repeats, .etc)
4. pack paragraphs into ~1k-char blocks, deduplicate blocks again
5. sample to the target size / language ratio
6. shuffle, split 98/2 *randomly* so the validation set has the same
   distribution as training (a tail split would have been all English)
7. write corpus.txt, train.bin, val.bin, meta.json

Usage:
    python data/prepare.py --total-chars 2800000 --si-fraction 0.7
"""

import argparse
import hashlib
import json
import os
import zlib

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEXT = os.path.join(ROOT, "data", "text")
DATA = os.path.join(ROOT, "data")

CHUNK_CHARS = 1000
VAL_FRACTION = 0.02
K = 8          # shingle size
N_HASH = 6     # number of minhash permutations


def log(msg):
    print(f"[prepare] {msg}", flush=True)


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def norm(text):
    return " ".join(text.split())


def paragraphs(text):
    for para in text.split("\n\n"):
        p = norm(para)
        if len(p) >= 60:
            yield p


def minhash_sig(text):
    """Cheap MinHash signature of 8-gram shingles: 6 independent permutations."""
    grams = [zlib.crc32(text[i:i + K].encode()) for i in range(0, max(1, len(text) - K), 2)]
    if not grams:
        return None
    sig = []
    for i in range(N_HASH):
        mult = (2654435761 * (i + 1)) & 0xFFFFFFFF
        sig.append(min(((g * mult) ^ (i * 0x9E3779B1)) & 0xFFFFFFFF for g in grams))
    return tuple(sig)


def dedupe_paragraphs(paras):
    seen_exact = set()
    seen_sig = set()
    kept = []
    for p in paras:
        h = hashlib.md5(p.encode()).hexdigest()
        if h in seen_exact:
            continue
        sig = minhash_sig(p)
        if sig is not None and sig in seen_sig:
            continue
        seen_exact.add(h)
        if sig is not None:
            seen_sig.add(sig)
        kept.append(p)
    return kept


def pack_blocks(paras, size=CHUNK_CHARS):
    blocks, buf = [], ""
    for p in paras:
        if len(buf) + len(p) + 1 > size and buf:
            blocks.append(buf.strip())
            buf = ""
        buf += p + "\n"
    if buf.strip():
        blocks.append(buf.strip())
    return blocks


def dedupe_blocks(blocks):
    seen, out = set(), []
    for b in blocks:
        h = hashlib.md5(b.encode()).hexdigest()
        if h in seen:
            continue
        seen.add(h)
        out.append(b)
    return out


def is_sinhala(b):
    return any("\u0d80" <= ch <= "\u0dff" for ch in b)


def take_blocks(blocks, target_chars, rng):
    """Sample blocks until we have roughly target_chars of text."""
    idx = rng.permutation(len(blocks))
    out, total = [], 0
    for i in idx:
        b = blocks[int(i)]
        out.append(b)
        total += len(b) + 2
        if total >= target_chars:
            break
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--total-chars", type=int, default=2_800_000)
    ap.add_argument("--si-fraction", type=float, default=0.7)
    ap.add_argument("--seed", type=int, default=1337)
    args = ap.parse_args()

    rng = np.random.default_rng(args.seed)

    si_src = ""
    for name in ("si_news.txt", "si_lyrics.txt"):
        path = os.path.join(TEXT, name)
        if not os.path.exists(path):
            raise SystemExit(f"missing {path} - run data/fetch_data.py first")
        si_src += read(path) + "\n\n"
    en_src = read(os.path.join(TEXT, "en_shakespeare.txt"))

    # ---- paragraphs + dedupe ----
    si_paras_all = list(paragraphs(si_src))
    en_paras_all = list(paragraphs(en_src))
    si_paras = dedupe_paragraphs(si_paras_all)
    en_paras = dedupe_paragraphs(en_paras_all)
    log(f"paragraphs: sinhala {len(si_paras_all)} -> {len(si_paras)} "
        f"(dropped {len(si_paras_all)-len(si_paras)})")
    log(f"paragraphs: english {len(en_paras_all)} -> {len(en_paras)} "
        f"(dropped {len(en_paras_all)-len(en_paras)})")

    si_blocks = dedupe_blocks(pack_blocks(si_paras))
    en_blocks = dedupe_blocks(pack_blocks(en_paras))
    si_chars = sum(len(b) for b in si_blocks)
    en_chars = sum(len(b) for b in en_blocks)
    log(f"unique blocks: sinhala {len(si_blocks)} ({si_chars/1e6:.2f}M chars) | "
        f"english {len(en_blocks)} ({en_chars/1e6:.2f}M chars)")

    # ---- how much of each language can we use? ----
    want_si = args.total_chars * args.si_fraction
    want_en = args.total_chars * (1 - args.si_fraction)
    take_en = min(want_en, en_chars)
    take_si = min(want_si, si_chars, args.total_chars - take_en)

    si_taken = take_blocks(si_blocks, take_si, rng)
    en_taken = take_blocks(en_blocks, take_en, rng)
    log(f"sampled: sinhala {sum(map(len, si_taken))/1e6:.2f}M | "
        f"english {sum(map(len, en_taken))/1e6:.2f}M")

    # ---- shuffle everything, then split ----
    blocks = si_taken + en_taken
    order = rng.permutation(len(blocks))
    blocks = [blocks[int(i)] for i in order]
    corpus = "\n\n".join(blocks)

    n_val_chars = int(len(corpus) * VAL_FRACTION)
    split_at = len(corpus) - n_val_chars
    split_at = corpus.rfind("\n\n", 0, split_at)
    train_txt, val_txt = corpus[:split_at], corpus[split_at:].strip()

    # ---- vocabulary (character level) ----
    chars = sorted(set(corpus))
    stoi = {c: i for i, c in enumerate(chars)}
    log(f"vocab: {len(chars)} symbols "
        f"({sum(1 for c in chars if chr(0x0D80) <= c <= chr(0x0DFF))} Sinhala)")

    train_ids = np.array([stoi[c] for c in train_txt], dtype=np.uint16)
    val_ids = np.array([stoi[c] for c in val_txt], dtype=np.uint16)
    train_ids.tofile(os.path.join(DATA, "train.bin"))
    val_ids.tofile(os.path.join(DATA, "val.bin"))
    with open(os.path.join(DATA, "corpus.txt"), "w", encoding="utf-8") as f:
        f.write(corpus)

    si_share = sum(len(b) for b in blocks if is_sinhala(b)) / max(1, len(corpus))
    meta = {
        "vocab": chars,
        "vocab_size": len(chars),
        "train_tokens": int(len(train_ids)),
        "val_tokens": int(len(val_ids)),
        "sinhala_char_share": round(float(si_share), 4),
        "sources": {
            "si_news": "LIRNEasia/MisinformationCorpusSinhala (CC BY 4.0)",
            "si_lyrics": "binodmx/sinhala-songs-corpus (MIT)",
            "en": "Tiny Shakespeare (public domain)",
        },
    }
    with open(os.path.join(DATA, "meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)

    log(f"corpus: {len(corpus):,} chars | train {len(train_ids):,} | val {len(val_ids):,} "
        f"| sinhala share {si_share:.1%}")
    log("done. next: python tinylm/train.py")


if __name__ == "__main__":
    main()
