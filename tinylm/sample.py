#!/usr/bin/env python3
"""
Generate text from a trained TinyLM checkpoint.

    python tinylm/sample.py --prompt "ශ්‍රී ලංකාව" --tokens 200
"""

import argparse
import json
import os
import sys

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from tinylm.gpt import generate  # noqa: E402
from tinylm.tokenizer import CharTokenizer  # noqa: E402


def load():
    meta = json.load(open(os.path.join(ROOT, "weights", "meta.json"), encoding="utf-8"))
    params = {k: v.astype(np.float32) for k, v in np.load(os.path.join(ROOT, "weights", "model.npz")).items()}
    cfg = {k: meta[k] for k in ("vocab_size", "n_layer", "n_head", "n_embd", "block_size")}
    return params, cfg, CharTokenizer(meta["vocab"]), meta


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--prompt", default="ශ්‍රී ලංකාව")
    ap.add_argument("--tokens", type=int, default=200)
    ap.add_argument("--temperature", type=float, default=0.9)
    ap.add_argument("--top-k", type=int, default=40)
    ap.add_argument("--seed", type=int, default=None)
    ap.add_argument("--n", type=int, default=3, help="number of samples")
    args = ap.parse_args()

    params, cfg, tok, meta = load()
    print(f"# step {meta.get('step')} | {meta.get('params', 0):,} params | val loss {meta.get('val_loss', 0):.3f}\n")
    ids = tok.encode(args.prompt) or tok.encode("\n")
    for i in range(args.n):
        out = generate(params, cfg, np.array([ids]), max_new_tokens=args.tokens,
                       temperature=args.temperature, top_k=args.top_k,
                       seed=None if args.seed is None else args.seed + i)
        print("=" * 70)
        print(args.prompt + tok.decode(out[0][len(ids):]))
    print("=" * 70)


if __name__ == "__main__":
    main()
