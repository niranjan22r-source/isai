#!/usr/bin/env bash
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd "$SCRIPT_DIR/../.." && pwd)"
VENV_PY="$PROJECT_DIR/../.isai/bin/python"
DIST_DIR="$PROJECT_DIR/dist"
PKG_ROOT="$PROJECT_DIR/build/deb/root"
OUT_DIR="$DIST_DIR/packages"
VERSION="$($VENV_PY -c "from core import __version__; print(__version__)")"
ARCH="$(dpkg --print-architecture)"
PKG_NAME="isai_${VERSION}_${ARCH}.deb"

cd "$PROJECT_DIR"
if [[ ! -d "$DIST_DIR/isai" ]]; then
  echo "Missing $DIST_DIR/isai. Build PyInstaller first." >&2
  exit 1
fi
rm -rf "$PKG_ROOT"
mkdir -p "$PKG_ROOT/opt/isai" "$PKG_ROOT/usr/bin" "$PKG_ROOT/usr/share/applications" "$PKG_ROOT/usr/share/icons/hicolor" "$PKG_ROOT/DEBIAN" "$OUT_DIR"
cp -a "$DIST_DIR/isai/." "$PKG_ROOT/opt/isai/"
ln -s /opt/isai/isai "$PKG_ROOT/usr/bin/isai"
install -m 0644 "$PROJECT_DIR/packaging/resources/isai.desktop" "$PKG_ROOT/usr/share/applications/isai.desktop"
# install icons
for size in 16 24 32 48 64 128 256 512; do
  src="$PROJECT_DIR/assets/icons/hicolor/${size}x${size}/apps/isai.png"
  if [[ -f "$src" ]]; then
    mkdir -p "$PKG_ROOT/usr/share/icons/hicolor/${size}x${size}/apps"
    install -m 0644 "$src" "$PKG_ROOT/usr/share/icons/hicolor/${size}x${size}/apps/isai.png"
  fi
done
# control
cat > "$PKG_ROOT/DEBIAN/control" <<CTRL
Package: isai
Version: ${VERSION}
Section: sound
Priority: optional
Architecture: ${ARCH}
Maintainer: ISAI Project <noreply@localhost>
Depends: libc6, libasound2, libdbus-1-3, libfontconfig1, libglib2.0-0, libxkbcommon0, libxcb-cursor0
Description: Lightweight atmospheric music player for Linux
 ISAI is a lightweight, Linux-native music player built with Python and PySide6.
 It includes library management, playlists, queue, embedded lyrics, and an equalizer.
CTRL
chmod 0755 "$PKG_ROOT/DEBIAN"
find "$PKG_ROOT/opt/isai" -type f -exec chmod 0644 {} \;
find "$PKG_ROOT/opt/isai" -type d -exec chmod 0755 {} \;
chmod 0755 "$PKG_ROOT/opt/isai/isai"
# any .so files
find "$PKG_ROOT/opt/isai" -type f -name '*.so*' -exec chmod 0755 {} \;
dpkg-deb --build -Zzstd -z1 --root-owner-group "$PKG_ROOT" "$OUT_DIR/$PKG_NAME"
echo "Deb package: $OUT_DIR/$PKG_NAME"
