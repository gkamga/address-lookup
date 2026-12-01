# Sourced by the owner launchers. Recover a lock abandoned by a killed launcher.
LOOKUP_SESSION_LOCK="$LOOKUP_ROOT/data/app/session/start.lock"
if ! mkdir "$LOOKUP_SESSION_LOCK" 2>/dev/null; then
  LOOKUP_LOCK_PID="$(cat "$LOOKUP_SESSION_LOCK/owner.pid" 2>/dev/null || true)"
  if [[ "$LOOKUP_LOCK_PID" =~ ^[0-9]+$ ]] && kill -0 "$LOOKUP_LOCK_PID" 2>/dev/null && ps -p "$LOOKUP_LOCK_PID" -o command= | grep -Eq '(start|stop)\.sh'; then
    echo "Another start/stop is in progress." >&2; exit 1
  fi
  if [ ! -f "$LOOKUP_SESSION_LOCK/owner.pid" ]; then
    # Another launcher may be between mkdir and writing its PID.
    sleep 1
    LOOKUP_LOCK_PID="$(cat "$LOOKUP_SESSION_LOCK/owner.pid" 2>/dev/null || true)"
    if [[ "$LOOKUP_LOCK_PID" =~ ^[0-9]+$ ]] && kill -0 "$LOOKUP_LOCK_PID" 2>/dev/null; then
      echo "Another start/stop is in progress." >&2; exit 1
    fi
  fi
  rm -f "$LOOKUP_SESSION_LOCK/owner.pid"
  rmdir "$LOOKUP_SESSION_LOCK" 2>/dev/null || { echo "Cannot recover the application session lock." >&2; exit 1; }
  mkdir "$LOOKUP_SESSION_LOCK" || exit 1
fi
echo "$$" > "$LOOKUP_SESSION_LOCK/owner.pid"
trap 'rm -f "$LOOKUP_SESSION_LOCK/owner.pid"; rmdir "$LOOKUP_SESSION_LOCK" 2>/dev/null || true' EXIT
