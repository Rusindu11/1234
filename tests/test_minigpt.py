"""Numerical gradient checks + a short end-to-end training smoke test.

Run with:  python tests/test_minigpt.py
"""

from __future__ import annotations

import sys
import os

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from minigpt import GPT, GPTConfig, Tensor, AdamW, ByteTokenizer  # noqa: E402
from minigpt.tensor import cross_entropy, gelu, layer_norm, log_softmax, softmax  # noqa: E402
from minigpt.nn import Linear, Embedding  # noqa: E402

rng = np.random.default_rng(0)
FAILS: list[str] = []


def check(name: str, got: float, want: float, tol: float = 2e-4) -> None:
    ok = abs(got - want) <= tol * max(1.0, abs(want))
    print(f"{'PASS' if ok else 'FAIL'}  {name:<34} analytic={got:+.6f} numeric={want:+.6f}")
    if not ok:
        FAILS.append(name)


def numeric_grad(fn, arr, idx, eps=1e-3):
    old = arr[idx]
    arr[idx] = old + eps
    up = float(fn())
    arr[idx] = old - eps
    down = float(fn())
    arr[idx] = old
    return (up - down) / (2 * eps)


# ---------------------------------------------------------------- primitives
def test_primitives() -> None:
    print("\n— primitives —")
    a = Tensor(rng.standard_normal((4, 5)), requires_grad=True)
    b = Tensor(rng.standard_normal((4, 5)), requires_grad=True)
    c = Tensor(rng.standard_normal((5, 3)), requires_grad=True)
    d = Tensor(rng.standard_normal((4, 3)), requires_grad=True)

    def f():
        return (((a * b) + 2.5 * a - b / 3.0) @ c + d ** 2).sum()

    out = f()
    out.backward()
    analytic = {k: t.grad.copy() for k, t in (("a", a), ("b", b), ("c", c), ("d", d))}
    for t in (a, b, c, d):
        t.data = t.data.astype(np.float64)   # numeric checks in double precision
    for t, name in ((a, "a"), (b, "b"), (c, "c"), (d, "d")):
        t.grad = analytic[name]
        for _ in range(3):
            i = tuple(rng.integers(0, s) for s in t.shape)
            check(f"d/d{name}[{i}]", float(t.grad[i]), numeric_grad(f, t.data, i))


def test_ops() -> None:
    print("\n— fused ops —")
    x = Tensor(rng.standard_normal((6, 7)), requires_grad=True)
    w = Tensor(rng.standard_normal(7), requires_grad=True)
    bias = Tensor(rng.standard_normal(7), requires_grad=True)

    def f():
        return (gelu(layer_norm(x, w, bias)) * softmax(log_softmax(x, axis=-1))).sum()

    out = f()
    out.backward()
    analytic = {k: t.grad.copy() for k, t in (("x", x), ("w", w), ("bias", bias))}
    for t in (x, w, bias):
        t.data = t.data.astype(np.float64)
    for t, name in ((x, "x"), (w, "w"), (bias, "bias")):
        t.grad = analytic[name]
        for _ in range(3):
            i = tuple(rng.integers(0, s) for s in t.shape)
            check(f"fused d/d{name}[{i}]", float(t.grad[i]), numeric_grad(f, t.data, i))


def test_cross_entropy() -> None:
    print("\n— cross entropy —")
    logits = Tensor(rng.standard_normal((8, 11)), requires_grad=True)
    targets = rng.integers(0, 11, size=8)

    def f():
        return cross_entropy(logits, targets)

    f().backward()
    for _ in range(4):
        i = (int(rng.integers(0, 8)), int(rng.integers(0, 11)))
        check(f"ce d/dlogits[{i}]", float(logits.grad[i]),
              numeric_grad(f, logits.data, i))


def test_embedding() -> None:
    print("\n— embedding —")
    emb = Embedding(13, 5)
    idx = np.array([[1, 1, 4], [9, 0, 9]])

    def f():
        return (emb(idx) ** 2).sum()

    f().backward()
    # token 1 appears twice, token 9 twice, others once
    check("emb.grad[1]", float(emb.weight.grad[1].sum()),
          2 * 2 * float(emb.weight.data[1].sum()))
    check("emb.grad[5]", float(emb.weight.grad[5].sum()), 0.0)


