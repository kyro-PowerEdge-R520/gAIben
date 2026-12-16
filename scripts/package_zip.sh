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
python3 - "$OUT_DIR/stage" "$ZIP_PATH" <<'EOF'
import os, sys, zipfile

stage_root, zip_path = sys.argv[1], sys.argv[2]
with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
    for root, dirs, files in os.walk(stage_root):
        dirs.sort()
        for fname in sorted(files):
            full = os.path.join(root, fname)
            rel = os.path.relpath(full, stage_root)
            zf.write(full, rel)
EOF

rm -rf "$OUT_DIR/stage"
echo "[gAIben] Done! Release ZIP ready at: $ZIP_PATH"
