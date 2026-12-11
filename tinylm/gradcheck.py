#!/usr/bin/env python3
"""
Finite-difference gradient check for the hand-written backward pass.

We build a tiny model, compute analytic gradients with `loss_and_grads`, then
estimate the same gradients with central differences and compare. If this test
passes, the backward pass is (numerically) correct.

    python tinylm/gradcheck.py
"""

import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tinylm.gpt import init_params, loss_and_grads  # noqa: E402

CFG = {"vocab_size": 17, "n_embd": 8, "n_head": 2, "n_layer": 2, "block_size": 6}


def main(samples_per_param=6, eps=1e-4, seed=0):
    rng = np.random.default_rng(seed)
    params = init_params(CFG, seed=seed)
    # keep values away from zero so the check is meaningful everywhere
    for k in params:
        if params[k].ndim >= 2:
            params[k] += rng.normal(0, 0.05, params[k].shape).astype(np.float32)
        elif k.endswith(("ln1_g", "ln2_g", "lnf_g")):
            params[k] += rng.normal(0, 0.05, params[k].shape).astype(np.float32)

    B, T = 2, CFG["block_size"]
    idx = rng.integers(0, CFG["vocab_size"], (B, T))
    targets = rng.integers(0, CFG["vocab_size"], (B, T))

    loss, grads = loss_and_grads(params, CFG, idx, targets)

    print(f"loss = {loss:.6f}")
    print(f"{'param':12s} {'max abs err':>12s} {'max |grad|':>12s} {'rel err':>10s}")
    worst = 0.0
    ok = True
    for name, p in params.items():
        g = grads[name]
        if g.shape != p.shape:
            print(f"{name:12s}  SHAPE MISMATCH {g.shape} vs {p.shape}")
            ok = False
            continue

        flat_p = p.reshape(-1)
        flat_g = g.reshape(-1)
        n = flat_p.size
        picks = rng.choice(n, size=min(samples_per_param, n), replace=False)

        max_err, max_grad = 0.0, float(np.abs(flat_g).max()) if n else 0.0
        for i in picks:
            orig = flat_p[i]

            flat_p[i] = orig + eps
            lp, _ = loss_and_grads(params, CFG, idx, targets)
            flat_p[i] = orig - eps
            lm, _ = loss_and_grads(params, CFG, idx, targets)
            flat_p[i] = orig

            num = (lp - lm) / (2 * eps)
            err = abs(num - flat_g[i])
            max_err = max(max_err, err)

        denom = max(1e-6, max_grad)
        rel = max_err / denom
        worst = max(worst, rel)
        flag = "ok" if rel < 2e-2 else "FAIL"
        if rel >= 2e-2:
            ok = False
        print(f"{name:12s} {max_err:12.3e} {max_grad:12.3e} {rel:10.2e}  {flag}")

    print(f"\nworst relative error: {worst:.3e}")
    print("PASS - gradients match finite differences" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
