#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

VERSION="$(python3 -c 'import json; print(json.load(open("package.json"))["version"])')"
OUT_DIR="$ROOT_DIR/build"
STAGE_DIR="$OUT_DIR/stage/gAIben"
ZIP_PATH="$OUT_DIR/gAIben-v${VERSION}.zip"

echo "[gAIben] Building frontend with pnpm..."
pnpm run build

echo "[gAIben] Staging clean plugin files..."
rm -rf "$STAGE_DIR" "$ZIP_PATH"
mkdir -p "$STAGE_DIR"

cp "$ROOT_DIR/plugin.json" "$STAGE_DIR/"
cp "$ROOT_DIR/package.json" "$STAGE_DIR/"
cp "$ROOT_DIR/main.py" "$STAGE_DIR/"
cp "$ROOT_DIR/LICENSE" "$STAGE_DIR/"
cp -R "$ROOT_DIR/dist" "$STAGE_DIR/dist"
cp -R "$ROOT_DIR/py_modules" "$STAGE_DIR/py_modules"

# Strip any Python bytecode caches, model weights, or voice files if accidentally present
find "$STAGE_DIR" -name "__pycache__" -type d -exec rm -rf {} +
find "$STAGE_DIR" -name "*.pyc" -delete
find "$STAGE_DIR" -name "*.gguf" -delete
find "$STAGE_DIR" -name "*.onnx" -delete

echo "[gAIben] Creating release archive: $ZIP_PATH"
(
  cd "$OUT_DIR/stage"
  zip -rq "$ZIP_PATH" gAIben
)

rm -rf "$OUT_DIR/stage"
echo "[gAIben] Done! Release ZIP ready at: $ZIP_PATH"
