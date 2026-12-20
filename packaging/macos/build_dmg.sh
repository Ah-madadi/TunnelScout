#!/usr/bin/env bash
set -euo pipefail

ARCH="${1:-arm64}"
OUT_DMG="TunnelScout-macos-${ARCH}.dmg"
STAGE="build/dmg_stage"

rm -rf "$STAGE" "$OUT_DMG"
mkdir -p "$STAGE"
cp -R "dist/TunnelScout.app" "$STAGE/TunnelScout.app"
ln -s /Applications "$STAGE/Applications"

hdiutil create -volname "TunnelScout" -srcfolder "$STAGE" -ov -format UDZO "$OUT_DMG"
