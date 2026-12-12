"""Flask application: chat with the from-scratch GPT + a training dashboard.

Several checkpoints can be served at once (one per training corpus).  Each
entry in ``REGISTRY`` describes a checkpoint + a few suggested prompts; the
UI lets you switch between them.  Checkpoints are loaded lazily so the site
still boots (e.g. on Vercel) when only some of them are present.
"""

from __future__ import annotations

import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

import numpy as np
from flask import Flask, jsonify, render_template, request, send_from_directory

APP_ROOT = os.path.dirname(os.path.abspath(__file__))
REPO_ROOT = os.path.dirname(APP_ROOT)
for path in (REPO_ROOT, APP_ROOT):
    if path not in sys.path:
        sys.path.insert(0, path)

from minigpt import GPT
from minigpt.tokenizer import ByteTokenizer, load_tokenizer

MODEL_DIR = os.environ.get("MINIGPT_MODEL_DIR", os.path.join(REPO_ROOT, "checkpoints"))


def _checkpoint(filename: str) -> str:
    return os.path.join(MODEL_DIR, filename)


# ---------------------------------------------------------------------------
# Serving registry.  ``history`` is the training-history JSON the dashboard
# draws; ``prompts`` are one-click examples for the playground.
# ---------------------------------------------------------------------------
REGISTRY: dict[str, dict] = {
    "unified": {
        "label": "Unified BPE · v3",
        "subtitle": "Sinhala · code · Shakespeare · 4,096-token BPE",
        "file": _checkpoint("gpt_unified_v3.npz"),
        "tokenizer": os.path.join(REPO_ROOT, "data", "combined_bpe_tokenizer.json"),
        "history": _checkpoint("train_history_unified_v3.json"),
        "accent": "#22d3ee",
        "sampling": {"temperature": 0.7, "top_k": 40, "top_p": 0.92,
                     "max_tokens": 160, "repetition_penalty": 1.12,
                     "no_repeat_ngram": 3},
        "prompts": ["සිංහලෙන් කෙටි කතාවක් ලියන්න.",
                    "Explain what this Python function does:",
                    "ROMEO:\n", "timestamp,open,high,low,close,volume\n"],
    },
    "unified-v2": {
        "label": "Unified bytes · v2",
        "subtitle": "Merged corpus · byte tokenizer · 4,200 steps",
        "file": _checkpoint("gpt_unified_v2.npz"),
        "tokenizer": os.path.join(REPO_ROOT, "data", "combined_tokenizer.json"),
        "history": _checkpoint("train_history_unified_v2.json"),
        "accent": "#a78bfa",
        "sampling": {"temperature": 0.65, "top_k": 40, "top_p": 0.92,
                     "max_tokens": 160, "repetition_penalty": 1.12,
                     "no_repeat_ngram": 3},
        "prompts": ["ROMEO:\n", "def train(model, data):\n", "ශ්‍රී ලංකාව යනු"],
    },
    "unified-v1": {
        "label": "Unified · v1",
        "subtitle": "Shakespeare · code · trading · byte tokenizer",
        "file": _checkpoint("gpt_unified.npz"),
        "tokenizer": os.path.join(REPO_ROOT, "data", "combined_tokenizer.json"),
        "history": _checkpoint("train_history_unified.json"),
        "accent": "#f472b6",
        "sampling": {"temperature": 0.7, "top_k": 40, "top_p": 0.92,
                     "max_tokens": 160, "repetition_penalty": 1.1,
                     "no_repeat_ngram": 3},
        "prompts": ["ROMEO:\n", "def softmax(x):\n"],
    },
    "github": {
        "label": "GitHub Code",
        "subtitle": "Code-focused · byte tokenizer",
        "file": _checkpoint("gpt_github.npz"),
        "tokenizer": os.path.join(REPO_ROOT, "data", "github_tokenizer.json"),
        "history": _checkpoint("train_history_github.json"),
        "accent": "#34d399",
        "sampling": {"temperature": 0.7, "top_k": 40, "top_p": 0.92,
                     "max_tokens": 160, "repetition_penalty": 1.1,
                     "no_repeat_ngram": 3},
        "prompts": ["import numpy as np\n\ndef softmax(x):\n", "class "],
    },
    "shakespeare": {
        "label": "Shakespeare",
        "subtitle": "Classic text · byte tokenizer",
        "file": _checkpoint("gpt_nano.npz"),
        "tokenizer": os.path.join(REPO_ROOT, "data", "shakespeare_tokenizer.json"),
        "history": _checkpoint("train_history_shakespeare.json"),
        "accent": "#fbbf24",
        "sampling": {"temperature": 0.75, "top_k": 40, "top_p": 0.92,
                     "max_tokens": 160, "repetition_penalty": 1.1,
                     "no_repeat_ngram": 3},
        "prompts": ["ROMEO:\n", "To be, or not to be,"],
    },
}

