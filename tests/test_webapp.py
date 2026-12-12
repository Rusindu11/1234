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

    # The production registry serves the BPE v3 model/tokenizer pair.
    check("unified registry targets v3 checkpoint",
          os.path.basename(webapp.REGISTRY["unified"]["file"]) == "gpt_unified_v3.npz")
    check("unified registry targets BPE tokenizer",
          os.path.basename(webapp.REGISTRY["unified"]["tokenizer"]) == "combined_bpe_tokenizer.json")

    # point the (single) "unified" slot at the freshly written test checkpoint
    original_file = webapp.REGISTRY["unified"]["file"]
    original_tokenizer = webapp.REGISTRY["unified"]["tokenizer"]
    webapp.REGISTRY["unified"]["file"] = tmp_model
    webapp.REGISTRY["unified"]["tokenizer"] = os.path.join(ROOT, "data", "combined_tokenizer.json")
    webapp.REGISTRY["unified"]["history"] = os.path.join(ROOT, "checkpoints", "train_history.json")
    webapp.service.load("unified")

    client = webapp.app.test_client()

    for path in ("/", "/training", "/integrations", "/api/status", "/api/health", "/api/models",
                 "/api/capabilities", "/api/sources", "/static/style.css", "/static/app.js",
                 "/static/manifest.webmanifest", "/static/icons/app-192.png", "/sw.js"):
        res = client.get(path)
        check(f"GET {path}", res.status_code == 200, f"({res.status_code})")

    manifest = client.get("/static/manifest.webmanifest").get_json()
    check("PWA manifest declares standalone display and PNG icons",
          manifest.get("display") == "standalone" and
          {"192x192", "512x512"} <= {icon.get("sizes") for icon in manifest.get("icons", [])})
    worker = client.get("/sw.js")
    check("service worker controls the app root",
          worker.headers.get("Service-Worker-Allowed") == "/")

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
    check("registry exposes model choices",
          {m["key"] for m in models} == set(webapp.REGISTRY), f"({[m['key'] for m in models]})")
    capabilities = client.get("/api/capabilities").get_json()
    check("capabilities distinguish connected and unavailable modes",
          {mode["id"] for mode in capabilities["modes"]} >= {"chat", "github-models", "image", "video", "research", "agent"})
    check("GitHub public repository search is available without a token",
          next(mode for mode in capabilities["modes"] if mode["id"] == "research")["available"] is True)
    media_modes = [mode for mode in capabilities["modes"] if mode["id"] in {"image", "video"}]
    check("media modes expose configuration-backed readiness",
          len(media_modes) == 2 and all((mode.get("provider") == "Replicate") if mode["available"]
                                        else "REPLICATE_" in mode["detail"] for mode in media_modes))
    agent = client.post("/api/agent", json={"query": "load_tokenizer"})
    agent_payload = agent.get_json()
    check("repo research returns cited local matches",
          agent.status_code == 200 and any(r["path"] == "minigpt/tokenizer.py" for r in agent_payload["results"]))
    check("repo research does not traverse excluded data directories",
          all(not result["path"].startswith(("data/", "checkpoints/")) for result in agent_payload["results"]))
    check("repo research rejects empty queries",
          client.post("/api/agent", json={"query": " "}).status_code == 400)

    # the merged model must see every domain of the corpus
    sources = client.get("/api/sources").get_json()
    check("sources list the merged domains", bool(sources.get("available")))
    check("sources include trading data",
          any(d.get("domain") == "trading" for d in sources.get("domains", [])),
          f"({[d.get('domain') for d in sources.get('domains', [])]})")
    check("sources include the knowledge domain",
          any(d.get("domain") == "sinhala" for d in sources.get("domains", [])),
          f"({[d.get('domain') for d in sources.get('domains', [])]})")
    check("sources expose the Sinhala / assistant / table feeds",
          {"sinhala-text", "assistant", "tables"} <= {s.get("kind") for s in sources.get("knowledge_sources", [])},
          f"({sorted({s.get('kind') for s in sources.get('knowledge_sources', [])})})")
    check("sources report the real per-domain split",
          (sources.get("domains_split") or {}).get("sinhala", {}).get("documents", 0) < 200,
          f"({(sources.get('domains_split') or {}).get('sinhala')})")
    check("assistant code is not tagged as Sinhala",
          (sources.get("domains_split") or {}).get("assistant", {}).get("documents", 0) > 500,
          f"({(sources.get('domains_split') or {}).get('assistant')})")
    check("sources include the trading documents",
          any("binance" in (d.get("name") or "").lower() or "cse" in (d.get("name") or "").lower()
              for d in sources.get("trading_documents", [])))

    # an unavailable checkpoint must 503 rather than 500
    real_file = webapp.REGISTRY["unified"]["file"]
    webapp.REGISTRY["unified"]["file"] = os.path.join(ROOT, "checkpoints", "_nope.npz")
    check("unavailable model returns 503",
          client.post("/api/generate", json={"model": "unified", "prompt": "x"}).status_code == 503)
    webapp.REGISTRY["unified"]["file"] = real_file
    check("unknown model rejected",
          client.post("/api/generate", json={"model": "nope", "prompt": "x"}).status_code == 400)

    # checkpoint round trip
    model, meta = GPT.load(tmp_model)
    check("checkpoint metadata survives", meta.get("step") == 42, f"({meta.get('step')})")
    check("checkpoint config survives", model.cfg.n_embd == 32)

    webapp.REGISTRY["unified"]["file"] = original_file
    webapp.REGISTRY["unified"]["tokenizer"] = original_tokenizer
    os.remove(tmp_model)
    print()
    if FAILS:
        print(f"❌ {len(FAILS)} check(s) failed: {FAILS}")
        sys.exit(1)
    print("✅ webapp checks passed")


if __name__ == "__main__":
    main()
