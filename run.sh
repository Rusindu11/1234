#!/usr/bin/env bash
# AladdinAI launcher — starts the auto-training risk platform
set -euo pipefail
cd "$(dirname "$0")"
PORT="${PORT:-8000}"
exec .venv/bin/uvicorn app.main:app --host 0.0.0.0 --port "${PORT}"
