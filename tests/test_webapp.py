"""Smoke tests for the Flask app + a small end-to-end checkpoint round trip.

Run with:  python tests/test_webapp.py
"""

from __future__ import annotations

import json
import os
import sys

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "webapp"))

from minigpt import GPT, GPTConfig  # noqa: E402

FAILS: list[str] = []


def check(name: str, condition: bool, extra: str = "") -> None:
    print(f"{'PASS' if condition else 'FAIL'}  {name} {extra}")
    if not condition:
        FAILS.append(name)


def make_checkpoint(path: str) -> None:
    np.random.seed(0)
    cfg = GPTConfig(vocab_size=256, block_size=32, n_layer=1, n_head=2, n_embd=32)
    model = GPT(cfg)
    model.save(path, extra={"step": 42, "val_loss": 1.5, "tokens_seen": 123456})


def main() -> None:
    tmp_model = os.path.join(ROOT, "checkpoints", "_test_model.npz")
    make_checkpoint(tmp_model)

    import app as webapp  # noqa: E402

    # point the "shakespeare" slot at the freshly written test checkpoint
    webapp.REGISTRY["shakespeare"]["file"] = tmp_model
    webapp.REGISTRY["shakespeare"]["history"] = os.path.join(ROOT, "checkpoints", "train_history.json")
    webapp.service.load("shakespeare")

    client = webapp.app.test_client()

    for path in ("/", "/training", "/api/status", "/api/health", "/api/models",
                 "/api/sources?model=code", "/api/sources?model=shakespeare",
                 "/static/style.css", "/static/app.js"):
        res = client.get(path)
        check(f"GET {path}", res.status_code == 200, f"({res.status_code})")

    status = client.get("/api/status").get_json()
    check("status reports a ready model", status["model"]["ready"] is True)
    check("status exposes param count", status["model"]["params"] > 0,
          f"({status['model']['params']})")

    res = client.post("/api/generate", json={
        "prompt": "ROMEO:", "max_tokens": 12, "temperature": 0.8,
        "top_k": 20, "top_p": 0.9, "seed": 1,
    })
    payload = res.get_json()
    check("POST /api/generate", res.status_code == 200, f"({res.status_code})")
    check("generate returns completion", bool(payload.get("completion")))
    check("generate echoes prompt", payload.get("text", "").startswith("ROMEO:"))

    # determinism with an explicit seed
    again = client.post("/api/generate", json={
        "prompt": "ROMEO:", "max_tokens": 12, "temperature": 0.8,
        "top_k": 20, "top_p": 0.9, "seed": 1,
    }).get_json()
    check("same seed -> same completion",
          again["completion"] == payload["completion"])

    check("empty prompt rejected",
          client.post("/api/generate", json={"prompt": ""}).status_code == 400)
    check("bad temperature rejected",
          client.post("/api/generate", json={"prompt": "x", "temperature": "abc"}).status_code == 400)

    # out-of-range values are clamped, not fatal
    clamped = client.post("/api/generate", json={
        "prompt": "x", "max_tokens": 99999, "temperature": 99, "top_k": 9999, "top_p": 5,
    })
    check("out-of-range params clamped", clamped.status_code == 200,
          f"({clamped.status_code})")

    models = client.get("/api/models").get_json()["models"]
    check("registry lists both models", {m["key"] for m in models} == {"code", "shakespeare"})
    if not os.path.exists(webapp.REGISTRY["code"]["file"]):
        check("unavailable model returns 503",
              client.post("/api/generate", json={"model": "code", "prompt": "x"}).status_code == 503)
    check("unknown model rejected",
          client.post("/api/generate", json={"model": "nope", "prompt": "x"}).status_code == 400)

    # checkpoint round trip
    model, meta = GPT.load(tmp_model)
    check("checkpoint metadata survives", meta.get("step") == 42, f"({meta.get('step')})")
    check("checkpoint config survives", model.cfg.n_embd == 32)

    os.remove(tmp_model)
    print()
    if FAILS:
        print(f"❌ {len(FAILS)} check(s) failed: {FAILS}")
        sys.exit(1)
    print("✅ webapp checks passed")


if __name__ == "__main__":
    main()
