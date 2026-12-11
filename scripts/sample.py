#!/usr/bin/env python3
"""Generate text from a trained checkpoint.

    python scripts/sample.py --prompt "ROMEO:" --tokens 300
    python scripts/sample.py --prompt "To be" --temperature 0.7 --top-k 30
"""

from __future__ import annotations

import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np  # noqa: E402

from minigpt import GPT  # noqa: E402
from minigpt.tokenizer import ByteTokenizer, load_tokenizer  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--model", default=os.path.join(ROOT, "checkpoints", "gpt_unified.npz"))
    ap.add_argument("--tokenizer", default=os.path.join(ROOT, "data", "combined_tokenizer.json"))
    ap.add_argument("--prompt", default="ROMEO:")
    ap.add_argument("--tokens", type=int, default=250)
    ap.add_argument("--temperature", type=float, default=0.8)
    ap.add_argument("--top-k", type=int, default=40)
    ap.add_argument("--top-p", type=float, default=0.95)
    ap.add_argument("--repetition-penalty", type=float, default=1.12)
    ap.add_argument("--no-repeat-ngram", type=int, default=3)
    ap.add_argument("--seed", type=int, default=None)
    ap.add_argument("--samples", type=int, default=1)
    args = ap.parse_args()

    model, meta = GPT.load(args.model)
    tok = load_tokenizer(args.tokenizer) if os.path.exists(args.tokenizer) else ByteTokenizer()
    print(f"loaded {args.model} (step {meta.get('step', '?')}, "
          f"val loss {meta.get('val_loss', float('nan')):.4f})\n")

    for i in range(args.samples):
        prompt_ids = tok.encode(args.prompt)[-model.block_size:]
        started = time.time()
        out = model.generate(
            np.array([prompt_ids]),
            max_new_tokens=args.tokens,
            temperature=args.temperature,
            top_k=args.top_k,
            top_p=args.top_p,
            repetition_penalty=args.repetition_penalty,
            no_repeat_ngram=args.no_repeat_ngram or None,
            seed=None if args.seed is None else args.seed + i,
        )
        text = tok.decode_clean(out[0].tolist())
        elapsed = time.time() - started
        print(f"--- sample {i + 1} ({elapsed:.1f}s) ---")
        print(text)
        print()


if __name__ == "__main__":
    main()
