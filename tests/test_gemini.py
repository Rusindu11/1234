"""Gemini API adapter test; HTTP is mocked and no real key is used."""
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
        assert req.full_url == "https://generativelanguage.googleapis.com/v1beta/models/gemini-3.8-flash:generateContent"
        assert req.get_header("X-goog-api-key") == "test-gemini-key-not-real"
        body = json.loads(req.data)
        assert body["contents"] == [{"role": "user", "parts": [{"text": "Hello"}]}]
        assert body["generationConfig"]["maxOutputTokens"] == 500
        return FakeResponse({
            "candidates": [{"content": {"parts": [{"text": "Hi from mocked Gemini."}]}}],
            "usageMetadata": {"promptTokenCount": 4, "candidatesTokenCount": 7, "totalTokenCount": 11},
        })

    env = {
        "GEMINI_ENABLE": "true",
        "GEMINI_API_KEY": "test-gemini-key-not-real",
        "GEMINI_MODEL": "gemini-3.8-flash",
    }
    with patch.dict(os.environ, env, clear=True), \
         patch("app.urllib.request.urlopen", side_effect=fake_urlopen):
        client = webapp.app.test_client()
        response = client.post("/api/gemini/chat", json={
            "messages": [{"role": "user", "content": "Hello"}],
        })
        assert response.status_code == 200, response.get_json()
        payload = response.get_json()
        assert payload["completion"] == "Hi from mocked Gemini."
        assert payload["usage"]["total_tokens"] == 11
        assert "test-gemini-key-not-real" not in response.get_data(as_text=True)
        assert len(calls) == 1
        bad = client.post("/api/gemini/chat", json={"messages": [{"role": "system", "content": "No"}]})
        assert bad.status_code == 400

    with patch.dict(os.environ, {}, clear=True):
        disabled = webapp.app.test_client().post("/api/gemini/chat", json={
            "messages": [{"role": "user", "content": "Hello"}],
        })
        assert disabled.status_code == 503

    print("✅ Gemini chat adapter passed with mocked HTTP; no network or real API key used")


if __name__ == "__main__":
    main()
