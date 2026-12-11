"""Forward-pass cross-check against an independent NumPy reference.

Gradient checks prove the *derivatives* are right; they do not prove the
forward pass implements GPT-2 attention (a wrong-but-differentiable forward
would pass them).  This test re-implements the transformer in plain NumPy,
head by head, with an explicit causal loop, and asserts both implementations
produce the same token logits for the same weights.

Run with:  python tests/test_attention_ref.py
"""

from __future__ import annotations

import os
import sys

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from minigpt import GPT, GPTConfig, no_grad  # noqa: E402

FAILS: list[str] = []


def ln(x, w, b, eps=1e-5):
    mu = x.mean(-1, keepdims=True)
    var = x.var(-1, keepdims=True)
    return (x - mu) / np.sqrt(var + eps) * w + b


def gelu_np(x):
    c = np.sqrt(2.0 / np.pi)
    return 0.5 * x * (1.0 + np.tanh(c * (x + 0.044715 * x ** 3)))


def reference_forward(model: GPT, idx: np.ndarray) -> np.ndarray:
    """Straightforward, loop-based GPT forward pass in pure NumPy."""
    cfg = model.cfg
    p = {name: tensor.data for name, tensor in model.named_parameters()}
    b, t = idx.shape
    c = cfg.n_embd
    h = cfg.n_head
    d = c // h

    x = p["wte.weight"][idx] + p["wpe.weight"][:t][None, :, :]     # [B,T,C]

    for layer in range(cfg.n_layer):
        pre = f"h{layer}"
        # --- attention (pre-norm residual)
        xn = ln(x, p[f"{pre}.ln_1.weight"], p[f"{pre}.ln_1.bias"])
        qkv = xn @ p[f"{pre}.attn.c_attn.weight"] + p[f"{pre}.attn.c_attn.bias"]
        q, k, v = np.split(qkv, 3, axis=-1)

        # reshape to [B, H, T, D] and attend per head, explicitly causally
        def split_heads(a):
            return a.reshape(b, t, h, d).transpose(0, 2, 1, 3)

        qh, kh, vh = split_heads(q), split_heads(k), split_heads(v)
        att_out = np.zeros((b, h, t, d), dtype=np.float32)
        for bi in range(b):
            for hi in range(h):
                for pos in range(t):                     # causal: keys <= pos
                    scores = (qh[bi, hi, pos] @ kh[bi, hi, : pos + 1].T) / np.sqrt(d)
                    scores = scores - scores.max()
                    probs = np.exp(scores)
                    probs /= probs.sum()
                    att_out[bi, hi, pos] = probs @ vh[bi, hi, : pos + 1]

        att_flat = att_out.transpose(0, 2, 1, 3).reshape(b, t, c)
        x = x + att_flat @ p[f"{pre}.attn.c_proj.weight"] + p[f"{pre}.attn.c_proj.bias"]

        # --- MLP (pre-norm residual)
        xn = ln(x, p[f"{pre}.ln_2.weight"], p[f"{pre}.ln_2.bias"])
        hdn = gelu_np(xn @ p[f"{pre}.mlp.c_fc.weight"] + p[f"{pre}.mlp.c_fc.bias"])
        x = x + hdn @ p[f"{pre}.mlp.c_proj.weight"] + p[f"{pre}.mlp.c_proj.bias"]

    x = ln(x, p["ln_f.weight"], p["ln_f.bias"])
    return x @ p["wte.weight"].T                              # tied embeddings


def main() -> None:
    np.random.seed(0)
    cfg = GPTConfig(vocab_size=19, block_size=12, n_layer=2, n_head=3, n_embd=24)
    model = GPT(cfg)
    idx = np.random.randint(0, cfg.vocab_size, size=(2, 12))

    with no_grad():
        # full-sequence logits from our implementation
        tok = model.wte(idx)
        pos = model.wpe(np.arange(12, dtype=np.int64)[None, :])
        x = tok + pos
        for block in model.h:
            x = block(x)
        x = model.ln_f(x)
        ours = model._logits(x).data
    ref = reference_forward(model, idx)

    diff = np.abs(ours - ref).max()
    rel = diff / max(1e-6, np.abs(ref).max())
    ok = rel < 1e-4
    print(f"{'PASS' if ok else 'FAIL'}  forward matches reference "
          f"(max|Δ|={diff:.2e}, rel={rel:.2e})")
    if not ok:
        FAILS.append("forward")

    # causality: logits at position t must not change when the *future* changes
    idx2 = idx.copy()
    idx2[:, 6:] = (idx2[:, 6:] + 5) % cfg.vocab_size
    with no_grad():
        tok = model.wte(idx2)
        pos = model.wpe(np.arange(12, dtype=np.int64)[None, :])
        x2 = tok + pos
        for block in model.h:
            x2 = block(x2)
        x2 = model.ln_f(x2)
        ours2 = model._logits(x2).data
    past_same = np.allclose(ours[:, :6], ours2[:, :6], atol=1e-5)
    future_differs = not np.allclose(ours[:, 6:], ours2[:, 6:], atol=1e-4)
    print(f"{'PASS' if past_same else 'FAIL'}  past logits unchanged by future edits")
    print(f"{'PASS' if future_differs else 'FAIL'}  future logits do change")
    if not past_same:
        FAILS.append("causality-past")
    if not future_differs:
        FAILS.append("causality-future")

    print()
    if FAILS:
        print(f"❌ {FAILS}")
        sys.exit(1)
    print("✅ attention implementation verified against the reference")


if __name__ == "__main__":
    main()
