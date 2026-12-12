"""Replicate adapter tests use a mocked transport; no external request is made."""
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
        self.payload = json.dumps(payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self, _size: int = -1) -> bytes:
        return self.payload


def main() -> None:
    calls = []

    def fake_urlopen(req, timeout=0):
        calls.append((req, timeout))
        assert req.get_header("Authorization") == "Bearer test-token-not-real"
        assert timeout == 25
        if req.method == "POST":
            payload = json.loads(req.data)
            assert payload["input"] == {"prompt": "A tiny red kite", "aspect_ratio": "1:1"}
            return FakeResponse({"id": "pred-12345678", "status": "processing"})
        return FakeResponse({"id": "pred-12345678", "status": "succeeded",
                             "output": ["https://replicate.delivery/test-image.png"]})

    env = {
        "REPLICATE_API_TOKEN": "test-token-not-real",
        "REPLICATE_ENABLE_MEDIA": "true",
        "REPLICATE_IMAGE_MODEL": "test-owner/test-image-model",
        "REPLICATE_VIDEO_MODEL": "",
        "REPLICATE_IMAGE_INPUT_JSON": '{"prompt":"{{prompt}}","aspect_ratio":"1:1"}',
    }
    with patch.dict(os.environ, env, clear=False), \
         patch("app.urllib.request.urlopen", side_effect=fake_urlopen):
        client = webapp.app.test_client()
        created = client.post("/api/media/image", json={"prompt": "A tiny red kite"})
        assert created.status_code == 202, created.get_json()
        assert created.get_json()["id"] == "pred-12345678"
        assert calls[0][0].full_url.endswith("/v1/models/test-owner/test-image-model/predictions")
        status = client.get("/api/media/image/pred-12345678")
        assert status.status_code == 200, status.get_json()
        assert status.get_json()["output"] == ["https://replicate.delivery/test-image.png"]
        assert "test-token-not-real" not in created.get_data(as_text=True)
        # A missing video model is a clear configuration error, not a fake result.
        unavailable = client.post("/api/media/video", json={"prompt": "A short clip"})
        assert unavailable.status_code == 503, unavailable.get_json()
        invalid_id = client.get("/api/media/image/../../etc/passwd")
        assert invalid_id.status_code in {400, 404}
    print("✅ Replicate image create/poll flow passed with mocked HTTP; no network used")


if __name__ == "__main__":
    main()
