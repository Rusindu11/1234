#!/usr/bin/env python3
"""
Train TinyLM from scratch on the mixed Sinhala/English corpus.

    python tinylm/train.py --steps 6000

The model is a pure-NumPy transformer; training is a plain loop of
forward -> cross-entropy -> hand-written backward -> AdamW.

Artifacts:
    weights/model.npz   trained parameters
    weights/meta.json   config + tokenizer vocab + training stats
    weights/loss.csv    step,train_loss,val_loss,lr,tokens_seen,elapsed
"""

import argparse
import csv
import json
import os
import sys
import time

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from tinylm.gpt import AdamW, init_params, loss_and_grads, num_params  # noqa: E402
from tinylm.tokenizer import CharTokenizer  # noqa: E402

DATA = os.path.join(ROOT, "data")
WEIGHTS = os.path.join(ROOT, "weights")


def get_batch(data, batch_size, block_size, rng):
    ix = rng.integers(0, len(data) - block_size - 1, size=batch_size)
    x = np.empty((batch_size, block_size), dtype=np.int32)
    y = np.empty((batch_size, block_size), dtype=np.int32)
    for b, i in enumerate(ix):
        chunk = data[i:i + block_size + 1]
        x[b] = chunk[:-1]
        y[b] = chunk[1:]
    return x, y


def lr_at(step, args):
    if step < args.warmup:
        return args.lr * (step + 1) / max(1, args.warmup)
    t = (step - args.warmup) / max(1, args.steps - args.warmup)
    t = min(1.0, max(0.0, t))
    return args.lr_min + 0.5 * (args.lr - args.lr_min) * (1 + np.cos(np.pi * t))


def evaluate(params, cfg, data, args, rng, n_batches=20):
    losses = []
    for _ in range(n_batches):
        x, y = get_batch(data, args.batch_size, cfg["block_size"], rng)
        logits, _ = _forward_only(params, cfg, x, y)
        losses.append(logits)
    return float(np.mean(losses))


def _forward_only(params, cfg, x, y):
    """Hack-free eval: reuse loss_and_grads' forward via a thin wrapper."""
    from tinylm.gpt import forward
    logits, _ = forward(params, cfg, x)
    B, T, V = logits.shape
    mx = logits.max(-1, keepdims=True)
    z = logits - mx
    lse = np.log(np.exp(z).sum(-1))
    ll = z[np.arange(B)[:, None], np.arange(T)[None, :], y] - lse
    return float(-ll.mean()), None


