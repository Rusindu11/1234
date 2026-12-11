#!/usr/bin/env python3
"""
Small web app for TinyLM: static UI + a tiny JSON API, stdlib only.

    python server.py            # http://0.0.0.0:8000

Endpoints
    GET  /              the UI
    GET  /api/stats     model config, param count, loss curve, sources
    POST /api/generate  {"prompt": "...", "max_new_tokens": 120,
                         "temperature": 0.9, "top_k": 40}
"""

import csv
import json
import os
import threading
import time
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

import numpy as np

ROOT = os.path.dirname(os.path.abspath(__file__))
WEIGHTS = os.path.join(ROOT, "weights")
WEB = os.path.join(ROOT, "web")


class ModelServer:
    """Holds the weights, reloads them when training writes a new checkpoint."""

    def __init__(self):
        self.lock = threading.Lock()
        self.params = None
        self.cfg = None
        self.meta = {}
        self.vocab = []
        self.mtime = 0.0
        self.load()

    def maybe_reload(self):
        path = os.path.join(WEIGHTS, "model.npz")
        if not os.path.exists(path):
            return
        m = os.path.getmtime(path)
        if m > self.mtime:
            self.load()

    def load(self):
        npz = os.path.join(WEIGHTS, "model.npz")
        meta_path = os.path.join(WEIGHTS, "meta.json")
        with open(meta_path, encoding="utf-8") as f:
            meta = json.load(f)
        params = {k: v.astype(np.float32) for k, v in np.load(npz).items()}
        cfg = {k: meta[k] for k in ("vocab_size", "n_layer", "n_head", "n_embd", "block_size")}
        self.params, self.cfg, self.meta = params, cfg, meta
        self.vocab = meta["vocab"]
        self.stoi = {c: i for i, c in enumerate(self.vocab)}
        self.itos = {i: c for i, c in enumerate(self.vocab)}
        self.mtime = os.path.getmtime(npz)
        print(f"[model] loaded step {meta.get('step')} | {cfg} | vocab {cfg['vocab_size']}", flush=True)

    def encode(self, text):
        return [self.stoi[c] for c in text if c in self.stoi]

    def decode(self, ids):
        return "".join(self.itos[int(i)] for i in ids)

    def generate(self, prompt, max_new_tokens=120, temperature=0.9, top_k=40):
        from tinylm.gpt import generate

        self.maybe_reload()
        ids = self.encode(prompt)
        if not ids:
            ids = self.encode("\n")
        with self.lock:
            t0 = time.time()
            out = generate(
                self.params, self.cfg, np.array([ids], dtype=np.int32),
                max_new_tokens=max_new_tokens, temperature=temperature, top_k=top_k,
                seed=np.random.randint(0, 2**31 - 1),
            )
            ms = (time.time() - t0) * 1000
        return self.decode(out[0][len(ids):]), ms, max_new_tokens

    def loss_curve(self):
        path = os.path.join(WEIGHTS, "loss.csv")
        rows = []
        if os.path.exists(path):
            with open(path, newline="", encoding="utf-8") as f:
                for r in csv.DictReader(f):
                    try:
                        rows.append({
                            "step": int(r["step"]),
                            "train": float(r["train_loss"]),
                            "val": float(r["val_loss"]),
                            "lr": float(r["lr"]),
                            "tokens": int(r["tokens_seen"]),
                            "elapsed": float(r["elapsed"]),
                        })
                    except (KeyError, ValueError):
                        continue
        return rows


MODEL = None


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=WEB, **kw)

    def log_message(self, fmt, *args):
        pass

    def _json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.split("?")[0] == "/api/stats":
            m = MODEL.meta
            return self._json({
                "config": MODEL.cfg,
                "step": m.get("step", 0),
                "steps_planned": m.get("steps_planned", 0),
                "params": m.get("params", 0),
                "val_loss": m.get("val_loss"),
                "train_loss": m.get("train_loss"),
                "best_val_loss": m.get("best_val_loss"),
                "tokens_seen": m.get("tokens_seen", 0),
                "sources": m.get("sources", {}),
                "vocab": MODEL.vocab,
                "loss": MODEL.loss_curve(),
            })
        return super().do_GET()

    def do_POST(self):
        path = self.path.split("?")[0]
        if path == "/api/stream":
            return self._stream()
        if path != "/api/generate":
            return self._json({"error": "not found"}, 404)
        try:
            n = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(n) or b"{}")
            prompt = str(body.get("prompt", ""))[:400]
            max_new = max(1, min(400, int(body.get("max_new_tokens", 120))))
            temp = max(0.05, min(2.0, float(body.get("temperature", 0.9))))
            top_k = int(body.get("top_k", 40))
        except Exception as exc:  # noqa: BLE001
            return self._json({"error": f"bad request: {exc}"}, 400)

        text, ms, ntok = MODEL.generate(prompt, max_new, temp, top_k)
        return self._json({
            "completion": text,
            "ms": round(ms, 1),
            "tokens": ntok,
            "tok_per_s": round(ntok / max(ms / 1000, 1e-6), 1),
        })


    def _params(self):
        try:
            n = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(n) or b"{}")
            return (
                str(body.get("prompt", ""))[:400],
                max(1, min(400, int(body.get("max_new_tokens", 200)))),
                max(0.05, min(2.0, float(body.get("temperature", 0.8)))),
                int(body.get("top_k", 24)),
            )
        except Exception as exc:  # noqa: BLE001
            self._json({"error": f"bad request: {exc}"}, 400)
            return None

    def _stream(self):
        """Server-sent events: one JSON event per generated character."""
        from tinylm.gpt import sample_tokens

        args = self._params()
        if args is None:
            return
        prompt, max_new, temp, top_k = args
        MODEL.maybe_reload()
        ids = MODEL.encode(prompt) or MODEL.encode("\n")

        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()

        t0 = time.time()
        n = 0
        try:
            with MODEL.lock:
                for tid in sample_tokens(MODEL.params, MODEL.cfg, np.array([ids], dtype=np.int32),
                                         max_new_tokens=max_new, temperature=temp, top_k=top_k,
                                         seed=int(np.random.randint(0, 2**31 - 1))):
                    self.wfile.write(
                        b"data: " + json.dumps({"t": MODEL.itos[int(tid)]},
                                               ensure_ascii=False).encode() + b"\n\n")
                    self.wfile.flush()
                    n += 1
            ms = (time.time() - t0) * 1000
            self.wfile.write(b"data: " + json.dumps(
                {"done": True, "ms": round(ms, 1), "tokens": n,
                 "tok_per_s": round(n / max(ms / 1000, 1e-6), 1)}).encode() + b"\n\n")
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass


def main():
    global MODEL
    MODEL = ModelServer()
    port = int(os.environ.get("PORT", 8000))
    srv = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    print(f"[server] serving on http://0.0.0.0:{port}", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
