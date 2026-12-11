#!/usr/bin/env python3
"""
Evaluate a checkpoint on the held-out split and report per-language metrics.

    python tinylm/evaluate.py

Reports cross-entropy (nats/char), bits per character, perplexity, greedy
next-character accuracy, and the same numbers split by Sinhala vs non-Sinhala
target characters - a useful sanity check that the model didn't collapse into
one language.
"""

import json
import os
import sys

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from tinylm.gpt import forward  # noqa: E402


def window_losses(params, cfg, data, block=96, stride=48):
    out = []
    for start in range(0, len(data) - block - 1, stride):
        chunk = data[start:start + block + 1].astype(np.int64)
        x, y = chunk[None, :-1], chunk[None, 1:]
        logits, _ = forward(params, cfg, x)
        mx = logits.max(-1, keepdims=True)
        z = logits - mx
        lse = np.log(np.exp(z).sum(-1))
        nll = -(z[0, np.arange(block), y[0]] - lse[0])
        acc = float((logits[0].argmax(-1) == y[0]).mean())
        out.append((nll, y[0], acc))
    return out


def main():
    meta = json.load(open(os.path.join(ROOT, "weights", "meta.json"), encoding="utf-8"))
    params = {k: v.astype(np.float32)
              for k, v in np.load(os.path.join(ROOT, "weights", "model.npz")).items()}
    cfg = {k: meta[k] for k in ("vocab_size", "n_layer", "n_head", "n_embd", "block_size")}
    vocab = meta["vocab"]

    val = np.fromfile(os.path.join(ROOT, "data", "val.bin"), dtype=np.uint16)
    wins = window_losses(params, cfg, val, block=cfg["block_size"])

    all_nll = np.concatenate([w[0] for w in wins])
    targets = np.concatenate([w[1] for w in wins])
    accs = [w[2] for w in wins]

    # split by whether the *target* character is Sinhala
    is_si = np.array([("\u0d80" <= vocab[t] <= "\u0dff") for t in targets])

    def report(name, mask):
        if mask.sum() == 0:
            return
        nll = all_nll[mask]
        loss = float(nll.mean())
        print(f"  {name:10s} chars {int(mask.sum()):7,d} | loss {loss:6.3f} nats "
              f"| {loss / np.log(2):5.3f} bits/char | ppl {np.exp(loss):7.2f}")

    print(f"checkpoint: step {meta.get('step')} | {meta.get('params'):,} params "
          f"| val file {len(val):,} chars")
    report("all", np.ones_like(is_si, dtype=bool))
    report("sinhala", is_si)
    report("other", ~is_si)
    print(f"  greedy next-char accuracy: {np.mean(accs):.3f}")


if __name__ == "__main__":
    main()
