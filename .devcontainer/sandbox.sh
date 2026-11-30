#!/usr/bin/env bash
# Run from postStartCommand, or retry manually inside the Codespace.
set -euo pipefail
umask 077
cd "$(dirname "${BASH_SOURCE[0]}")/.."
state="$PWD/.runtime/rsai-sandbox"
settings="$state/config.env"
model="$state/smollm2.gguf"
origin=''
if [[ ${CODESPACES:-false} == true ]]; then
  name=${CODESPACE_NAME:?Missing Codespace name}
  domain=${GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN:?Missing port forwarding domain}
  if [[ ! $name =~ ^[a-zA-Z0-9-]+$ || ! $domain =~ ^([a-zA-Z0-9-]+\.)+[a-zA-Z0-9-]+$ ]]; then
    echo 'Invalid Codespaces port forwarding address.' >&2; exit 1
  fi
  origin="https://${name}-3000.${domain}"
fi

# Never target a remote Docker host or inherit merchant, model or production DB
# credentials from Codespaces secrets, the project .env, or the caller's shell.
compose() {
  env -i HOME="$HOME" PATH="$PATH" DOCKER_HOST=unix:///var/run/docker.sock PUBLIC_ORIGIN="$origin" \
    docker compose --project-name rsai-sandbox --env-file "$settings" \
    -f compose.yaml -f .devcontainer/compose.sandbox.yaml "$@"
}
case "${1:-start}" in
  start) ;;
  status) compose ps --all; exit ;;
  logs) compose logs --tail=60; exit ;;
  *) echo 'Usage: bash .devcontainer/sandbox.sh [start|status|logs]' >&2; exit 2 ;;
esac
mkdir -p "$state"
exec 9>"$state/start.lock"
flock -w 900 9 || { echo 'Another sandbox startup is still running.' >&2; exit 1; }
[[ -f "$settings" ]] || python3 scripts/configure.py --output "$settings"

model_ok() {
  printf '%s  %s\n' '09781131218954baca8a189dfadb5c8999962cc214f0558005e80a6f4518fbbd' "$1" | sha256sum --check --status
}
fetch_model() (
  # Fixed revision, exact archive member, and a digest checked before publication.
  revision=dda84b1184a3b73781220405196a4021f9628213
  part=$(mktemp -d "$state/download.XXXXXXXX")
  trap 'rm -rf -- "$part"' EXIT
  echo 'Downloading the small CPU text model (about 100 MB) ...'
  curl -fsSL --proto '=https' --connect-timeout 15 --max-time 240 --retry 2 \
    "https://codeload.github.com/getabhishekified/SmolLM2-135M/tar.gz/$revision" -o "$part/source.tgz"
  tar -xzOf "$part/source.tgz" "SmolLM2-135M-$revision/SmolLM2-135M-Instruct.Q4_K_S.gguf" >"$part/model"
  model_ok "$part/model" || { echo 'Model checksum mismatch; refusing to start.' >&2; exit 1; }
  chmod 644 "$part/model"  # Public weights only. The settings file remains 0600.
  mv -f "$part/model" "$model"
)
if [[ ! -f "$model" ]] || ! model_ok "$model"; then fetch_model; fi

echo 'Starting RS AI: web, API, worker, database, cache and local inference ...'
compose up -d --build --wait --wait-timeout 240
# On resume, do not mistake a stale catalog entry for a newly reachable model.
compose exec -T worker python -c 'from rsai.worker import health; health()'
python3 - <<'PY'
import json
from urllib.request import build_opener, ProxyHandler

local = build_opener(ProxyHandler({}))
def get(path):
    with local.open('http://127.0.0.1:3000/api/' + path, timeout=8) as response:
        return json.load(response)

if get('health') != {'status': 'online', 'database': 'online'}:
    raise SystemExit('The web address did not reach a healthy API and database.')
catalog = get('catalog')
if not any(m['id'] == 'local' and m['configured'] and m['health'] == 'online' for m in catalog['models']):
    raise SystemExit('Local inference is not ready. Run: bash .devcontainer/sandbox.sh logs')
PY
printf '\nRS AI is ready inside the sandbox. Open Ports > 3000 (RS AI) > Open in Browser.\n'
if [[ -n "$origin" ]]; then printf 'Your forwarded web address: %s\n' "$origin"; fi
