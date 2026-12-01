#!/bin/bash
set -euo pipefail
LOOKUP_ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$LOOKUP_ROOT"
export LOOKUP_AUTH_MODE="$(cat data/app/session/mode 2>/dev/null || echo local)"
export LOOKUP_WEB_PORT="$(cat data/app/session/port 2>/dev/null || echo 8080)"
mkdir -p data/app/session
source "$LOOKUP_ROOT/scripts/session-lock.sh"
if docker info >/dev/null 2>&1; then
  docker compose exec -T lookup python -m lookup.control drain 2>/dev/null || true
  docker compose --profile share down --timeout 180
fi
LOOKUP_AWAKE_PID="$(cat data/app/session/awake.pid 2>/dev/null || true)"
if [[ "$LOOKUP_AWAKE_PID" =~ ^[0-9]+$ ]] && ps -p "$LOOKUP_AWAKE_PID" -o command= 2>/dev/null | grep -Fq "$LOOKUP_ROOT/scripts/awake.sh"; then
  kill -TERM "$LOOKUP_AWAKE_PID" 2>/dev/null || true
fi
# Recover a PID file left by an abruptly terminated guard. Never signal a reused PID.
if [ -n "$LOOKUP_AWAKE_PID" ] && ! ps -p "$LOOKUP_AWAKE_PID" -o command= 2>/dev/null | grep -Fq "$LOOKUP_ROOT/scripts/awake.sh"; then
  rm -f data/app/session/awake.pid
fi
echo "Application stopped. SQLite, uploads, and results remain in data/app/."
