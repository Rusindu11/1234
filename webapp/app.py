"""Flask application: chat with the from-scratch GPT + a training dashboard.

The model is loaded lazily from ``checkpoints/`` so the site still boots
(e.g. on Vercel) when no weights are present — the UI then shows training
status instead of a chat box.
"""

from __future__ import annotations

import json
import os
import sys
import threading
import time

import numpy as np
from flask import Flask, jsonify, render_template, request

APP_ROOT = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(APP_ROOT)
for path in (REPO_ROOT, APP_ROOT):
    if path not in sys.path:
        sys.path.insert(0, path)

from minigpt import GPT
from minigpt.tokenizer import ByteTokenizer, load_tokenizer

MODEL_DIR = os.environ.get("MINIGPT_MODEL_DIR", os.path.join(REPO_ROOT, "checkpoints"))
HISTORY_PATH = os.path.join(MODEL_DIR, "train_history.json")

DEFAULT_MODEL = os.environ.get("MINIGPT_MODEL", os.path.join(MODEL_DIR, "gpt_nano.npz"))

CANDIDATE_FILES = [
    "gpt_nano.npz",
    "gpt_nano_latest.npz",
    "gpt_mini.npz",
]


class ModelService:
    """Holds the current model + tokenizer behind a lock."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.model: GPT | None = None
        self.tokenizer = ByteTokenizer()
        self.meta: dict = {}
        self.path: str | None = None
        self.loaded_at: float | None = None
        self.mtime: float | None = None

    # ------------------------------------------------------------------
    def _pick_path(self) -> str | None:
        if os.path.exists(DEFAULT_MODEL):
            return DEFAULT_MODEL
        for name in CANDIDATE_FILES:
            candidate = os.path.join(MODEL_DIR, name)
            if os.path.exists(candidate):
                return candidate
        return None

    def load(self, path: str | None = None) -> bool:
        path = path or self._pick_path()
        if not path or not os.path.exists(path):
            return False
        model, meta = GPT.load(path)
        tok_path = os.path.join(REPO_ROOT, "data", "shakespeare_tokenizer.json")
        tokenizer = load_tokenizer(tok_path) if os.path.exists(tok_path) else ByteTokenizer()
        with self.lock:
            self.model = model
            self.meta = meta
            self.tokenizer = tokenizer
            self.path = path
            self.loaded_at = time.time()
            self.mtime = os.path.getmtime(path)
        return True

    def reload(self) -> bool:
        return self.load(self.path)

    @property
    def ready(self) -> bool:
        return self.model is not None

    def stale(self) -> bool:
        """True when the checkpoint on disk is newer than the loaded one."""
        if not self.ready or not self.path or not os.path.exists(self.path):
            return False
        return os.path.getmtime(self.path) > (self.mtime or 0)

    def info(self) -> dict:
        if not self.ready:
            return {"ready": False}
        cfg = self.model.cfg
        extra = self.meta or {}
        return {
            "ready": True,
            "params": self.model.count_parameters(),
            "config": cfg.to_dict(),
            "step": extra.get("step"),
            "tokens_seen": extra.get("tokens_seen"),
            "val_loss": extra.get("val_loss"),
            "perplexity": None if extra.get("val_loss") is None else float(np.exp(extra["val_loss"])),
            "file": os.path.basename(self.path or ""),
            "loaded_at": self.loaded_at,
        }


service = ModelService()
_generation_lock = threading.Lock()

app = Flask(__name__)
app.json.sort_keys = False


# --------------------------------------------------------------------- pages
@app.get("/")
def index():
    return render_template("index.html", page="home", info=service.info())


@app.get("/training")
def training():
    return render_template("training.html", page="training", info=service.info())


# ---------------------------------------------------------------------- api
@app.get("/api/status")
def api_status():
    # While a training run is in progress the checkpoint appears mid-run, so a
    # failed/absent load is retried here instead of needing a server restart.
    if not service.ready or service.stale():
        try:
            service.reload() or service.load()
        except Exception:  # noqa: BLE001 - partially written file during training
            pass
    return jsonify({
        "model": service.info(),
        "history": _history_summary(),
    })


@app.post("/api/generate")
def api_generate():
    payload = request.get_json(silent=True) or {}
    prompt = str(payload.get("prompt", "")).strip()
    if not prompt:
        return jsonify({"error": "prompt is required"}), 400

    try:
        temperature = float(payload.get("temperature", 0.8))
        top_k = int(payload.get("top_k", 40))
        top_p = float(payload.get("top_p", 0.95))
        max_tokens = int(payload.get("max_tokens", 200))
        seed = payload.get("seed")
        seed = int(seed) if seed not in (None, "") else None
    except (TypeError, ValueError):
        return jsonify({"error": "invalid sampling parameters"}), 400

    temperature = min(max(temperature, 0.05), 2.0)
    max_tokens = min(max(max_tokens, 1), 600)
    top_k = min(max(top_k, 0), service.model.cfg.vocab_size if service.ready else 256)
    top_p = min(max(top_p, 0.05), 1.0)

    if not service.ready:
        try:
            service.load()
        except Exception:  # noqa: BLE001
            pass
    if not service.ready:
        return jsonify({
            "error": "තවම checkpoint එකක් නැහැ — training දුවන ගමන්. "
                     "Training page එකේ progress එක බලන්න."
        }), 503

    started = time.time()
    with _generation_lock, service.lock:
        tok = service.tokenizer
        ids = tok.encode(prompt)
        if not ids:
            ids = tok.encode(" ")
        model = service.model
        block = model.block_size
        ids = ids[-block:]
        out = model.generate(
            np.array([ids]),
            max_new_tokens=max_tokens,
            temperature=temperature,
            top_k=top_k if top_k > 0 else None,
            top_p=top_p,
            seed=seed,
        )
        completion = tok.decode_clean(out[0].tolist()[len(ids):])

    return jsonify({
        "completion": completion,
        "text": prompt + completion,
        "prompt_tokens": len(ids),
        "generated_tokens": max_tokens,
        "elapsed_ms": round((time.time() - started) * 1000),
        "params": {
            "temperature": temperature,
            "top_k": top_k,
            "top_p": top_p,
            "seed": seed,
        },
        "model": service.info(),
    })


@app.post("/api/reload")
def api_reload():
    ok = service.reload() or service.load()
    return jsonify({"reloaded": ok, "model": service.info()}), (200 if ok else 503)


@app.get("/api/history")
def api_history():
    return jsonify(_history_summary())


@app.get("/api/health")
def api_health():
    return jsonify({"ok": True, "model_ready": service.ready})


def _history_summary() -> dict:
    for path in (HISTORY_PATH, os.path.join(MODEL_DIR, "train_history.json")):
        if os.path.exists(path):
            try:
                with open(path, encoding="utf-8") as fh:
                    data = json.load(fh)
                data["available"] = True
                return data
            except (json.JSONDecodeError, OSError):
                continue
    return {"available": False}


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    service.load()
    app.run(host="0.0.0.0", port=port, debug=os.environ.get("FLASK_DEBUG") == "1")
