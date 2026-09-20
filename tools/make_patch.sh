#!/usr/bin/env bash
set -euo pipefail

if [ $# -lt 1 ] || [ $# -gt 3 ]; then
  echo "Usage: $0 BASE_REF [TARGET_REF] [OUTPUT.patch]" >&2
  exit 2
fi

BASE="$1"
TARGET="${2:-HEAD}"
ROOT="$(git rev-parse --show-toplevel 2>/dev/null || true)"
if [ -z "$ROOT" ]; then
  echo "Run this script inside a Git checkout." >&2
  exit 2
fi
cd "$ROOT"

git rev-parse --verify "$BASE^{commit}" >/dev/null
git rev-parse --verify "$TARGET^{commit}" >/dev/null

mkdir -p dist
SAFE_BASE="$(printf '%s' "$BASE" | tr '/:' '__')"
SAFE_TARGET="$(printf '%s' "$TARGET" | tr '/:' '__')"
OUT="${3:-dist/PATCH_${SAFE_BASE}_to_${SAFE_TARGET}.patch}"

git diff --binary --full-index "$BASE" "$TARGET" -- . > "$OUT"
if [ ! -s "$OUT" ]; then
  rm -f "$OUT"
  echo "No differences between $BASE and $TARGET" >&2
  exit 1
fi

echo "Created: $OUT"
wc -l "$OUT"
