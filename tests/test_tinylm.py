#!/usr/bin/env python3
"""
Plain-python tests (no pytest needed):  python tests/test_tinylm.py

Covers the pieces that are easy to break: the tokenizer, the shapes of the
forward pass, the hand-written backward pass, and an end-to-end "can it learn"
smoke test that overfits a single batch.
"""

import os
import sys

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from tinylm.gpt import AdamW, forward, init_params, loss_and_grads, num_params  # noqa: E402
from tinylm.gradcheck import main as gradcheck_main  # noqa: E402
from tinylm.tokenizer import CharTokenizer  # noqa: E402

CFG = {"vocab_size": 23, "n_embd": 16, "n_head": 2, "n_layer": 2, "block_size": 12}
failures = []


def check(name, fn):
    try:
        fn()
        print(f"  ok   {name}")
    except AssertionError as exc:
        print(f"  FAIL {name}: {exc}")
        failures.append(name)


def test_tokenizer():
    vocab = ["a", "b", "c", " ", "ශ"]
    tok = CharTokenizer(vocab)
    text = "abc ශ"
    ids = tok.encode(text)
    assert tok.decode(ids) == text, "roundtrip lost characters"
    assert tok.encode("zzz") == [], "unknown characters should be dropped"
    assert len(tok) == len(vocab)


def test_forward_shapes():
    p = init_params(CFG, seed=0)
    idx = np.random.default_rng(0).integers(0, CFG["vocab_size"], (3, CFG["block_size"]))
    logits, cache = forward(p, CFG, idx)
    assert logits.shape == (3, CFG["block_size"], CFG["vocab_size"]), logits.shape
    assert np.isfinite(logits).all(), "non-finite logits"

    # causal: changing a future token must not change an earlier position's logits
    idx2 = idx.copy()
    idx2[0, -1] = (idx2[0, -1] + 1) % CFG["vocab_size"]
    logits2, _ = forward(p, CFG, idx2)
    assert np.allclose(logits[0, :-1], logits2[0, :-1]), "attention is not causal"


def test_gradients():
    rc = gradcheck_main(samples_per_param=2)
    assert rc == 0, "gradient check failed"


def test_can_overfit():
    """A model that cannot memorise 2 batches has a broken training loop."""
    rng = np.random.default_rng(0)
    p = init_params(CFG, seed=0)
    opt = AdamW(p, lr=3e-3)
    x = rng.integers(0, CFG["vocab_size"], (4, CFG["block_size"]))
    y = rng.integers(0, CFG["vocab_size"], (4, CFG["block_size"]))

    first, last = None, None
    for step in range(60):
        loss, grads = loss_and_grads(p, CFG, x, y)
        opt.step(p, grads, lr=5e-3 * (1 - step / 65))
        if step == 0:
            first = loss
        last = loss
    assert last < first * 0.6, f"loss did not drop enough: {first:.2f} -> {last:.2f}"


def test_param_count():
    p = init_params(CFG, seed=0)
    assert num_params(p) > 0
    for k, v in p.items():
        assert np.isfinite(v).all(), f"non-finite init for {k}"


def main():
    print("TinyLM tests")
    check("tokenizer roundtrip", test_tokenizer)
    check("forward shapes + causality", test_forward_shapes)
    check("param init", test_param_count)
    check("gradient check", test_gradients)
    check("train loop can overfit", test_can_overfit)
    print()
    if failures:
        print(f"{len(failures)} failure(s): {', '.join(failures)}")
        return 1
    print("all tests passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
