#!/usr/bin/env bash
set -euo pipefail
HERE="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
cd "$HERE"
PIDFILE="hnet2mqtt_72h.pid"
if [ ! -f "$PIDFILE" ]; then
  echo "No $PIDFILE found"
  exit 0
fi
PID="$(cat "$PIDFILE")"
if kill -0 "$PID" 2>/dev/null; then
  kill -TERM "$PID"
  echo "TERM sent to PID $PID"
else
  echo "PID $PID is not running"
fi
rm -f "$PIDFILE"
