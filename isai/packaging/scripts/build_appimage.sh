#!/usr/bin/env bash
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd "$SCRIPT_DIR/../.." && pwd)"
VENV_PY="$PROJECT_DIR/../.isai/bin/python"
DIST_DIR="$PROJECT_DIR/dist"
APPDIR="$PROJECT_DIR/build/appimage/AppDir"
OUT_DIR="$DIST_DIR/packages"
TOOLS="$PROJECT_DIR/packaging/tools"
VERSION="$($VENV_PY -c "from core import __version__; print(__version__)")"
ARCH="$(uname -m)"
NAME="ISAI-${VERSION}-${ARCH}.AppImage"

cd "$PROJECT_DIR"
if [[ ! -d "$DIST_DIR/isai" ]]; then
  echo "Missing $DIST_DIR/isai. Build PyInstaller first." >&2
  exit 1
fi
APPTOOL="$TOOLS/appimagetool-x86_64.AppImage"
if [[ ! -f "$APPTOOL" ]]; then
  echo "Missing appimagetool at $APPTOOL" >&2
  exit 1
fi
rm -rf "$APPDIR"
mkdir -p "$APPDIR/usr/bin" "$APPDIR/usr/lib/isai" "$APPDIR/usr/share/applications" "$APPDIR/usr/share/icons/hicolor/256x256/apps" "$OUT_DIR"
# Copy PyInstaller onedir build
cp -a "$DIST_DIR/isai/." "$APPDIR/usr/lib/isai/"
# AppRun
cat > "$APPDIR/AppRun" <<'RUN'
#!/usr/bin/env bash
HERE="$(dirname "$(readlink -f "$0")")"
export LD_LIBRARY_PATH="$HERE/usr/lib/isai/_internal:$HERE/usr/lib/isai:${LD_LIBRARY_PATH:-}"
export QT_PLUGIN_PATH="$HERE/usr/lib/isai/_internal/PySide6/Qt/plugins${QT_PLUGIN_PATH:+:$QT_PLUGIN_PATH}"
export QT_QPA_PLATFORM_PLUGIN_PATH="$HERE/usr/lib/isai/_internal/PySide6/Qt/plugins/platforms"
exec "$HERE/usr/lib/isai/isai" "$@"
RUN
chmod +x "$APPDIR/AppRun"
# Desktop and icon
install -m 0644 "$PROJECT_DIR/packaging/resources/isai.desktop" "$APPDIR/usr/share/applications/isai.desktop"
cp "$APPDIR/usr/share/applications/isai.desktop" "$APPDIR/isai.desktop"
install -m 0644 "$PROJECT_DIR/assets/icons/hicolor/256x256/apps/isai.png" "$APPDIR/usr/share/icons/hicolor/256x256/apps/isai.png"
cp "$APPDIR/usr/share/icons/hicolor/256x256/apps/isai.png" "$APPDIR/isai.png"
# Build
export APPIMAGE_EXTRACT_AND_RUN=${APPIMAGE_EXTRACT_AND_RUN:-1}
"$APPTOOL" "$APPDIR" "$OUT_DIR/$NAME"
echo "AppImage: $OUT_DIR/$NAME"