def _initial_default() -> str:
    """First key whose checkpoint exists; used when no model is requested."""
    explicit = os.environ.get("MINIGPT_DEFAULT_MODEL")
    if explicit:
        return explicit
    for key, spec in REGISTRY.items():
        if os.path.exists(spec["file"]):
            return key
    return "unified"


DEFAULT_MODEL = _initial_default()


class ModelService:
    """Holds the loaded model + tokenizer behind a lock."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.model: GPT | None = None
        self.tokenizer = ByteTokenizer()
        self.meta: dict = {}
        self.key: str | None = None
        self.path: str | None = None
        self.loaded_at: float | None = None
        self.mtime: float | None = None
        self.error: str | None = None

    # ------------------------------------------------------------------
    def spec(self, key: str) -> dict | None:
        return REGISTRY.get(key)

    def existing_key(self) -> str | None:
        for key in ([DEFAULT_MODEL] + [k for k in REGISTRY if k != DEFAULT_MODEL]):
            spec = REGISTRY.get(key)
            if spec and os.path.exists(spec["file"]):
                return key
        return None

    def load(self, key: str | None = None) -> bool:
        key = key or self.key or self.existing_key()
        if not key:
            return False
        spec = REGISTRY.get(key)
        if not spec or not os.path.exists(spec["file"]):
            return False
        try:
            model, meta = GPT.load(spec["file"])
        except Exception as exc:  # noqa: BLE001 - file may be mid-write
            self.error = f"{type(exc).__name__}: {exc}"
            return False
        tok_path = spec["tokenizer"]
        tokenizer = load_tokenizer(tok_path) if os.path.exists(tok_path) else ByteTokenizer()
        with self.lock:
            self.model = model
            self.meta = meta
            self.tokenizer = tokenizer
            self.key = key
            self.path = spec["file"]
            self.loaded_at = time.time()
            self.mtime = os.path.getmtime(spec["file"])
            self.error = None
        return True

    def ensure(self, key: str | None = None) -> bool:
        """Load ``key`` (or the default) and refresh it if the file changed."""
        target = key or self.key or self.existing_key()
        if not target:
            return False
        spec = REGISTRY.get(target)
        if not spec or not os.path.exists(spec["file"]):
            return False
        stale = (
            self.path != spec["file"]
            or self.model is None
            or os.path.getmtime(spec["file"]) > (self.mtime or 0)
        )
        if stale:
            return self.load(target)
        return True

    @property
    def ready(self) -> bool:
        return self.model is not None

    def info(self, key: str | None = None) -> dict:
        key = key or self.key
        spec = REGISTRY.get(key or "", {})
        available = bool(spec and os.path.exists(spec["file"]))
        base = {
            "key": key,
            "label": spec.get("label"),
            "subtitle": spec.get("subtitle"),
            "available": available,
            "ready": bool(available and self.ready and self.key == key),
        }
        if not base["ready"]:
            return base
        cfg = self.model.cfg
        extra = self.meta or {}
        val = extra.get("val_loss")
        return {
            **base,
            "params": self.model.count_parameters(),
            "config": cfg.to_dict(),
            "step": extra.get("step"),
            "tokens_seen": extra.get("tokens_seen"),
            "val_loss": val,
            "perplexity": None if val is None else float(np.exp(val)),
            "file": os.path.basename(self.path or ""),
            "loaded_at": self.loaded_at,
            "prompts": spec.get("prompts", []),
        }


service = ModelService()
_generation_lock = threading.Lock()

app = Flask(__name__)
app.json.sort_keys = False


def models_payload(active: str | None = None) -> list[dict]:
    return [service.info(key) for key in REGISTRY if key != active]


# --------------------------------------------------------------------- pages
@app.get("/sw.js")
def pwa_service_worker():
    response = send_from_directory(app.static_folder, "sw.js", mimetype="application/javascript")
    response.headers["Service-Worker-Allowed"] = "/"
    response.headers["Cache-Control"] = "no-cache"
    return response


@app.get("/")
def index():
    active = service.existing_key() or DEFAULT_MODEL
    return render_template(
        "index.html", page="home",
        models=[service.info(k) for k in REGISTRY],
        active=active,
        registry={k: {"label": v["label"], "subtitle": v["subtitle"],
                      "accent": v["accent"], "prompts": v["prompts"],
                      "sampling": v["sampling"]}
                  for k, v in REGISTRY.items()},
    )


@app.get("/training")
def training():
    active = request.args.get("model") or service.existing_key() or DEFAULT_MODEL
    if active not in REGISTRY:
        active = DEFAULT_MODEL
    return render_template(
        "training.html", page="training",
        models=[service.info(k) for k in REGISTRY],
        active=active,
        registry={k: {"label": v["label"], "subtitle": v["subtitle"],
                      "accent": v["accent"]}
                  for k, v in REGISTRY.items()},
    )


@app.get("/integrations")
def integrations():
    return render_template(
        "integrations.html", page="integrations",
        active=service.existing_key() or DEFAULT_MODEL,
        models=[service.info(k) for k in REGISTRY],
        registry={k: {"label": v["label"], "subtitle": v["subtitle"],
                      "accent": v["accent"], "prompts": v["prompts"],
                      "sampling": v["sampling"]}
                  for k, v in REGISTRY.items()},
    )


# ---------------------------------------------------------------------- api
@app.get("/api/models")
def api_models():
    return jsonify({"default": DEFAULT_MODEL, "models": [service.info(k) for k in REGISTRY]})


@app.get("/api/capabilities")
def api_capabilities():
    """Report honestly which modalities have a runnable backend right now."""
    text_ready = any(os.path.exists(spec["file"]) for spec in REGISTRY.values())
    github_models_ready = (
        os.environ.get("GITHUB_MODELS_ENABLE", "").lower() in {"1", "true", "yes"}
        and bool(os.environ.get("GITHUB_MODELS_TOKEN", "").strip())
        and bool(os.environ.get("GITHUB_MODELS_MODEL", "").strip())
    )
    replicate_token = bool(os.environ.get("REPLICATE_API_TOKEN", "").strip())
    media_enabled = os.environ.get("REPLICATE_ENABLE_MEDIA", "").lower() in {"1", "true", "yes"}
    image_ready = media_enabled and replicate_token and bool(os.environ.get("REPLICATE_IMAGE_MODEL", "").strip())
    video_ready = media_enabled and replicate_token and bool(os.environ.get("REPLICATE_VIDEO_MODEL", "").strip())
    return jsonify({
        "modes": [
            {"id": "chat", "label": "Chat", "available": text_ready,
             "detail": "Local experimental text-completion checkpoints."},
            {"id": "github-models", "label": "GitHub Models AI", "available": github_models_ready,
             "provider": "GitHub Models" if github_models_ready else None,
             "detail": "Optional hosted chat API; account access and free quota depend on GitHub's current plan." if github_models_ready else
                       "Set GITHUB_MODELS_ENABLE=true, GITHUB_MODELS_TOKEN, and GITHUB_MODELS_MODEL server-side; free usage depends on account quota."},
            {"id": "image", "label": "Image", "available": image_ready,
             "provider": "Replicate" if image_ready else None,
             "detail": "Configured through Replicate." if image_ready else
                       "Set REPLICATE_ENABLE_MEDIA=true plus REPLICATE_API_TOKEN and REPLICATE_IMAGE_MODEL server-side."},
            {"id": "video", "label": "Video", "available": video_ready,
             "provider": "Replicate" if video_ready else None,
             "detail": "Configured through Replicate." if video_ready else
                       "Set REPLICATE_ENABLE_MEDIA=true plus REPLICATE_API_TOKEN and REPLICATE_VIDEO_MODEL server-side."},
            {"id": "research", "label": "GitHub search", "available": True,
             "provider": "GitHub API",
             "detail": "Searches public GitHub repositories without a token; this is repository discovery, not general web or code search."},
            {"id": "agent", "label": "Repo research", "available": True,
             "detail": "Read-only local source search with file-and-line citations. It does not execute code or access the network."},
        ],
        "note": "Replicate credentials stay server-side. Only configured hosted image/video models are callable; reference projects are not executed by this app.",
    })


REPLICATE_API = "https://api.replicate.com/v1"
_MEDIA_RATE_LOCK = threading.Lock()
_MEDIA_REQUESTS: dict[str, list[float]] = {}


def _consume_media_quota() -> bool:
    """Small per-process guard against accidental repeated paid generations."""
    now = time.time()
    client = request.remote_addr or "unknown"
    with _MEDIA_RATE_LOCK:
        recent = [stamp for stamp in _MEDIA_REQUESTS.get(client, []) if now - stamp < 600]
        if len(recent) >= 3:
            _MEDIA_REQUESTS[client] = recent
            return False
        recent.append(now)
        _MEDIA_REQUESTS[client] = recent
        return True


def _replicate_target(modality: str) -> tuple[str, str | None]:
    model = os.environ.get(f"REPLICATE_{modality.upper()}_MODEL", "").strip()
    version = os.environ.get(f"REPLICATE_{modality.upper()}_VERSION", "").strip() or None
    if not re.fullmatch(r"[A-Za-z0-9_-]+/[A-Za-z0-9_.-]+", model):
        raise ValueError(f"Configure REPLICATE_{modality.upper()}_MODEL as owner/model.")
    if version and not re.fullmatch(r"[A-Za-z0-9]{32,64}", version):
        raise ValueError(f"REPLICATE_{modality.upper()}_VERSION must be a version hash.")
    return model, version


def _replace_prompt(value, prompt: str):
    if isinstance(value, str):
        return value.replace("{{prompt}}", prompt)
    if isinstance(value, list):
        return [_replace_prompt(item, prompt) for item in value]
    if isinstance(value, dict):
        return {key: _replace_prompt(item, prompt) for key, item in value.items()}
    return value


def _replicate_input(modality: str, prompt: str) -> dict:
    template = os.environ.get(f"REPLICATE_{modality.upper()}_INPUT_JSON", "").strip()
    if not template:
        return {"prompt": prompt}
    if "{{prompt}}" not in template:
        raise ValueError("Input template must include {{prompt}} in a string value.")
    try:
        value = json.loads(template)
    except json.JSONDecodeError as exc:
        raise ValueError(f"REPLICATE_{modality.upper()}_INPUT_JSON must be valid JSON.") from exc
    if not isinstance(value, dict):
        raise ValueError("Replicate model input template must be a JSON object.")
    return _replace_prompt(value, prompt)


def _replicate_request(method: str, path: str, payload: dict | None = None) -> dict:
    token = os.environ.get("REPLICATE_API_TOKEN", "").strip()
    if not token:
        raise ValueError("Set REPLICATE_API_TOKEN in the server environment.")
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(
        f"{REPLICATE_API}{path}", data=data, method=method,
        headers={"Authorization": f"Bearer {token}",
                 "Content-Type": "application/json", "Prefer": "wait=10"},
    )
    try:
        with urllib.request.urlopen(req, timeout=25) as response:
            raw = response.read(1_000_000)
    except urllib.error.HTTPError as exc:
        # Never reflect provider headers or authorization details to the client.
        detail = "Provider rejected the request. Check model slug, input schema, and account access."
        try:
            provider_body = json.loads(exc.read(64_000).decode("utf-8", "replace"))
            if isinstance(provider_body, dict) and isinstance(provider_body.get("detail"), str):
                detail = provider_body["detail"][:300]
        except Exception:
            pass
        if token:
            detail = detail.replace(token, "[redacted]")
        raise RuntimeError(f"Replicate returned HTTP {exc.code}: {detail}") from None
    except (urllib.error.URLError, TimeoutError) as exc:
        raise RuntimeError("Could not reach Replicate from the application server.") from None
    try:
        response_data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise RuntimeError("Replicate returned an invalid response.") from None
    if not isinstance(response_data, dict):
        raise RuntimeError("Replicate returned an unexpected response format.")
    return response_data


@app.post("/api/media/<modality>")
def api_media_create(modality: str):
    if modality not in {"image", "video"}:
        return jsonify({"error": "unsupported media type"}), 404
    payload = request.get_json(silent=True) or {}
    prompt = str(payload.get("prompt", "")).strip()
    if not prompt:
        return jsonify({"error": "prompt is required"}), 400
    if len(prompt) > 2_000:
        return jsonify({"error": "prompt must be 2,000 characters or fewer"}), 400
    if os.environ.get("REPLICATE_ENABLE_MEDIA", "").lower() not in {"1", "true", "yes"}:
        return jsonify({"error": "Media generation is disabled. Set REPLICATE_ENABLE_MEDIA=true to explicitly enable paid jobs."}), 503
    try:
        model, version = _replicate_target(modality)
        model_input = _replicate_input(modality, prompt)
        if version:
            body = {"version": version, "input": model_input}
            path = "/predictions"
        else:
            body = {"input": model_input}
            path = f"/models/{model}/predictions"
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 503
    if not _consume_media_quota():
        return jsonify({"error": "Rate limit: up to 3 media jobs per client every 10 minutes."}), 429
    try:
        result = _replicate_request("POST", path, body)
    except RuntimeError as exc:
        return jsonify({"error": str(exc)}), 502
    if not result.get("id"):
        return jsonify({"error": "Replicate returned no prediction id."}), 502
    return jsonify({"id": result.get("id"), "status": result.get("status"),
                    "output": result.get("output"), "error": result.get("error"),
                    "model": model}), 202 if result.get("status") in {"starting", "processing"} else 200


@app.get("/api/media/<modality>/<prediction_id>")
def api_media_status(modality: str, prediction_id: str):
    if modality not in {"image", "video"}:
        return jsonify({"error": "unsupported media type"}), 404
    if not re.fullmatch(r"[A-Za-z0-9-]{8,100}", prediction_id):
        return jsonify({"error": "invalid prediction id"}), 400
    try:
        result = _replicate_request("GET", f"/predictions/{prediction_id}")
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 503
    except RuntimeError as exc:
        return jsonify({"error": str(exc)}), 502
    return jsonify({"id": result.get("id"), "status": result.get("status"),
                    "output": result.get("output"), "error": result.get("error")})


_GITHUB_SEARCH_LOCK = threading.Lock()
_GITHUB_SEARCH_TIMES: list[float] = []
_GITHUB_SEARCH_CACHE: dict[str, tuple[float, list[dict]]] = {}


@app.post("/api/github/search")
def api_github_search():
    """Unauthenticated GitHub repository discovery (not code search)."""
    payload = request.get_json(silent=True) or {}
    query = str(payload.get("query", "")).strip()
    if not query:
        return jsonify({"error": "query is required"}), 400
    if len(query) > 256:
        return jsonify({"error": "query must be 256 characters or fewer"}), 400

    now = time.time()
    key = query.casefold()
    with _GITHUB_SEARCH_LOCK:
        cached = _GITHUB_SEARCH_CACHE.get(key)
        if cached and cached[0] > now:
            return jsonify({"query": query, "cached": True, "results": cached[1],
                            "note": "Public GitHub repository search; not code search."})
        _GITHUB_SEARCH_TIMES[:] = [stamp for stamp in _GITHUB_SEARCH_TIMES if now - stamp < 60]
        if len(_GITHUB_SEARCH_TIMES) >= 7:
            return jsonify({"error": "GitHub search quota is busy. Try again in a minute."}), 429
        _GITHUB_SEARCH_TIMES.append(now)

    params = urllib.parse.urlencode({"q": query, "sort": "stars", "order": "desc", "per_page": 5})
    req = urllib.request.Request(
        f"https://api.github.com/search/repositories?{params}",
        headers={"Accept": "application/vnd.github+json",
                 "X-GitHub-Api-Version": "2022-11-28",
                 "User-Agent": "miniGPT-public-repo-search"},
        method="GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=8) as response:
            raw = response.read(1_000_000)
        data = json.loads(raw.decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code in {403, 429}:
            return jsonify({"error": "GitHub public API rate limit reached. Please wait and retry."}), 429
        return jsonify({"error": f"GitHub API returned HTTP {exc.code}."}), 502
    except (urllib.error.URLError, TimeoutError):
        return jsonify({"error": "Could not reach api.github.com from the app server."}), 502
    except (UnicodeDecodeError, json.JSONDecodeError):
        return jsonify({"error": "GitHub returned an invalid response."}), 502
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        return jsonify({"error": "GitHub returned an unexpected response format."}), 502

    results = []
    for repo in data.get("items", [])[:5]:
        if not isinstance(repo, dict):
            continue
        license_info = repo.get("license") or {}
        results.append({
            "name": repo.get("full_name", ""),
            "description": (repo.get("description") or "")[:300],
            "url": repo.get("html_url", ""),
            "stars": repo.get("stargazers_count", 0),
            "language": repo.get("language"),
            "license": license_info.get("spdx_id") or license_info.get("name"),
            "updated_at": repo.get("updated_at"),
        })
    with _GITHUB_SEARCH_LOCK:
        _GITHUB_SEARCH_CACHE[key] = (time.time() + 300, results)
        if len(_GITHUB_SEARCH_CACHE) > 100:
            oldest = sorted(_GITHUB_SEARCH_CACHE, key=lambda q: _GITHUB_SEARCH_CACHE[q][0])[:25]
            for old in oldest:
                _GITHUB_SEARCH_CACHE.pop(old, None)
    return jsonify({"query": query, "cached": False, "results": results,
                    "note": "Public GitHub repository search; not code search."})


_GITHUB_MODELS_LOCK = threading.Lock()
_GITHUB_MODELS_TIMES: dict[str, list[float]] = {}


@app.post("/api/github/models/chat")
def api_github_models_chat():
    """Optional OpenAI-compatible GitHub Models inference; credential stays server-side."""
    if os.environ.get("GITHUB_MODELS_ENABLE", "").lower() not in {"1", "true", "yes"}:
        return jsonify({"error": "GitHub Models is disabled. Explicitly set GITHUB_MODELS_ENABLE=true to opt in."}), 503
    token = os.environ.get("GITHUB_MODELS_TOKEN", "").strip()
    model = os.environ.get("GITHUB_MODELS_MODEL", "").strip()
    if not token or not re.fullmatch(r"[A-Za-z0-9._/-]{2,160}", model):
        return jsonify({"error": "Configure a server-side GitHub Models token and model id."}), 503

    payload = request.get_json(silent=True) or {}
    messages = payload.get("messages")
    if not isinstance(messages, list) or not messages or len(messages) > 16:
        return jsonify({"error": "messages must contain 1 to 16 entries."}), 400
    clean_messages = []
    chars = 0
    for item in messages:
        if not isinstance(item, dict) or item.get("role") not in {"user", "assistant"}:
            return jsonify({"error": "message roles must be user or assistant."}), 400
        content = item.get("content")
        if not isinstance(content, str) or not content.strip() or len(content) > 4_000:
            return jsonify({"error": "each message must contain 1 to 4,000 characters."}), 400
        chars += len(content)
        clean_messages.append({"role": item["role"], "content": content})
    if chars > 12_000:
        return jsonify({"error": "conversation is too long for this endpoint."}), 400

    client = request.remote_addr or "unknown"
    now = time.time()
    with _GITHUB_MODELS_LOCK:
        recent = [stamp for stamp in _GITHUB_MODELS_TIMES.get(client, []) if now - stamp < 600]
        if len(recent) >= 5:
            _GITHUB_MODELS_TIMES[client] = recent
            return jsonify({"error": "Limit reached: five hosted chat requests per client every ten minutes."}), 429
        recent.append(now)
        _GITHUB_MODELS_TIMES[client] = recent

    try:
        temperature = min(max(float(payload.get("temperature", 0.7)), 0.0), 2.0)
        max_tokens = min(max(int(payload.get("max_tokens", 500)), 1), 1_000)
    except (TypeError, ValueError):
        return jsonify({"error": "invalid generation settings"}), 400
    body = json.dumps({"model": model, "messages": clean_messages,
                       "temperature": temperature, "max_tokens": max_tokens}).encode("utf-8")
    req = urllib.request.Request(
        "https://models.github.ai/inference/chat/completions", data=body, method="POST",
        headers={"Authorization": f"Bearer {token}",
                 "Content-Type": "application/json",
                 "Accept": "application/vnd.github+json",
                 "X-GitHub-Api-Version": "2022-11-28",
                 "User-Agent": "miniGPT-GitHub-Models"},
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            raw = response.read(1_000_000)
        result = json.loads(raw.decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code in {401, 403}:
            return jsonify({"error": "GitHub Models rejected access. Verify token permissions, model id, and account access."}), 502
        if exc.code == 429:
            return jsonify({"error": "GitHub Models quota/rate limit reached. Check your account's current quota."}), 429
        return jsonify({"error": f"GitHub Models returned HTTP {exc.code}."}), 502
    except (urllib.error.URLError, TimeoutError):
        return jsonify({"error": "Could not reach the GitHub Models inference endpoint."}), 502
    except (UnicodeDecodeError, json.JSONDecodeError):
        return jsonify({"error": "GitHub Models returned an invalid response."}), 502

    if not isinstance(result, dict):
        return jsonify({"error": "GitHub Models returned an unexpected response."}), 502
    choices = result.get("choices") or []
    if not choices or not isinstance(choices[0], dict):
        return jsonify({"error": "GitHub Models returned no assistant response."}), 502
    assistant = choices[0].get("message") or {}
    completion = assistant.get("content") if isinstance(assistant, dict) else None
    if not isinstance(completion, str):
        return jsonify({"error": "GitHub Models returned an unsupported response format."}), 502
    return jsonify({"completion": completion, "provider": "GitHub Models",
                    "model": model, "usage": result.get("usage")})


@app.post("/api/agent")
def api_agent():
    """Read-only repository search. Never executes files or accesses the network."""
    payload = request.get_json(silent=True) or {}
    query = str(payload.get("query", "")).strip()
    if not query:
        return jsonify({"error": "query is required"}), 400
    if len(query) > 500:
        return jsonify({"error": "query must be 500 characters or fewer"}), 400

    terms = {term.casefold() for term in re.findall(r"[\w-]{2,}", query)}
    stop = {"what", "where", "when", "which", "with", "from", "this", "that",
            "have", "does", "show", "tell", "find", "about", "please", "the", "and"}
    terms -= stop
    if not terms:
        terms = {query.casefold()}

    allowed_dirs = ("minigpt", "scripts", "webapp", "tests", "docs")
    allowed_root_files = {"README.md", "Makefile"}
    allowed_exts = {".py", ".js", ".html", ".css", ".md"}
    ignored_dirs = {".git", ".venv", "__pycache__", "node_modules", "checkpoints",
                    "data", "build", "dist", "coverage"}
    hits = []
    scanned = 0

    def consider(path: str) -> None:
        nonlocal scanned
        try:
            if os.path.islink(path) or os.path.getsize(path) > 1_000_000:
                return
            with open(path, encoding="utf-8", errors="ignore") as fh:
                lines = fh.readlines()
        except OSError:
            return
        scanned += 1
        rel = os.path.relpath(path, REPO_ROOT).replace(os.sep, "/")
        filename_terms = set(re.findall(r"[\w-]{2,}", os.path.basename(path).casefold()))
        for number, line in enumerate(lines, 1):
            lower = line.casefold()
            matching = [term for term in terms if term in lower]
            if not matching:
                continue
            score = len(matching) + 2 * len(filename_terms & terms)
            excerpt = " ".join(line.strip().split())
            excerpt = re.sub(r"(?i)\b(?:sk-[A-Za-z0-9_-]{16,}|ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|AIza[A-Za-z0-9_-]{30,})\b", "[redacted]", excerpt)
            excerpt = re.sub(r"(?i)(api[_-]?key|token|secret|password)(\s*[:=]\s*)(['\"]?)[^\s,'\"]{12,}", r"\1\2[redacted]", excerpt)
            if len(excerpt) > 240:
                excerpt = excerpt[:237] + "..."
            hits.append({"path": rel, "line": number, "excerpt": excerpt, "score": score})

    for directory in allowed_dirs:
        base = os.path.join(REPO_ROOT, directory)
        if not os.path.isdir(base):
            continue
        for current, dirs, files in os.walk(base, followlinks=False):
            dirs[:] = [name for name in dirs if name not in ignored_dirs and not name.startswith(".")]
            for filename in files:
                if os.path.splitext(filename)[1].lower() in allowed_exts:
                    consider(os.path.join(current, filename))
                    if scanned >= 1200:
                        break
            if scanned >= 1200:
                break
    for filename in allowed_root_files:
        path = os.path.join(REPO_ROOT, filename)
        if os.path.isfile(path):
            consider(path)

    hits.sort(key=lambda item: (-item["score"], item["path"], item["line"]))
    return jsonify({
        "kind": "read_only_repo_search",
        "query": query,
        "scanned_files": scanned,
        "results": hits[:12],
        "note": "Read-only local search only. No source code was executed and no network search was performed.",
    })


@app.get("/api/status")
def api_status():
    key = request.args.get("model")
    # Pick up checkpoints that appear (or change) while training runs.
    try:
        service.ensure(key)
    except Exception as exc:  # noqa: BLE001
        service.error = str(exc)
    info = service.info(key or service.key)
    return jsonify({
        "model": info,
        "history": _history_summary(key or service.key),
        "models": [service.info(k) for k in REGISTRY],
        "error": service.error,
    })


@app.post("/api/generate")
def api_generate():
    payload = request.get_json(silent=True) or {}
    prompt = str(payload.get("prompt", ""))
    if not prompt.strip():
        return jsonify({"error": "prompt is required"}), 400

    key = payload.get("model") or service.key or DEFAULT_MODEL
    if key not in REGISTRY:
        return jsonify({"error": f"unknown model {key!r}"}), 400

    try:
        temperature = float(payload.get("temperature", 0.8))
        top_k = int(payload.get("top_k", 40))
        top_p = float(payload.get("top_p", 0.95))
        max_tokens = int(payload.get("max_tokens", 220))
        repetition_penalty = float(payload.get("repetition_penalty", 1.05))
        try:
            no_repeat_ngram = int(payload.get("no_repeat_ngram") or 0) or None
        except (TypeError, ValueError):
            no_repeat_ngram = None
        seed = payload.get("seed")
        seed = int(seed) if seed not in (None, "") else None
    except (TypeError, ValueError):
        return jsonify({"error": "invalid sampling parameters"}), 400

    if not service.ensure(key):
        spec = REGISTRY[key]
        return jsonify({
            "error": f"{spec['label']} model එක තවම train වෙනවා හෝ checkpoint එක නැහැ — "
                     f"training page එකේ progress එක බලන්න."
        }), 503

    temperature = min(max(temperature, 0.05), 2.0)
    max_tokens = min(max(max_tokens, 1), 600)
    top_k = min(max(top_k, 0), service.model.cfg.vocab_size)
    top_p = min(max(top_p, 0.05), 1.0)
    repetition_penalty = min(max(repetition_penalty, 1.0), 2.0)
    if no_repeat_ngram is not None:
        no_repeat_ngram = min(max(no_repeat_ngram, 2), 8)

    started = time.time()
    with _generation_lock, service.lock:
        tok = service.tokenizer
        ids = tok.encode(prompt) or tok.encode(" ")
        ids = ids[-service.model.block_size:]
        out = service.model.generate(
            np.array([ids]),
            max_new_tokens=max_tokens,
            temperature=temperature,
            top_k=top_k if top_k > 0 else None,
            top_p=top_p,
            repetition_penalty=repetition_penalty,
            no_repeat_ngram=no_repeat_ngram,
            seed=seed,
        )
        completion = tok.decode_clean(out[0].tolist()[len(ids):])
        info = service.info(service.key)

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
            "repetition_penalty": repetition_penalty,
            "no_repeat_ngram": no_repeat_ngram,
            "seed": seed,
        },
        "model": info,
    })


@app.post("/api/reload")
def api_reload():
    ok = service.load(request.json.get("model") if request.is_json else None)
    return jsonify({"reloaded": ok, "model": service.info()}), (200 if ok else 503)


@app.get("/api/sources")
def api_sources():
    """Where the training text came from: every domain of the merged corpus."""
    # One model now, so the answer no longer depends on the requested key.
    data: dict = {"available": True, "domains": [], "sources": [],
                  "license_policy": []}
    merged = os.path.join(REPO_ROOT, "data", "combined", "manifest.json")
    if os.path.exists(merged):
        try:
            with open(merged, encoding="utf-8") as fh:
                m = json.load(fh)
            data["corpus_bytes"] = m.get("corpus_bytes")
            data["documents"] = m.get("documents")
            data["created"] = m.get("created")
            data["domains"] = [
                {"domain": name, **info} for name, info in (m.get("domains") or {}).items()
            ]
            data["domains_split"] = m.get("domains_split") or {}
        except (json.JSONDecodeError, OSError):
            pass

    github = os.path.join(REPO_ROOT, "data", "github", "manifest.json")
    if os.path.exists(github):
        try:
            with open(github, encoding="utf-8") as fh:
                gh = json.load(fh)
            data["repos"] = gh.get("repos")
            data["files"] = gh.get("files")
            data["license_policy"] = gh.get("license_policy") or []
            for src in (gh.get("sources") or [])[:9]:
                data["sources"].append({**src, "domain": "github-code"})
        except (json.JSONDecodeError, OSError) as exc:
            data["github_error"] = str(exc)

    knowledge = os.path.join(REPO_ROOT, "data", "knowledge", "manifest.json")
    if os.path.exists(knowledge):
        try:
            with open(knowledge, encoding="utf-8") as fh:
                kn = json.load(fh)
            data["knowledge_notes"] = kn.get("notes") or []
            data["knowledge_sources"] = [
                {"name": s.get("name"), "kind": s.get("kind"),
                 "bytes": s.get("bytes"), "license": s.get("license"),
                 "repo": s.get("repo"), "detail": s.get("detail")}
                for s in (kn.get("sources") or [])
            ]
        except (json.JSONDecodeError, OSError) as exc:
            data["knowledge_error"] = str(exc)

    trading = os.path.join(REPO_ROOT, "data", "trading", "manifest.json")
    if os.path.exists(trading):
        try:
            with open(trading, encoding="utf-8") as fh:
                tr = json.load(fh)
            data["trading_synthetic"] = tr.get("synthetic")
            data["trading_notes"] = tr.get("notes") or []
            for src in tr.get("sources") or []:
                if src.get("repo"):
                    data["sources"].append({
                        "repo": src["repo"],
                        "language": src.get("language") or "mixed",
                        "license": src.get("license"),
                        "stars": src.get("stars"),
                        "bytes": src.get("bytes"),
                        "url": src.get("url"),
                        "domain": "trading-code",
                    })
            data["trading_documents"] = [
                {"name": s["name"], "kind": s.get("kind"),
                 "bytes": s.get("bytes"), "origin": s.get("origin")}
                for s in (tr.get("sources") or []) if s.get("name") and not s.get("repo")
            ]
        except (json.JSONDecodeError, OSError) as exc:
            data["trading_error"] = str(exc)

    if not os.path.exists(merged) and not data["sources"]:
        return jsonify({
            "available": False,
            "message": "manifest නැහැ — scripts/merge_corpora.py එක run කරන්න.",
        })
    return jsonify(data)


@app.get("/api/history")
def api_history():
    return jsonify(_history_summary(request.args.get("model") or service.key))


@app.get("/api/health")
def api_health():
    return jsonify({"ok": True, "model_ready": service.ready, "model": service.key})


def _history_summary(key: str | None) -> dict:
    spec = REGISTRY.get(key or "")
    candidates = [spec["history"]] if spec else []
    candidates.append(_checkpoint("train_history.json"))
    for path in candidates:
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
