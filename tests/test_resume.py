"""Regression test: resuming from a checkpoint must actually keep learning.

This caught a real bug: ``train.py`` used to build the AdamW optimiser from a
freshly initialised ``GPT(cfg)`` *before* the checkpoint was loaded, so the
optimiser held references to orphaned (random) tensors.  Training then ran
without error but the loaded weights never changed — two checkpoints 200 steps
apart were bit-identical.

Run with:  python tests/test_resume.py
"""

from __future__ import annotations

import os
import sys
import tempfile

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from minigpt import GPT, GPTConfig, AdamW  # noqa: E402
from minigpt.data import TokenDataset  # noqa: E402
from minigpt.tensor import no_grad  # noqa: E402

FAILS: list[str] = []


def check(name: str, ok: bool, extra: str = "") -> None:
    print(f"{'PASS' if ok else 'FAIL'}  {name} {extra}")
    if not ok:
        FAILS.append(name)


def main() -> None:
    tmpdir = tempfile.mkdtemp()
    ckpt = os.path.join(tmpdir, "ckpt.npz")

    # small synthetic corpus: repetitions of a document the model can memorise
    text = ("def add(a, b):\n    return a + b\n\n"
            "class Counter:\n    def __init__(self):\n        self.n = 0\n\n") * 60
    ids = np.frombuffer(text.encode("utf-8"), dtype=np.uint8).astype(np.int64)
    bin_path = os.path.join(tmpdir, "data.bin")
    ids.astype(np.uint16).tofile(bin_path)
    ds = TokenDataset(bin_path, 48)

    cfg = GPTConfig(vocab_size=256, block_size=48, n_layer=1, n_head=2, n_embd=32)
    rng = np.random.default_rng(0)

    def train_steps(model, opt, steps):
        for _ in range(steps):
            x, y = ds.get_batch(8, "train", rng)
            opt.zero_grad()
            _, loss = model(x, y)
            loss.backward()
            opt.clip_grad_norm(1.0)
            opt.step()
        return float(loss.data)

    # ---- phase 1: train a little, checkpoint it
    np.random.seed(0)
    model = GPT(cfg)
    opt = AdamW(model.parameters(), lr=3e-3)
    loss1 = train_steps(model, opt, 40)
    model.save(ckpt, extra={"step": 40, "val_loss": loss1})
    before = {n: p.data.copy() for n, p in model.named_parameters()}

    # ---- phase 2: resume the way train.py does (correct order)
    np.random.seed(0)
    cfg_noop = GPTConfig(**cfg.to_dict())
    loaded, extra = GPT.load(ckpt)
    check("resume reads the step", extra.get("step") == 40, f"({extra.get('step')})")
    opt2 = AdamW(loaded.parameters(), lr=3e-3)          # AFTER loading
    lost = train_steps(loaded, opt2, 20)

    after = dict(loaded.named_parameters())
    changed = sum(1 for n in before if not np.array_equal(before[n], after[n].data))
    check("resumed model actually updates its weights", changed > 0,
          f"({changed}/{len(before)} tensors changed)")
    biggest = max(float(np.abs(before[n] - after[n].data).max()) for n in before)
    check("weight change is not negligible", biggest > 1e-4, f"(max Δ {biggest:.2e})")
    check("loss is finite after resume", np.isfinite(lost), f"(loss {lost:.4f})")

    # ---- the buggy order, for contrast: optimiser built before loading
    np.random.seed(0)
    stale_model = GPT(cfg)                               # random weights
    stale_opt = AdamW(stale_model.parameters(), lr=3e-3)  # holds the wrong tensors
    loaded2, _ = GPT.load(ckpt)
    before2 = {n: p.data.copy() for n, p in loaded2.named_parameters()}
    for _ in range(5):
        x, y = ds.get_batch(8, "train", rng)
        stale_opt.zero_grad()
        _, loss = loaded2(x, y)                          # gradients on loaded2...
        loss.backward()
        stale_opt.step()                                 # ...applied to stale_model
    after2 = dict(loaded2.named_parameters())
    frozen = all(np.array_equal(before2[n], after2[n].data) for n in before2)
    check("stale-optimiser order leaves the model frozen (the old bug)", frozen)

    # ---- AdamW state round trip
    state = opt2.state_dict()
    fresh = AdamW(loaded.parameters(), lr=3e-3)
    fresh.load_state_dict(state)
    check("optimiser state round trip", fresh.t == opt2.t,
          f"(t={fresh.t}) and {len(fresh.m)} moment buffers")

    with no_grad():
        x, y = ds.get_batch(8, "val", rng)
        _, val = loaded(x, y)
    check("can still evaluate the resumed model", np.isfinite(float(val.data)))

    print()
    if FAILS:
        print(f"❌ {len(FAILS)} check(s) failed: {FAILS}")
        sys.exit(1)
    print("✅ resume path verified")


if __name__ == "__main__":
    main()
