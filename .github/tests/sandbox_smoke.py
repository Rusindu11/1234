"""Exercise the real CPU model in the disposable CI stack, never an external URL."""

import json
import os
import subprocess
import time
import uuid
from urllib.request import ProxyHandler, Request, build_opener

if os.getenv("GITHUB_ACTIONS") != "true":
    raise SystemExit("Run only on the disposable GitHub Actions runner.")

containers = subprocess.check_output(
    ["docker", "ps", "-q", "--filter", "label=com.docker.compose.project=rsai-sandbox"],
    text=True,
).split()
assert containers, "No sandbox services running"
# Inspect port bindings only; never write container environment/secrets to CI logs.
published = []
for container in containers:
    ports = subprocess.check_output(
        ["docker", "inspect", "-f", "{{json .NetworkSettings.Ports}}", container],
        text=True,
    )
    for port, bindings in json.loads(ports).items():
        for bind in bindings or []:
            published.append((port, bind["HostIp"], bind["HostPort"]))
assert published == [("3000/tcp", "127.0.0.1", "3000")], published

client = build_opener(ProxyHandler({}))
headers = {"X-RS-Client": "android", "Content-Type": "application/json"}


def api(path, body=None, **extra):
    req = Request(
        "http://127.0.0.1:3000/api/" + path,
        headers=headers | extra,
        data=json.dumps(body).encode() if body is not None else None,
    )
    with client.open(req, timeout=10) as res:
        return json.load(res)


catalog = api("catalog")
assert [m["id"] for m in catalog["models"] if m["configured"]] == ["local"]
assert not catalog["billing_available"] and catalog["billing_mode"] == "sandbox"
assert not catalog["google_client_id"], "Base .env leaked into the sandbox"
headers["Authorization"] = "Bearer " + api("auth/guest", {})["token"]
before = api("me")["balance"]
job = api(
    "jobs",
    {"tool": "chat", "model_id": "local", "prompt": "Say hello in one sentence."},
    **{"Idempotency-Key": uuid.uuid4().hex},
)
deadline = time.monotonic() + 125
while job["status"] in ("queued", "running") and time.monotonic() < deadline:
    time.sleep(0.5)
    job = api("jobs/" + job["id"])
assert job["status"] == "succeeded", job["error"] or job["status"]
messages = api("threads/" + job["thread_id"])["messages"]
assert messages[-1]["role"] == "assistant" and messages[-1]["content"].strip()
assert api("me")["balance"] == before - job["quote"]
api("me/delete", {"confirmation": "DELETE MY WORKSPACE"})
print(
    "PASS: one forwarded port, isolated configuration, real guest reply via worker, correct settlement."
)
