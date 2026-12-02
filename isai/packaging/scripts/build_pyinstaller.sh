#!/usr/bin/env bash
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd "$SCRIPT_DIR/../.." && pwd)"
VENV_PY="$PROJECT_DIR/../.isai/bin/python"
DIST_DIR="$PROJECT_DIR/dist"
BUILD_DIR="$PROJECT_DIR/build/pyinstaller"
SPEC="$PROJECT_DIR/packaging/pyinstaller/isai.spec"

cd "$PROJECT_DIR"
# Build EQ DSP
"$VENV_PY" -c "from services.equalizer_dsp import get_lib; get_lib(); print('eq dsp ok')"
# Clean previous build
rm -rf "$DIST_DIR/isai" "$BUILD_DIR"
mkdir -p "$DIST_DIR" "$BUILD_DIR"
"$VENV_PY" -m PyInstaller --noconfirm --clean --distpath "$DIST_DIR" --workpath "$BUILD_DIR" "$SPEC"
echo "PyInstaller build: $DIST_DIR/isai"
