#!/bin/bash
# Explicit application session. No launchd service or login startup is installed.
set -euo pipefail
LOOKUP_ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$LOOKUP_ROOT"
LOOKUP_MODE=local
LOOKUP_FORCE_BUILD=0
for arg in "$@"; do
  case "$arg" in
    --share) LOOKUP_MODE=cloudflare ;;
    --build) LOOKUP_FORCE_BUILD=1 ;;
    *) echo "Usage: ./start.sh [--share] [--build]" >&2; exit 2 ;;
  esac
done
export LOOKUP_AUTH_MODE="$LOOKUP_MODE"
mkdir -p data/app/session
source "$LOOKUP_ROOT/scripts/session-lock.sh"
docker info >/dev/null 2>&1 || { echo "Open Docker Desktop, wait for it to be ready, then run ./start.sh again." >&2; exit 1; }
if docker compose ps --status running --services | grep -q '^lookup$'; then
  LOOKUP_EXISTING_MODE="$(cat data/app/session/mode 2>/dev/null || echo unknown)"
  if [ "$LOOKUP_EXISTING_MODE" != "$LOOKUP_MODE" ]; then
    echo "Stop the current session before changing sharing mode." >&2; exit 1
  fi
  LOOKUP_ACTIVE_PORT="$(cat data/app/session/port 2>/dev/null || echo 8080)"
  if [ -n "${LOOKUP_WEB_PORT:-}" ] && [ "$LOOKUP_WEB_PORT" != "$LOOKUP_ACTIVE_PORT" ]; then
    echo "Stop the current session before changing its port." >&2; exit 1
  fi
  export LOOKUP_WEB_PORT="$LOOKUP_ACTIVE_PORT"
fi
LOOKUP_BUILD_HASH="$(shasum -a 256 Dockerfile requirements.txt entrypoint.sh | shasum -a 256 | cut -d ' ' -f 1)"
if [ "$LOOKUP_FORCE_BUILD" = 1 ] || [ ! -f data/app/session/build.sha ] || [ "$(cat data/app/session/build.sha)" != "$LOOKUP_BUILD_HASH" ] || ! docker image inspect address-lookup:latest >/dev/null 2>&1; then
  docker compose build lookup
  echo "$LOOKUP_BUILD_HASH" > data/app/session/build.sha
fi
if [ "$LOOKUP_MODE" = cloudflare ]; then
  [ -s secrets/cloudflare-tunnel-token ] || { echo "Save the named tunnel's connector token in secrets/cloudflare-tunnel-token first. See docs/OPERATIONS.md." >&2; exit 1; }
  docker compose run --rm --no-deps -T lookup python -m lookup.control validate-share
fi
docker compose up -d --wait lookup
echo "$LOOKUP_MODE" > data/app/session/mode
docker compose port lookup 8000 | tail -1 | awk -F: '{print $NF}' > data/app/session/port
docker compose exec -T lookup python -m lookup.control open
docker compose up -d --wait worker
if [ "$LOOKUP_MODE" = cloudflare ]; then
  docker compose --profile share up -d tunnel
  LOOKUP_CONNECTED=0
  for ((attempt=0; attempt<30; attempt++)); do
    if docker compose exec -T lookup python -c "import urllib.request; urllib.request.urlopen('http://tunnel:20241/ready', timeout=2)" >/dev/null 2>&1; then LOOKUP_CONNECTED=1; break; fi
    sleep 1
  done
  [ "$LOOKUP_CONNECTED" = 1 ] || { echo "The local app is running, but the tunnel is not ready. Check: docker compose logs tunnel" >&2; exit 1; }
fi
if [ "$(uname -s)" = Darwin ] && command -v caffeinate >/dev/null; then
  LOOKUP_AWAKE_PID="$(cat data/app/session/awake.pid 2>/dev/null || true)"
  if ! [[ "$LOOKUP_AWAKE_PID" =~ ^[0-9]+$ ]] || ! ps -p "$LOOKUP_AWAKE_PID" -o command= 2>/dev/null | grep -Fq "$LOOKUP_ROOT/scripts/awake.sh"; then
    nohup "$LOOKUP_ROOT/scripts/awake.sh" "$LOOKUP_ROOT" >data/app/session/awake.log 2>&1 </dev/null &
  fi
fi
echo "Address Lookup is ready."
docker compose exec -T lookup python -m lookup.control url
echo "Logs: docker compose logs -f lookup worker"
echo "Stop: ./stop.sh (saves current work; allow up to three minutes)"
