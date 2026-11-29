"""Explicit test double for CI without access to GPU/paid providers. Not in backend image."""

from fastapi import FastAPI

app = FastAPI()


@app.get("/v1/models")
def models():
    return {"data": [{"id": "smollm2"}]}


@app.post("/v1/chat/completions")
def completion(payload: dict):
    assert payload["model"] == "smollm2" and payload["messages"][-1]["role"] == "user"
    return {
        "choices": [
            {"message": {"content": "CI transport fixture: delivery verified."}}
        ],
        "usage": {"total_tokens": 10},
    }
