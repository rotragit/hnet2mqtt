#!/usr/bin/env bash
set -euo pipefail

HERE="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
cd "$HERE"

if [ ! -x .venv/bin/python ]; then
  echo "Missing .venv. Create it first: python3 -m venv .venv && .venv/bin/pip install -r requirements.txt" >&2
  exit 2
fi
if [ ! -f config.yml ]; then
  echo "Missing config.yml. Start with: cp config.example.yml config.yml" >&2
  exit 2
fi

mkdir -p logs captures
PIDFILE="hnet2mqtt_72h.pid"
if [ -f "$PIDFILE" ]; then
  OLD_PID="$(cat "$PIDFILE" 2>/dev/null || true)"
  if [ -n "$OLD_PID" ] && kill -0 "$OLD_PID" 2>/dev/null; then
    echo "Already running with PID $OLD_PID" >&2
    exit 1
  fi
  rm -f "$PIDFILE"
fi

STAMP="$(date +%Y%m%d_%H%M%S)"
LOG="logs/hnet2mqtt_72h_${STAMP}.log"
DURATION="${1:-72h}"

nohup timeout --signal=TERM --kill-after=15s "$DURATION" \
  .venv/bin/python hnet2mqtt.py \
    -c config.yml \
    --no-active-probe \
    --no-virtual-remote \
    --dry-run \
  > "$LOG" 2>&1 < /dev/null &
PID=$!
echo "$PID" > "$PIDFILE"

echo "Started safe capture run"
echo "  PID:     $PID"
echo "  duration:$DURATION"
echo "  log:     $HERE/$LOG"
echo "  capture: $HERE/captures/hnet_capture_YYYY-MM-DD.ndjson"
echo "  energy:  $HERE/hnet2mqtt_energy.json"
echo "Stop early with: ./stop_72h.sh"
