"""GitHub public repo-search API tests; transport is mocked, no network needed."""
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
    webapp._GITHUB_SEARCH_CACHE.clear()
    webapp._GITHUB_SEARCH_TIMES.clear()
    calls = []

    def fake_urlopen(req, timeout=0):
        calls.append((req, timeout))
        assert req.full_url.startswith("https://api.github.com/search/repositories?")
        assert "q=vector+database" in req.full_url
        assert req.get_header("Authorization") is None  # unauthenticated/free public API
        assert timeout == 8
        return FakeResponse({"items": [{
            "full_name": "sample/vector-db",
            "description": "A sample vector database",
            "html_url": "https://github.com/sample/vector-db",
            "stargazers_count": 321,
            "language": "Python",
            "license": {"spdx_id": "MIT"},
            "updated_at": "2026-01-01T00:00:00Z",
        }]})

    with patch("app.urllib.request.urlopen", side_effect=fake_urlopen):
        client = webapp.app.test_client()
        first = client.post("/api/github/search", json={"query": "vector database"})
        assert first.status_code == 200, first.get_json()
        assert first.get_json()["results"][0]["name"] == "sample/vector-db"
        assert first.get_json()["results"][0]["license"] == "MIT"
        repeated = client.post("/api/github/search", json={"query": "VECTOR DATABASE"})
        assert repeated.status_code == 200
        assert repeated.get_json()["cached"] is True
        assert len(calls) == 1, calls
        assert client.post("/api/github/search", json={"query": ""}).status_code == 400
    print("✅ unauthenticated GitHub repository search + 5-minute cache passed")


if __name__ == "__main__":
    main()
