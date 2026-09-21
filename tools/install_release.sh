#!/usr/bin/env bash
set -euo pipefail

if [ $# -ne 1 ]; then
  echo "Usage: $0 /path/to/hnet2mqtt-vX.Y.Z.tar.gz" >&2
  exit 2
fi

ARCHIVE="$(readlink -f "$1")"
[ -f "$ARCHIVE" ] || { echo "Archive not found: $ARCHIVE" >&2; exit 2; }

SERVICE="${HNET_SERVICE:-hnet2mqtt.service}"
UNIT="${HNET_UNIT:-/etc/systemd/system/hnet2mqtt.service}"
INSTALL_ROOT="${HNET_INSTALL_ROOT:-$HOME}"
BACKUP_ROOT="${HNET_BACKUP_ROOT:-$HOME/hnet2mqtt_backups}"

SUDO=""
if [ "$(id -u)" -ne 0 ]; then
  command -v sudo >/dev/null 2>&1 || { echo "sudo is required" >&2; exit 2; }
  SUDO="sudo"
fi

[ -f "$UNIT" ] || { echo "Systemd unit not found: $UNIT" >&2; exit 2; }

CURRENT="${HNET_CURRENT:-}"
if [ -z "$CURRENT" ]; then
  CURRENT="$(sed -n 's/^WorkingDirectory=//p' "$UNIT" | tail -1)"
  case "$CURRENT" in
    %h/*) CURRENT="$HOME/${CURRENT#%h/}" ;;
  esac
fi
[ -n "$CURRENT" ] || { echo "Could not determine current install directory from $UNIT" >&2; exit 2; }
[ -d "$CURRENT" ] || { echo "Current install directory not found: $CURRENT" >&2; exit 2; }
[ -f "$CURRENT/config.yml" ] || { echo "Current config not found: $CURRENT/config.yml" >&2; exit 2; }

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

tar -xzf "$ARCHIVE" -C "$TMP"
SRC="$(find "$TMP" -mindepth 1 -maxdepth 1 -type d | head -1)"
[ -n "$SRC" ] && [ -f "$SRC/hnet2mqtt.py" ] || { echo "Invalid hnet2mqtt archive" >&2; exit 2; }

VERSION="$(sed -n 's/^VERSION = "\([^"]*\)"/\1/p' "$SRC/hnet2mqtt.py" | head -1)"
[ -n "$VERSION" ] || { echo "Could not determine release version" >&2; exit 2; }
TARGET="${HNET_TARGET:-$INSTALL_ROOT/hnet2mqtt_v$(printf '%s' "$VERSION" | tr '.' '_')}"

if [ -e "$TARGET" ]; then
  echo "Target already exists: $TARGET" >&2
  echo "Move/remove it first, or set HNET_TARGET to a new directory." >&2
  exit 2
fi

STAMP="$(date +%Y%m%d_%H%M%S)"
BACKUP="$BACKUP_ROOT/v$(printf '%s' "$VERSION" | tr '.' '_')_${STAMP}"
mkdir -p "$BACKUP" "$TARGET"

cp -a "$UNIT" "$BACKUP/hnet2mqtt.service.previous"
cp -a "$CURRENT/config.yml" "$BACKUP/config.yml.previous"
for f in hnet2mqtt_energy.json hnet2mqtt_candidate_energy.json hnet2mqtt_native_output.json hnet2mqtt_controller_profile.json; do
  [ ! -f "$CURRENT/$f" ] || cp -a "$CURRENT/$f" "$BACKUP/$f.previous"
done

cp -a "$SRC"/. "$TARGET"/
cp -a "$CURRENT/config.yml" "$TARGET/config.yml"
mkdir -p "$TARGET/captures"

python3 -m venv "$TARGET/.venv"
"$TARGET/.venv/bin/python" -m pip install -r "$TARGET/requirements.txt"
"$TARGET/.venv/bin/python" "$TARGET/selftest.py"

NEW_UNIT="$BACKUP/hnet2mqtt.service.new"
python3 - "$UNIT" "$NEW_UNIT" "$CURRENT" "$TARGET" <<'PY'
from pathlib import Path
import sys
src, dst, current, target = sys.argv[1:5]
text = Path(src).read_text()
if current not in text:
    raise SystemExit(f"Current path {current!r} not found in systemd unit")
Path(dst).write_text(text.replace(current, target))
PY

# Stop only after the new tree and its offline tests are ready.
$SUDO systemctl stop "$SERVICE"

# Take a consistent cut of mutable state after stop.
for f in hnet2mqtt_energy.json hnet2mqtt_candidate_energy.json hnet2mqtt_native_output.json hnet2mqtt_controller_profile.json; do
  [ ! -f "$CURRENT/$f" ] || cp -a "$CURRENT/$f" "$TARGET/$f"
done

MANIFEST="$TARGET/mqtt_discovery_manifest_v${VERSION}.json"
if [ -f "$TARGET/mqtt_gc.py" ] && [ -f "$MANIFEST" ]; then
  if ! "$TARGET/.venv/bin/python" "$TARGET/mqtt_gc.py" -c "$TARGET/config.yml" --apply --backup-dir "$BACKUP"; then
    echo "MQTT cleanup failed; restarting previous release." >&2
    $SUDO systemctl start "$SERVICE" || true
    exit 1
  fi
fi

$SUDO install -m 0644 "$NEW_UNIT" "$UNIT"
$SUDO systemctl daemon-reload
if ! $SUDO systemctl start "$SERVICE"; then
  echo "New release failed to start; restoring previous unit." >&2
  $SUDO install -m 0644 "$BACKUP/hnet2mqtt.service.previous" "$UNIT"
  $SUDO systemctl daemon-reload
  $SUDO systemctl start "$SERVICE" || true
  exit 1
fi
sleep 3
if ! $SUDO systemctl is-active --quiet "$SERVICE"; then
  echo "New release is not active; restoring previous unit." >&2
  $SUDO systemctl stop "$SERVICE" || true
  $SUDO install -m 0644 "$BACKUP/hnet2mqtt.service.previous" "$UNIT"
  $SUDO systemctl daemon-reload
  $SUDO systemctl start "$SERVICE" || true
  exit 1
fi

echo
echo "hnet2mqtt v$VERSION installed and active."
echo "Previous: $CURRENT"
echo "Target:   $TARGET"
echo "Backup:   $BACKUP"
echo
echo "Recent service log:"
$SUDO journalctl -u "$SERVICE" -n 40 --no-pager || true