def save(path_npz, path_meta, params, meta):
    os.makedirs(os.path.dirname(path_npz), exist_ok=True)
    np.savez(path_npz, **params)
    with open(path_meta, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--steps", type=int, default=6000)
    ap.add_argument("--batch-size", type=int, default=16)
    ap.add_argument("--block-size", type=int, default=128)
    ap.add_argument("--n-layer", type=int, default=4)
    ap.add_argument("--n-head", type=int, default=4)
    ap.add_argument("--n-embd", type=int, default=128)
    ap.add_argument("--lr", type=float, default=3e-3)
    ap.add_argument("--lr-min", type=float, default=1e-4)
    ap.add_argument("--warmup", type=int, default=200)
    ap.add_argument("--weight-decay", type=float, default=0.1)
    ap.add_argument("--eval-interval", type=int, default=250)
    ap.add_argument("--eval-batches", type=int, default=20)
    ap.add_argument("--save-interval", type=int, default=500)
    ap.add_argument("--sample-interval", type=int, default=1000)
    ap.add_argument("--seed", type=int, default=1337)
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--time-budget", type=float, default=0, help="stop after N seconds (0 = no limit)")
    args = ap.parse_args()

    meta_path = os.path.join(DATA, "meta.json")
    with open(meta_path, encoding="utf-8") as f:
        dmeta = json.load(f)
    tok = CharTokenizer(dmeta["vocab"])

    cfg = {
        "vocab_size": dmeta["vocab_size"],
        "n_layer": args.n_layer,
        "n_head": args.n_head,
        "n_embd": args.n_embd,
        "block_size": args.block_size,
    }

    train_data = np.fromfile(os.path.join(DATA, "train.bin"), dtype=np.uint16)
    val_data = np.fromfile(os.path.join(DATA, "val.bin"), dtype=np.uint16)

    rng = np.random.default_rng(args.seed)
    params = init_params(cfg, seed=args.seed)
    print(f"params: {num_params(params):,}")
    print(f"train tokens: {len(train_data):,} | block {cfg['block_size']} | batch {args.batch_size}")
    tokens_per_step = args.batch_size * cfg["block_size"]
    print(f"tokens/step: {tokens_per_step:,} | steps: {args.steps:,} "
          f"| planned tokens: {tokens_per_step * args.steps:,}")

    opt = AdamW(params, lr=args.lr, weight_decay=args.weight_decay)
    start_step = 0
    if args.resume and os.path.exists(os.path.join(WEIGHTS, "model.npz")):
        ckpt = np.load(os.path.join(WEIGHTS, "model.npz"))
        for k in params:
            params[k] = ckpt[k].astype(np.float32)
        with open(os.path.join(WEIGHTS, "meta.json"), encoding="utf-8") as f:
            start_step = json.load(f).get("step", 0)
        print(f"resumed from step {start_step}")

    os.makedirs(WEIGHTS, exist_ok=True)
    loss_path = os.path.join(WEIGHTS, "loss.csv")
    if not args.resume or not os.path.exists(loss_path):
        with open(loss_path, "w", newline="") as f:
            csv.writer(f).writerow(["step", "train_loss", "val_loss", "lr", "tokens_seen", "elapsed"])

    t0 = time.time()
    running = []
    best_val = float("inf")
    last_train = last_val = float("nan")

    for step in range(start_step, args.steps):
        x, y = get_batch(train_data, args.batch_size, cfg["block_size"], rng)
        loss, grads = loss_and_grads(params, cfg, x, y)
        lr = lr_at(step, args)
        opt.step(params, grads, lr=lr)
        running.append(loss)

        if (step + 1) % 25 == 0:
            avg = float(np.mean(running[-25:]))
            elapsed = time.time() - t0
            steps_done = step + 1 - start_step
            print(f"step {step+1:5d} | loss {avg:7.4f} | lr {lr:.2e} "
                  f"| {elapsed/steps_done:.2f}s/step | {elapsed:.0f}s", flush=True)

        if (step + 1) % args.eval_interval == 0 or step + 1 == args.steps:
            vrng = np.random.default_rng(1234)
            val_loss = evaluate(params, cfg, val_data, args, vrng, args.eval_batches)
            train_loss = float(np.mean(running[-args.eval_interval:]))
            elapsed = time.time() - t0
            tokens_seen = (step + 1) * tokens_per_step
            best_val = min(best_val, val_loss)
            last_train, last_val = train_loss, val_loss
            print(f"  eval @ {step+1}: train {train_loss:.4f} | val {val_loss:.4f} "
                  f"| tokens {tokens_seen/1e6:.2f}M", flush=True)
            with open(loss_path, "a", newline="") as f:
                csv.writer(f).writerow([step + 1, f"{train_loss:.5f}", f"{val_loss:.5f}",
                                        f"{lr:.6f}", tokens_seen, f"{elapsed:.1f}"])

            meta = dict(cfg)
            meta.update({
                "step": step + 1,
                "steps_planned": args.steps,
                "train_loss": train_loss,
                "val_loss": val_loss,
                "best_val_loss": best_val,
                "params": num_params(params),
                "tokens_seen": tokens_seen,
                "vocab": dmeta["vocab"],
                "sources": dmeta.get("sources", {}),
                "finished": step + 1 == args.steps,
            })
            save(os.path.join(WEIGHTS, "model.npz"), os.path.join(WEIGHTS, "meta.json"), params, meta)

        if (step + 1) % args.sample_interval == 0:
            from tinylm.gpt import generate
            prompt = "ශ්‍රී ලංකාව"
            ids = tok.encode(prompt) or [0]
            out = generate(params, cfg, np.array([ids]), max_new_tokens=60,
                           temperature=0.8, top_k=40, seed=step)
            print("  sample: " + repr(tok.decode(out[0][len(ids):])), flush=True)

        if args.time_budget and (time.time() - t0) > args.time_budget:
            print(f"time budget reached at step {step+1}, saving and exiting")
            break

    # final save
    meta = dict(cfg)
    meta.update({
        "step": step + 1,
        "steps_planned": args.steps,
        "train_loss": last_train,
        "val_loss": last_val,
        "best_val_loss": best_val,
        "params": num_params(params),
        "tokens_seen": (step + 1) * tokens_per_step,
        "vocab": dmeta["vocab"],
        "sources": dmeta.get("sources", {}),
        "finished": step + 1 == args.steps,
    })
    save(os.path.join(WEIGHTS, "model.npz"), os.path.join(WEIGHTS, "meta.json"), params, meta)
    print(f"done. saved to {os.path.relpath(os.path.join(WEIGHTS, 'model.npz'), ROOT)}")


if __name__ == "__main__":
    main()
