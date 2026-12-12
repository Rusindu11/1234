"""Ollama adapter tests; the service is mocked and no model is downloaded."""
from __future__ import annotations

import json
import os
import sys
from unittest.mock import patch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "webapp"))

import app as webapp  # noqa: E402


class FakeResponse:
    def __init__(self, payload: dict) -> None:
        self.body = json.dumps(payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self, _size: int = -1) -> bytes:
        return self.body


def main() -> None:
    calls = []

    def fake_urlopen(req, timeout=0):
        calls.append((req, timeout))
        assert req.full_url == "http://127.0.0.1:11434/api/chat"
        payload = json.loads(req.data)
        assert payload["model"] == "qwen2.5:3b"
        assert payload["stream"] is False
        assert payload["messages"] == [{"role": "user", "content": "Hello"}]
        assert payload["options"]["num_predict"] == 500
        return FakeResponse({"message": {"role": "assistant", "content": "Hello from local Ollama."},
                             "prompt_eval_count": 3, "eval_count": 6})

    env = {
        "OLLAMA_ENABLE": "true",
        "OLLAMA_MODEL": "qwen2.5:3b",
        "OLLAMA_BASE_URL": "http://127.0.0.1:11434",
    }
    with patch.dict(os.environ, env, clear=True), \
         patch("app.urllib.request.urlopen", side_effect=fake_urlopen):
        client = webapp.app.test_client()
        response = client.post("/api/ollama/chat", json={
            "messages": [{"role": "user", "content": "Hello"}],
        })
        assert response.status_code == 200, response.get_json()
        payload = response.get_json()
        assert payload["completion"] == "Hello from local Ollama."
        assert payload["provider"] == "Ollama"
        assert payload["usage"] == {"prompt_tokens": 3, "completion_tokens": 6}
        assert len(calls) == 1
        bad = client.post("/api/ollama/chat", json={"messages": [{"role": "system", "content": "No"}]})
        assert bad.status_code == 400

    with patch.dict(os.environ, {}, clear=True):
        disabled = webapp.app.test_client().post("/api/ollama/chat", json={
            "messages": [{"role": "user", "content": "Hello"}],
        })
        assert disabled.status_code == 503

    print("✅ Ollama chat adapter passed with mocked HTTP; no service or model download used")


if __name__ == "__main__":
    main()
