#!/usr/bin/env python3
"""Sample the model and measure *how well-formed* the output is.

A byte-level tokeniser has no idea that a Sinhala letter costs three bytes, so a
small model happily emits the first byte of ``න`` and then wanders off into
random continuation bytes. Perplexity does not show that; this script does.

For every domain it draws continuations from real corpus prompts and reports:

* ``utf8``  — share of samples that decode as valid UTF-8 at all
* ``clean`` — share whose decoded text has no replacement char (``U+FFFD``)
* ``script``— for Sinhala prompts, share of characters inside the Sinhala block

    python scripts/sample_quality.py
    python scripts/sample_quality.py --checkpoint checkpoints/gpt_unified.npz --samples 12
"""

from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np  # noqa: E402

from minigpt import GPT, load_tokenizer  # noqa: E402
from scripts.eval_domains import pick, scan_windows  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

SINHALA = (0x0D80, 0x0DFF)


def sinhala_share(text: str) -> float:
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return 0.0
    return sum(1 for c in letters if SINHALA[0] <= ord(c) <= SINHALA[1]) / len(letters)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--checkpoint", default=os.path.join(ROOT, "checkpoints", "gpt_unified_v3.npz"))
    ap.add_argument("--corpus", default=os.path.join(ROOT, "data", "combined", "corpus.txt"))
    ap.add_argument("--train", default=None)
    ap.add_argument("--samples", type=int, default=10,
                    help="continuations per domain")
    ap.add_argument("--tokens", type=int, default=120)
    ap.add_argument("--temperature", type=float, default=0.7)
    ap.add_argument("--top-k", type=int, default=40)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--show", type=int, default=1, help="examples to print per domain")
    args = ap.parse_args()

    model, meta = GPT.load(args.checkpoint)
    stem = os.path.splitext(os.path.basename(args.checkpoint))[0]
    data_stem = meta.get("data_name") or stem.removeprefix("gpt_")
    tok_path = os.path.join(ROOT, "data", f"{data_stem}_tokenizer.json")
    train_path = args.train or os.path.join(ROOT, "data", f"{data_stem}_train.bin")
    if not os.path.exists(tok_path):
        # Legacy checkpoints use the original combined byte tokenizer.
        tok_path = os.path.join(ROOT, "data", "combined_tokenizer.json")
    tok = load_tokenizer(tok_path)
    block = model.cfg.block_size
    print(f"checkpoint {os.path.basename(args.checkpoint)}  step {meta.get('step')}  "
          f"val {meta.get('val_loss', float('nan')):.4f}  temp {args.temperature}")

    tokens = np.memmap(train_path, dtype=np.uint16, mode="r")
    windows = scan_windows(train_path, block, args.samples,
                          limit=len(tokens) - block - 1, tokenizer=tok)
    if not windows:
        raise SystemExit("no domain markers found in the token file")

    summary = {}
    for domain in sorted(windows):
        starts = pick(windows[domain], args.samples)
        ok_utf8 = clean = 0
        script_scores = []
        shown = 0
        for i, start in enumerate(starts):
            ids = np.asarray(tokens[start:start + 32]).astype(np.int64)
            if len(ids) < 8:
                continue
            prompt = tok.decode(ids.tolist())
            out = model.generate(ids[None, :],
                                 max_new_tokens=args.tokens,
                                 temperature=args.temperature,
                                 top_k=args.top_k,
                                 top_p=0.92,
                                 repetition_penalty=1.12,
                                 no_repeat_ngram=3,
                                 seed=args.seed + i)
            raw = tok.decode(out[0].tolist())
            try:
                text = raw.encode("utf-8", "replace").decode("utf-8")
            except UnicodeDecodeError:
                text = raw
            # count a sample as valid UTF-8 when no byte had to be replaced
            valid = "\ufffd" not in text
            ok_utf8 += int(valid)
            clean += int(valid and text.strip() != "")
            if domain in ("sinhala", "trading"):
                script_scores.append(sinhala_share(text[len(prompt):]))
            if shown < args.show:
                print(f"\n  [{domain}] prompt: {prompt[-60:]!r}")
                print(f"           -> {text[len(prompt):][:200]!r}")
                shown += 1
        n = max(1, len(starts))
        entry = {
            "samples": n,
            "valid_utf8_pct": round(100 * ok_utf8 / n, 1),
            "clean_pct": round(100 * clean / n, 1),
        }
        if script_scores:
            entry["sinhala_chars_pct"] = round(100 * float(np.mean(script_scores)), 1)
        summary[domain] = entry
        print(f"  {domain:<12} utf8 {entry['valid_utf8_pct']:5.1f}%  "
              f"clean {entry['clean_pct']:5.1f}%"
              + (f"  sinhala-chars {entry['sinhala_chars_pct']:5.1f}%"
                 if "sinhala_chars_pct" in entry else ""))

    out = os.path.join(ROOT, "checkpoints", f"sample_quality_{stem}.json")
    with open(out, "w") as fh:
        json.dump({"checkpoint": os.path.basename(args.checkpoint),
                   "step": meta.get("step"),
                   "temperature": args.temperature,
                   "domains": summary}, fh, indent=2)
    print(f"\nwrote {out}")


if __name__ == "__main__":
    main()
