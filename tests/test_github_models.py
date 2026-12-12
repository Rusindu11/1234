"""GitHub Models inference adapter test; HTTP is mocked and no secret is real."""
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
        assert req.full_url == "https://models.github.ai/inference/chat/completions"
        assert req.get_header("Authorization") == "Bearer test-models-token-not-real"
        payload = json.loads(req.data)
        assert payload["model"] == "openai/example-model"
        assert payload["messages"] == [{"role": "user", "content": "Hello"}]
        return FakeResponse({"choices": [{"message": {"role": "assistant", "content": "Hi from mocked inference."}}],
                             "usage": {"total_tokens": 12}})

    env = {
        "GITHUB_MODELS_ENABLE": "true",
        "GITHUB_MODELS_TOKEN": "test-models-token-not-real",
        "GITHUB_MODELS_MODEL": "openai/example-model",
    }
    with patch.dict(os.environ, env, clear=False), \
         patch("app.urllib.request.urlopen", side_effect=fake_urlopen):
        response = webapp.app.test_client().post("/api/github/models/chat", json={
            "messages": [{"role": "user", "content": "Hello"}],
        })
        assert response.status_code == 200, response.get_json()
        payload = response.get_json()
        assert payload["completion"] == "Hi from mocked inference."
        assert payload["usage"]["total_tokens"] == 12
        assert "test-models-token-not-real" not in response.get_data(as_text=True)
        assert len(calls) == 1
    print("✅ GitHub Models chat adapter passed with mocked HTTP; no network or real token used")


if __name__ == "__main__":
    main()
