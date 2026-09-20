#!/usr/bin/env bash
set -euo pipefail

usage() {
  echo "Usage: $0 PATCH [--commit MESSAGE]" >&2
  exit 2
}

[ $# -ge 1 ] || usage
PATCH="$1"
shift
COMMIT_MSG=""
if [ $# -gt 0 ]; then
  [ "$1" = "--commit" ] || usage
  shift
  [ $# -eq 1 ] || usage
  COMMIT_MSG="$1"
fi

ROOT="$(git rev-parse --show-toplevel 2>/dev/null || true)"
if [ -z "$ROOT" ]; then
  echo "Run this script inside a Git checkout." >&2
  exit 2
fi
cd "$ROOT"

if [ ! -f "$PATCH" ]; then
  echo "Patch not found: $PATCH" >&2
  exit 2
fi
if [ -n "$(git status --porcelain)" ]; then
  echo "Working tree must be clean before applying a patch." >&2
  exit 2
fi

git apply --check "$PATCH"
git apply --index "$PATCH"

if ! python3 selftest.py; then
  echo "Self-test failed; reverting the patch." >&2
  git reset --hard HEAD
  exit 1
fi

python3 -m py_compile hnet2mqtt.py selftest.py

echo
echo "Patch applied and validated. Staged summary:"
git diff --cached --stat

if [ -n "$COMMIT_MSG" ]; then
  git commit -m "$COMMIT_MSG"
  echo "Committed as: $(git rev-parse --short HEAD)"
else
  echo "Review with: git diff --cached"
  echo "Commit when ready."
fi
