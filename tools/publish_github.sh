#!/usr/bin/env bash
set -euo pipefail

REPO_NAME="${1:-hnet2mqtt}"
VISIBILITY="${2:-public}"
case "$VISIBILITY" in
  public|private|internal) ;;
  *) echo "Visibility must be public, private or internal." >&2; exit 2 ;;
esac

ROOT="$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
cd "$ROOT"

command -v git >/dev/null 2>&1 || { echo "git is required" >&2; exit 2; }
command -v gh >/dev/null 2>&1 || { echo "GitHub CLI (gh) is required" >&2; exit 2; }
gh auth status >/dev/null

if ! git config user.name >/dev/null || ! git config user.email >/dev/null; then
  echo "Configure git user.name and user.email before publishing." >&2
  exit 2
fi

if [ ! -d .git ]; then
  git init -b main
fi

# Avoid publishing accidental local/runtime data even if copied into the tree.
for forbidden in config.yml hnet2mqtt_energy.json hnet2mqtt_candidate_energy.json hnet2mqtt_native_output.json hnet2mqtt_controller_profile.json; do
  if [ -e "$forbidden" ]; then
    echo "Refusing to publish while local runtime file exists in repo root: $forbidden" >&2
    exit 2
  fi
done
if [ -d firmware ]; then
  echo "Refusing to publish: firmware/ must remain outside this repository." >&2
  exit 2
fi

VERSION="$(sed -n 's/^VERSION = "\([^"]*\)"/\1/p' hnet2mqtt.py | head -1)"
[ -n "$VERSION" ] || { echo "Could not determine VERSION" >&2; exit 2; }
TAG="v$VERSION"

if [ ! -f LICENSE ] && [ ! -f LICENSE.md ]; then
  echo "WARNING: no LICENSE file is present. The repository can be published,"
  echo "         but no open-source licence has been granted yet."
fi

git add -A
if ! git diff --cached --quiet; then
  git commit -m "Initial public release $TAG"
fi

# Ensure the default branch is main for a new repository.
CURRENT_BRANCH="$(git branch --show-current)"
if [ -z "$CURRENT_BRANCH" ]; then
  git checkout -b main
elif [ "$CURRENT_BRANCH" != "main" ] && [ "$(git rev-list --count HEAD)" -eq 1 ]; then
  git branch -M main
fi

if ! git rev-parse "$TAG" >/dev/null 2>&1; then
  git tag -a "$TAG" -m "hnet2mqtt $TAG"
fi

OWNER="${GITHUB_OWNER:-$(gh api user --jq .login)}"
if ! git remote get-url origin >/dev/null 2>&1; then
  if gh repo view "$OWNER/$REPO_NAME" >/dev/null 2>&1; then
    git remote add origin "https://github.com/$OWNER/$REPO_NAME.git"
  else
    case "$VISIBILITY" in
      public) FLAG=--public ;;
      private) FLAG=--private ;;
      internal) FLAG=--internal ;;
    esac
    gh repo create "$OWNER/$REPO_NAME" "$FLAG" \
      --description "External Hisense/Hitachi H-NET decoder to MQTT/Home Assistant" \
      --source=. --remote=origin
  fi
fi

git push -u origin main
git push origin "$TAG"

./tools/build_release.sh "$TAG"
ARCHIVE="dist/hnet2mqtt-${TAG}.tar.gz"
CHECKSUM="${ARCHIVE}.sha256"
NOTES="Documentation/Releases/RELEASE_NOTES_${TAG}.md"

if gh release view "$TAG" --repo "$OWNER/$REPO_NAME" >/dev/null 2>&1; then
  echo "GitHub release $TAG already exists; uploading assets only if missing is left manual."
else
  if [ -f "$NOTES" ]; then
    gh release create "$TAG" "$ARCHIVE" "$CHECKSUM" \
      --repo "$OWNER/$REPO_NAME" --title "hnet2mqtt $TAG" --notes-file "$NOTES"
  else
    gh release create "$TAG" "$ARCHIVE" "$CHECKSUM" \
      --repo "$OWNER/$REPO_NAME" --title "hnet2mqtt $TAG" --generate-notes
  fi
fi

echo
echo "Published: https://github.com/$OWNER/$REPO_NAME"
echo "Release:   https://github.com/$OWNER/$REPO_NAME/releases/tag/$TAG"
