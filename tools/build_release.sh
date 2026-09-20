#!/usr/bin/env bash
set -euo pipefail

ROOT="$(git rev-parse --show-toplevel 2>/dev/null || true)"
if [ -z "$ROOT" ]; then
  echo "Run this script inside a Git checkout." >&2
  exit 2
fi
cd "$ROOT"

REF="${1:-HEAD}"
if ! git rev-parse --verify "$REF^{commit}" >/dev/null 2>&1; then
  echo "Unknown Git revision: $REF" >&2
  exit 2
fi

if [ "$REF" = "HEAD" ] && [ -n "$(git status --porcelain)" ]; then
  echo "Working tree is not clean; commit or stash changes before building." >&2
  exit 2
fi

if [ "$REF" = "HEAD" ]; then
  python3 selftest.py
fi

VERSION="$(git show "$REF:hnet2mqtt.py" | sed -n 's/^VERSION = "\([^"]*\)"/\1/p' | head -1)"
if [ -z "$VERSION" ]; then
  echo "Could not determine VERSION from hnet2mqtt.py at $REF" >&2
  exit 2
fi

mkdir -p dist
ARCHIVE="dist/hnet2mqtt-v${VERSION}.tar.gz"
CHECKSUM="${ARCHIVE}.sha256"
PREFIX="hnet2mqtt-v${VERSION}/"

git archive --format=tar --prefix="$PREFIX" "$REF" | gzip -9 > "$ARCHIVE"
sha256sum "$ARCHIVE" > "$CHECKSUM"

echo "Built: $ARCHIVE"
cat "$CHECKSUM"
