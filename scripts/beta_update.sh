#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

if [[ ! -f "plugin.json" || ! -d ".git" ]]; then
  echo "[gAIben] Error: must be run from the gAIben git repository root." >&2
  exit 1
fi

echo "[gAIben] 1/4 Pulling latest commits (fast-forward only)..."
LOCK_BEFORE=""
if [[ -f "pnpm-lock.yaml" ]]; then
  LOCK_BEFORE="$(sha256sum pnpm-lock.yaml | awk '{print $1}')"
fi

git pull --ff-only

LOCK_AFTER=""
if [[ -f "pnpm-lock.yaml" ]]; then
  LOCK_AFTER="$(sha256sum pnpm-lock.yaml | awk '{print $1}')"
fi

if [[ ! -d "node_modules" || "$LOCK_BEFORE" != "$LOCK_AFTER" ]]; then
  echo "[gAIben] 2/4 Dependencies changed — running pnpm install..."
  pnpm install
else
  echo "[gAIben] 2/4 Dependencies unchanged — skipping pnpm install."
fi

echo "[gAIben] 3/4 Building frontend and packaging release ZIP..."
./scripts/package_zip.sh

VERSION="$(python3 -c 'import json; print(json.load(open("package.json"))["version"])')"
ZIP_PATH="$ROOT_DIR/build/gAIben-v${VERSION}.zip"
PLUGINS_DIR="${HOME}/homebrew/plugins"
TARGET_DIR="${PLUGINS_DIR}/gAIben"

echo "[gAIben] 4/4 Installing into ${TARGET_DIR} and restarting Decky Loader..."
if [[ -w "$PLUGINS_DIR" ]]; then
  python3 -m zipfile -e "$ZIP_PATH" "$PLUGINS_DIR"
  chmod -R a+rX "$TARGET_DIR"
else
  sudo python3 -m zipfile -e "$ZIP_PATH" "$PLUGINS_DIR"
  sudo chmod -R a+rX "$TARGET_DIR"
fi

if command -v systemctl >/dev/null 2>&1; then
  sudo systemctl restart plugin_loader
fi

COMMIT_SHORT="$(git rev-parse --short HEAD)"
echo "[gAIben] Beta update complete! Installed v${VERSION} (${COMMIT_SHORT})."
