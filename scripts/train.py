#!/usr/bin/env python3
"""Train the from-scratch GPT.

Example
-------
    python scripts/train.py --preset nano
    python scripts/train.py --preset small --block-size 256 --batch-size 32

The script prints a loss curve, writes checkpoints to ``checkpoints/`` and a
machine-readable history to ``checkpoints/<run>_history.json`` (consumed by
the website's training page).
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np  # noqa: E402

from minigpt import GPT, GPTConfig, AdamW, lr_schedule, load_tokenizer  # noqa: E402
from minigpt.data import TokenDataset, write_tokens  # noqa: E402
from minigpt.nn import Embedding  # noqa: E402
from minigpt.tensor import no_grad  # noqa: E402
from minigpt.tokenizer import ByteTokenizer  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

PRESETS = {
    # name: (n_layer, n_head, n_embd, block_size)
    "nano": (4, 4, 128, 128),
    "mini": (6, 6, 192, 192),
    "small": (6, 6, 384, 256),
}


def build_corpus_if_needed(input_path: str, name: str) -> tuple[str, str]:
    """Make sure tokenised bins exist for ``input_path``."""
    train = os.path.join(ROOT, "data", f"{name}_train.bin")
    val = os.path.join(ROOT, "data", f"{name}_val.bin")
    if os.path.exists(train) and os.path.exists(val):
        return train, val
    if not os.path.exists(input_path):
        raise SystemExit(
            f"missing corpus {input_path}. Run scripts/prepare_data.py first."
        )
    with open(input_path, encoding="utf-8") as fh:
        text = fh.read()
    ids = np.asarray(ByteTokenizer().encode(text), dtype=np.int64)
    split = int(0.9 * len(ids))
    write_tokens(ids[:split], train)
    write_tokens(ids[split:], val)
    ByteTokenizer().save(os.path.join(ROOT, "data", f"{name}_tokenizer.json"))
    return train, val


def _flush_history(path: str, history: dict) -> None:
    """Write the history atomically so the website never reads a torn JSON."""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = f"{path}.tmp"
    with open(tmp, "w") as fh:
        json.dump(history, fh, indent=2)
    os.replace(tmp, path)


def evaluate(model: GPT, dataset: TokenDataset, batch_size: int, iters: int,
             seed: int = 1234) -> float:
    rng = np.random.default_rng(seed)
    model.eval()
    losses = []
    with no_grad():
        for _ in range(iters):
            x, y = dataset.get_batch(batch_size, "val", rng)
            _, loss = model(x, y)
            losses.append(float(loss.data))
    model.train()
    return float(np.mean(losses))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--preset", default="nano", choices=sorted(PRESETS))
    ap.add_argument("--n-layer", type=int)
    ap.add_argument("--n-head", type=int)
    ap.add_argument("--n-embd", type=int)
    ap.add_argument("--block-size", type=int)
    ap.add_argument("--batch-size", type=int, default=24)
    ap.add_argument("--max-steps", type=int, default=1200)
    ap.add_argument("--lr", type=float, default=1.5e-3)
    ap.add_argument("--min-lr", type=float, default=1e-4)
    ap.add_argument("--warmup", type=int, default=100)
    ap.add_argument("--weight-decay", type=float, default=0.1)
    ap.add_argument("--grad-clip", type=float, default=1.0)
    ap.add_argument("--dropout", type=float, default=0.0)
    ap.add_argument("--eval-interval", type=int, default=100)
    ap.add_argument("--eval-iters", type=int, default=20)
    ap.add_argument("--log-interval", type=int, default=10)
    ap.add_argument("--data", default=os.path.join(ROOT, "data", "corpus.txt"))
    ap.add_argument("--data-name", default="shakespeare")
    ap.add_argument("--out", default=os.path.join(ROOT, "checkpoints", "gpt_nano.npz"))
    ap.add_argument("--history-out",
                    help="training history JSON (default: next to --out as train_history_<name>.json)")
    ap.add_argument("--seed", type=int, default=1337)
    ap.add_argument("--resume", action="store_true", help="continue from --out")
    args = ap.parse_args()

    if not args.history_out:
        stem = os.path.splitext(os.path.basename(args.out))[0]
        suffix = stem.replace("gpt_", "") if stem.startswith("gpt_") else stem
        args.history_out = os.path.join(ROOT, "checkpoints", f"train_history_{suffix}.json")

    np.random.seed(args.seed)
    layers, heads, embd, block = PRESETS[args.preset]
    n_layer = args.n_layer or layers
    n_head = args.n_head or heads
    n_embd = args.n_embd or embd
    block_size = args.block_size or block

    train_path, val_path = build_corpus_if_needed(args.data, args.data_name)
    train_ds = TokenDataset(train_path, block_size)
    val_ds = TokenDataset(val_path, block_size)
    tok = load_tokenizer(os.path.join(ROOT, "data", f"{args.data_name}_tokenizer.json"))

    cfg = GPTConfig(vocab_size=tok.vocab_size, block_size=block_size,
                    n_layer=n_layer, n_head=n_head, n_embd=n_embd,
                    dropout=args.dropout)
    start_step = 0
    history = {"steps": [], "train_loss": [], "val_loss": [], "lr": [], "elapsed": []}
    opt_state = None
    if args.resume and os.path.exists(args.out):
        # NOTE: the optimiser must be built *after* the checkpoint is loaded.
        # Building it from GPT(cfg) first would leave it holding the freshly
        # initialised (random) parameter tensors, so every later step() would
        # update orphaned arrays and the loaded model would never learn.
        model, extra = GPT.load(args.out)
        start_step = int(extra.get("step", 0))
        opt_state = extra.get("opt") or None
        history = extra.get("history", history)
        print(f"resumed from {args.out} at step {start_step}")
    else:
        model = GPT(cfg)

    opt = AdamW(model.parameters(), lr=args.lr, weight_decay=args.weight_decay)
    if opt_state:
        opt.load_state_dict({k: np.array(v) for k, v in opt_state.items()})

    n_params = model.count_parameters()
    print(f"model: {n_layer}L {n_head}H {n_embd}d block={block_size} "
          f"vocab={tok.vocab_size} params={n_params/1e6:.2f}M")
    print(f"data: {len(train_ds):,} train / {len(val_ds):,} val positions")
    print(f"steps: {start_step} -> {args.max_steps}\n")

    rng = np.random.default_rng(args.seed)
    t0 = time.time()
    running = []
    best_val = float("inf")

    for step in range(start_step, args.max_steps):
        lr = lr_schedule(step, max_lr=args.lr, min_lr=args.min_lr,
                         warmup=args.warmup, max_steps=args.max_steps)
        opt.set_lr(lr)

        x, y = train_ds.get_batch(args.batch_size, "train", rng)
        opt.zero_grad()
        _, loss = model(x, y)
        loss.backward()
        opt.clip_grad_norm(args.grad_clip)
        opt.step()

        train_loss = float(loss.data)
        running.append(train_loss)

        if step % args.log_interval == 0 or step == args.max_steps - 1:
            elapsed = time.time() - t0
            done = step - start_step + 1
            per_step = elapsed / max(1, done)
            eta = per_step * (args.max_steps - step - 1)
            smooth = float(np.mean(running[-args.log_interval:]))
            print(f"step {step:5d} | loss {smooth:.4f} | lr {lr:.2e} | "
                  f"{per_step*1000:6.0f} ms/step | eta {eta/60:5.1f} min")
            history["steps"].append(step)
            history["train_loss"].append(smooth)
            history["lr"].append(lr)
            history["elapsed"].append(elapsed)

        if (step + 1) % args.eval_interval == 0 or step == args.max_steps - 1:
            val = evaluate(model, val_ds, args.batch_size, args.eval_iters)
            history["val_loss"].append(val)
            # Live history for the website dashboard (it polls this file).
            history["params"] = n_params
            history["final_val_loss"] = val
            _flush_history(args.history_out, history)
            print(f"            eval @ {step}: val loss {val:.4f} "
                  f"(ppl {math.exp(val):.1f})")
            if val < best_val:
                best_val = val
            model.save(args.out, extra={
                "step": step + 1,
                "tokens_seen": (step + 1) * args.batch_size * block_size,
                "val_loss": val,
                "history": history,
                "preset": args.preset,
                "data_name": args.data_name,
            })

    final_val = evaluate(model, val_ds, args.batch_size, args.eval_iters)
    history["final_val_loss"] = final_val
    history["params"] = n_params
    history["elapsed_total"] = time.time() - t0
    model.save(args.out, extra={
        "step": args.max_steps,
        "tokens_seen": args.max_steps * args.batch_size * block_size,
        "val_loss": final_val,
        "history": history,
        "preset": args.preset,
        "data_name": args.data_name,
    })
    _flush_history(args.history_out, history)

    # A short sample so the terminal output shows what the model learned.
    prompt = "ROMEO:"
    ids = np.array([tok.encode(prompt)])
    out = model.generate(ids, max_new_tokens=220, temperature=0.8, top_k=50, seed=1)
    print("\n--- sample ---")
    print(tok.decode_clean(out[0].tolist()))
    print("--------------")
    print(f"\nfinal val loss {final_val:.4f} | checkpoint -> {args.out}")


if __name__ == "__main__":
    main()
