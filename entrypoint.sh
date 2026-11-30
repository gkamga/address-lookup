#!/bin/sh
# Start the virtual display, then hand off to the requested command.
Xvfb :99 -screen 0 1366x900x24 -nolisten tcp &
export DISPLAY=:99
exec "$@"
