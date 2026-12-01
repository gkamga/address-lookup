#!/bin/bash
# Only lives for an explicitly started application session.
set -u
LOOKUP_ROOT="$1"
cd "$LOOKUP_ROOT" || exit 1
LOOKUP_AWAKE_FILE="$LOOKUP_ROOT/data/app/session/awake.pid"
echo "$$" > "$LOOKUP_AWAKE_FILE"
# macOS releases the assertion even if this guard is killed without its trap.
caffeinate -i -w "$$" &
LOOKUP_CAFFEINATE_PID=$!
cleanup() {
  kill "$LOOKUP_CAFFEINATE_PID" 2>/dev/null || true
  if [ "$(cat "$LOOKUP_AWAKE_FILE" 2>/dev/null)" = "$$" ]; then rm -f "$LOOKUP_AWAKE_FILE"; fi
}
trap cleanup EXIT
trap 'exit 0' TERM INT HUP
export LOOKUP_AUTH_MODE="$(cat data/app/session/mode 2>/dev/null || echo local)"
export LOOKUP_WEB_PORT="$(cat data/app/session/port 2>/dev/null || echo 8080)"
while docker compose ps --status running --services 2>/dev/null | grep -Eq '^(lookup|worker)$'; do sleep 5; done
