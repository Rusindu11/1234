#!/usr/bin/env python3
"""Score a checkpoint separately on every domain of the merged corpus.

The merged corpus tags each document with ``# ===== domain: <name> | source:``.
This script finds those markers and reports the mean cross-entropy on the text
that follows each one. That is the only honest way to compare a model trained on
five very different kinds of text — a single averaged loss hides which domain is
weak.

Memory matters here: token files are large and the training box has 3 GB. The
marker scan streams chunks and the windows are read through ``np.memmap`` rather
than being loaded whole. Reported spans are token counts (not bytes).

    python scripts/eval_domains.py
    python scripts/eval_domains.py --checkpoint checkpoints/gpt_unified.npz --blocks 40

Output is a small table plus ``checkpoints/eval_domains_<model>.json``.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np  # noqa: E402

from minigpt import GPT, load_tokenizer  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOMAIN_RE = re.compile(rb"# ===== domain: (\w+) \| source: ")
CHUNK = 8 << 20


def scan_windows(path: str, block: int, per_domain: int, limit: int | None = None,
                 tokenizer=None):
    """Stream uint16 token ids and find domain marker token offsets.

    Byte-token files preserve a direct byte-to-token offset, so markers can be
    scanned as bytes. For BPE, decode bounded token chunks and map each matched
    text position back to the token index using per-token decoded byte lengths.
    """
    windows: dict[str, list[int]] = {}
    offset = 0
    if tokenizer is None:
        carry = b""
        read_tokens = CHUNK // 2
        with open(path, "rb") as fh:
            while True:
                chunk = np.fromfile(fh, dtype=np.uint16, count=read_tokens)
                if len(chunk) == 0:
                    break
                buf = carry + chunk.astype(np.uint8).tobytes()
                base = offset - len(carry)
                offset += len(chunk)
                for match in DOMAIN_RE.finditer(buf):
                    abs_pos = base + match.end()
                    if limit is not None and abs_pos >= limit:
                        continue
                    newline = buf.find(b"\n", match.end())
                    start = base + (newline + 1 if newline != -1 else match.end())
                    if start + block >= (limit if limit is not None else 1 << 62):
                        continue
                    bucket = windows.setdefault(match.group(1).decode(), [])
                    if len(bucket) < per_domain * 3:
                        bucket.append(start)
                carry = buf[-64:]
        return windows

    read_tokens = 65_536
    carry_ids: list[int] = []
    with open(path, "rb") as fh:
        while True:
            chunk = np.fromfile(fh, dtype=np.uint16, count=read_tokens)
            if len(chunk) == 0:
                break
            ids = carry_ids + chunk.tolist()
            base = offset - len(carry_ids)
            # Token strings are whole UTF-8 strings. Keep a token-to-byte map so
            # regex match offsets can be translated back to token offsets.
            pieces = [tokenizer.itos.get(int(i), "<unk>") for i in ids]
            ends = np.empty(len(pieces), dtype=np.int64)
            total = 0
            for i, piece in enumerate(pieces):
                total += len(piece.encode("utf-8"))
                ends[i] = total
            buf = "".join(pieces).encode("utf-8")
            for match in DOMAIN_RE.finditer(buf):
                marker_token = int(np.searchsorted(ends, match.start(), side="right"))
                abs_marker = base + marker_token
                # Ignore matches entirely inside the overlap from the last read.
                if abs_marker < offset:
                    continue
                abs_pos = base + int(np.searchsorted(ends, match.end(), side="right"))
                if limit is not None and abs_pos >= limit:
                    continue
                newline = buf.find(b"\n", match.end())
                if newline == -1:
                    continue
                # Begin at the first token after the one containing the newline;
                # a BPE token can span the newline and initial body characters.
                local_start = int(np.searchsorted(ends, newline + 1, side="left")) + 1
                start = base + local_start
                if start + block >= (limit if limit is not None else 1 << 62):
                    continue
                bucket = windows.setdefault(match.group(1).decode(), [])
                if len(bucket) < per_domain * 3:
                    bucket.append(start)
            offset += len(chunk)
            carry_ids = ids[-128:]
    return windows


def pick(starts: list[int], per_domain: int) -> list[int]:
    if not starts:
        return []
    step = max(1, len(starts) // per_domain)
    return starts[::step][:per_domain]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--checkpoint", default=os.path.join(ROOT, "checkpoints", "gpt_unified_v3.npz"))
    ap.add_argument("--val", default=None, help="defaults to the checkpoint's own token file")
    ap.add_argument("--train", default=None)
    ap.add_argument("--blocks", type=int, default=20,
                    help="windows per domain (each is one full context)")
    ap.add_argument("--no-fallback", action="store_true",
                    help="never score on training tokens (leaves sparse domains out)")
    args = ap.parse_args()

    model, meta = GPT.load(args.checkpoint)
    block = model.cfg.block_size

    # The checkpoint knows which tokeniser it was trained with; v2 uses the
    # byte tokeniser (vocab 256), v3 the 4096-token BPE. Pick the matching
    # token files unless the caller overrode them.
    stem = os.path.splitext(os.path.basename(args.checkpoint))[0]
    data_name = meta.get("data_name") or stem.replace("gpt_", "")
    tok_path = os.path.join(ROOT, "data", f"{data_name}_tokenizer.json")
    tokenizer = None
    if os.path.exists(tok_path):
        tokenizer = load_tokenizer(tok_path)
    elif model.cfg.vocab_size != 256:
        raise FileNotFoundError(
            f"tokenizer required for vocab_size={model.cfg.vocab_size}: {tok_path}"
        )
    val_path = args.val or os.path.join(ROOT, "data", f"{data_name}_val.bin")
    train_path = args.train or os.path.join(ROOT, "data", f"{data_name}_train.bin")
    args.val, args.train = val_path, train_path
    val_tokens = np.memmap(args.val, dtype=np.uint16, mode="r")
    print(f"checkpoint {os.path.basename(args.checkpoint)}  step {meta.get('step')}  "
          f"val {meta.get('val_loss', float('nan')):.4f}  block {block}")
    print(f"validation tokens: {len(val_tokens):,}")

    val_windows = {d: pick(s, args.blocks)
                   for d, s in scan_windows(args.val, block, args.blocks,
                                            tokenizer=tokenizer).items()}

    # The val split is only ~3% of an 88 MB corpus, so a short domain can end up
    # with one window or none. Mine the training stream for the rest and mark
    # those numbers as not-quite-held-out.
    borrowed: dict[str, int] = {}
    if not args.no_fallback and os.path.exists(args.train):
        train_tokens = np.memmap(args.train, dtype=np.uint16, mode="r")
        extra = scan_windows(args.train, block, args.blocks,
                            limit=len(train_tokens) - block - 1,
                            tokenizer=tokenizer)
        for domain, starts in extra.items():
            have = val_windows.get(domain, [])
            if len(have) < max(3, args.blocks // 4):
                need = args.blocks - len(have)
                add = pick(starts, need)
                if add:
                    val_windows[domain] = have + add
                    borrowed[domain] = len(add)
    else:
        train_tokens = None

    def window(start: int, domain: str):
        """Return the token window and where it came from."""
        val_picks = set(pick(scan_windows(args.val, block, args.blocks,
                                         tokenizer=tokenizer).get(domain, []),
                             args.blocks))
        if start in val_picks:
            return val_tokens, "val"
        return train_tokens, "train"

    results = {}
    total_tokens = 0
    weighted = 0.0
    model.eval()
    for domain in sorted(val_windows):
        starts = val_windows[domain]
        losses = []
        n_val = 0
        for start in starts:
            source, kind = window(start, domain)
            if source is None:
                continue
            ids = np.asarray(source[start:start + block + 1]).astype(np.int64)
            if len(ids) < block + 1:
                continue
            if kind == "val":
                n_val += 1
            _, loss = model(ids[None, :-1], ids[None, 1:])
            losses.append(float(loss.data))
        if not losses:
            continue
        mean = float(np.mean(losses))
        span = len(losses) * block
        results[domain] = {
            "windows": len(losses),
            "val_windows": n_val,
            "tokens": span,
            "loss": round(mean, 4),
            "perplexity": round(math.exp(mean), 2),
            "scored_on": "val+train" if domain in borrowed else "val",
        }
        total_tokens += span
        weighted += mean * span
        flag = " *" if domain in borrowed else ""
        print(f"  {domain:<12} {len(losses):3d} windows  {span:6d} bytes  "
              f"loss {mean:6.3f}  ppl {math.exp(mean):7.2f}{flag}")

    if total_tokens:
        overall = weighted / total_tokens
        print(f"\n  {'all':<12} {total_tokens:6d} tokens loss {overall:6.3f}  "
              f"ppl {math.exp(overall):7.2f}")
    if borrowed:
        print("\n  * partly scored on training text (that domain is too rare in the val split)")

    stem = os.path.splitext(os.path.basename(args.checkpoint))[0]
    out = os.path.join(ROOT, "checkpoints", f"eval_domains_{stem}.json")
    with open(out, "w") as fh:
        json.dump({
            "checkpoint": os.path.basename(args.checkpoint),
            "step": meta.get("step"),
            "val_loss": meta.get("val_loss"),
            "blocks_per_domain": args.blocks,
            "block_size": block,
            "domains": results,
            "scored_on_train": sorted(borrowed),
        }, fh, indent=2)
    print(f"\nwrote {out}")


if __name__ == "__main__":
    main()