def test_model_gradients() -> None:
    """Full-model gradient check, computed in float64 end to end."""
    print("\n— transformer block gradients (float64) —")
    cfg = GPTConfig(vocab_size=17, block_size=8, n_layer=1, n_head=2, n_embd=8)
    model = GPT(cfg)
    x = rng.integers(0, 17, size=(2, 8))
    y = rng.integers(0, 17, size=(2, 8))

    def f():
        _, loss = model(x, y)
        return loss

    f().backward()
    analytic = {name: p.grad.copy() for name, p in model.named_parameters()}

    # Switch the whole model to float64 (zero-copy views) for the numeric pass.
    for p in model.parameters():
        p.data = p.double().data
        p.grad = None
    check_loss = f()
    assert check_loss.data.dtype == np.float64, check_loss.data.dtype

    def numeric(p, idx, eps=1e-6):
        old = p.data[idx]
        p.data[idx] = old + eps
        up = float(f().data)
        p.data[idx] = old - eps
        down = float(f().data)
        p.data[idx] = old
        return (up - down) / (2 * eps)

    names = ["wte.weight", "wpe.weight", "h0.attn.c_attn.weight", "h0.attn.c_proj.bias",
             "h0.mlp.c_fc.weight", "h0.ln_1.weight", "ln_f.bias"]
    params = dict(model.named_parameters())
    for name in names:
        p = params[name]
        for _ in range(2):
            idx = tuple(int(rng.integers(0, s)) for s in p.shape)
            num = numeric(p, idx)
            ach = float(analytic[name][idx])
            check(f"{name}{idx}", ach, num, tol=1e-4)


def test_training_decreases_loss() -> None:
    print("\n— end-to-end overfit test —")
    text = "hello world. " * 40
    tok = ByteTokenizer()
    ids = np.array(tok.encode(text))
    cfg = GPTConfig(vocab_size=256, block_size=16, n_layer=1, n_head=2, n_embd=32)
    model = GPT(cfg)
    opt = AdamW(model.parameters(), lr=3e-3, betas=(0.9, 0.99), weight_decay=0.0)
    x = np.stack([ids[i: i + 16] for i in range(0, 64, 16)])
    y = np.stack([ids[i + 1: i + 17] for i in range(0, 64, 16)])
    first = last = None
    for step in range(60):
        opt.zero_grad()
        _, loss = model(x, y)
        loss.backward()
        opt.step()
        val = float(loss.data)
        first = val if first is None else first
        last = val
    print(f"loss {first:.3f} -> {last:.3f}")
    ok = last < first * 0.5
    print(f"{'PASS' if ok else 'FAIL'}  loss more than halved")
    if not ok:
        FAILS.append("training")


def test_sampling_is_deterministic() -> None:
    print("\n— sampling —")
    cfg = GPTConfig(vocab_size=256, block_size=16, n_layer=1, n_head=2, n_embd=16)
    model = GPT(cfg)
    prompt = np.array(ByteTokenizer().encode("the "))
    a = model.generate(prompt, max_new_tokens=12, seed=7, temperature=0.8)
    b = model.generate(prompt, max_new_tokens=12, seed=7, temperature=0.8)
    ok = np.array_equal(a, b) and a.shape == (1, len(prompt) + 12)
    print(f"{'PASS' if ok else 'FAIL'}  same seed -> same sample, causal shape {a.shape}")
    if not ok:
        FAILS.append("sampling")


if __name__ == "__main__":
    test_primitives()
    test_ops()
    test_cross_entropy()
    test_embedding()
    test_model_gradients()
    test_training_decreases_loss()
    test_sampling_is_deterministic()
    print()
    if FAILS:
        print(f"❌ {len(FAILS)} check(s) failed: {FAILS}")
        sys.exit(1)
    print("✅ all checks passed")
