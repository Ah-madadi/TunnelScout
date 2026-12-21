#!/usr/bin/env bash
set -euo pipefail

ARCH="${1:-x64}"
VERSION="${2:-2.0.0}"
BUNDLE_DIR="dist/TunnelScout"
OUT_APPIMAGE="TunnelScout-linux-${ARCH}.AppImage"
APPDIR="build/AppDir"

rm -rf "$APPDIR"
mkdir -p "$APPDIR/usr/bin" "$APPDIR/usr/share/applications" "$APPDIR/usr/share/icons/hicolor/256x256/apps"
cp -a "$BUNDLE_DIR"/* "$APPDIR/usr/bin/"
cp assets/icons/tunnelscout.png "$APPDIR/tunnelscout.png"
cp assets/icons/tunnelscout.png "$APPDIR/usr/share/icons/hicolor/256x256/apps/tunnelscout.png"
cp packaging/linux/tunnelscout.desktop "$APPDIR/tunnelscout.desktop"
cp packaging/linux/tunnelscout.desktop "$APPDIR/usr/share/applications/tunnelscout.desktop"

cat > "$APPDIR/AppRun" <<'APPRUN'
#!/usr/bin/env bash
HERE="$(dirname "$(readlink -f "$0")")"
exec "$HERE/usr/bin/TunnelScout" "$@"
APPRUN
chmod +x "$APPDIR/AppRun"

if command -v appimagetool >/dev/null 2>&1; then
  ARCH_VAL="$( [ "$ARCH" = "arm64" ] && echo "aarch64" || echo "x86_64" )"
  ARCH="$ARCH_VAL" appimagetool --comp xz --no-appstream "$APPDIR" "$OUT_APPIMAGE"
else
  echo "appimagetool not found; please install appimagetool to build $OUT_APPIMAGE" >&2
  exit 1
fi
