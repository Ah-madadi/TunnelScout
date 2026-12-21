#!/usr/bin/env bash
set -euo pipefail

ARCH="${1:-x64}"
VERSION="${2:-2.0.1}"
DEB_ARCH="$( [ "$ARCH" = "arm64" ] && echo "arm64" || echo "amd64" )"
BUNDLE_DIR="dist/TunnelScout"
STAGE="build/deb_stage"
OUT_DEB="TunnelScout-linux-${ARCH}.deb"

rm -rf "$STAGE"
mkdir -p "$STAGE/DEBIAN" "$STAGE/opt/tunnelscout" "$STAGE/usr/bin" \
         "$STAGE/usr/share/applications" "$STAGE/usr/share/icons/hicolor/256x256/apps"

cp -a "$BUNDLE_DIR"/* "$STAGE/opt/tunnelscout/"
ln -sf /opt/tunnelscout/TunnelScout "$STAGE/usr/bin/tunnelscout"
cp assets/icons/tunnelscout.png "$STAGE/usr/share/icons/hicolor/256x256/apps/tunnelscout.png"
cp packaging/linux/tunnelscout.desktop "$STAGE/usr/share/applications/tunnelscout.desktop"

cat > "$STAGE/DEBIAN/control" <<CONTROL
Package: tunnelscout
Version: ${VERSION}
Section: net
Priority: optional
Architecture: ${DEB_ARCH}
Maintainer: Amir Hossein Madadi <https://github.com/Ah-madadi/TunnelScout>
Depends: libc6, libgl1, libegl1, libx11-xcb1, libxkbcommon0, libxkbcommon-x11-0, libxcb-cursor0, libxcb-icccm4, libxcb-image0, libxcb-keysyms1, libxcb-randr0, libxcb-render-util0, libxcb-shape0, libxcb-xfixes0, libxcb-xinerama0, libxcb-xkb1, libdbus-1-3, libfontconfig1
Description: TunnelScout — Windscribe route, protocol, and HTTPS throughput scout
 Cross-platform PySide6 desktop app that tests Windscribe servers, protocols,
 ports, and real HTTPS throughput to rank reliable VPN routes.
CONTROL

dpkg-deb -Zxz -z9 --build --root-owner-group "$STAGE" "$OUT_DEB"
