#!/usr/bin/env bash
set -euo pipefail

ARCH="${1:-arm64}"
LIPO_ARCH="$( [ "$ARCH" = "arm64" ] && echo "arm64" || echo "x86_64" )"
OUT_DMG="TunnelScout-macos-${ARCH}.dmg"
STAGE="build/dmg_stage"

rm -rf "$STAGE" "$OUT_DMG"
mkdir -p "$STAGE"
cp -R "dist/TunnelScout.app" "$STAGE/TunnelScout.app"

# Thin universal2 binaries (especially PySide6 Qt frameworks) to the target slice.
while IFS= read -r -d '' bin; do
  if [ -L "$bin" ]; then
    continue
  fi
  info="$(lipo -info "$bin" 2>/dev/null || true)"
  if echo "$info" | grep -q "Architectures in the fat file" && echo "$info" | grep -qw "$LIPO_ARCH"; then
    mode="$(stat -f '%Lp' "$bin")"
    if lipo -thin "$LIPO_ARCH" "$bin" -output "${bin}.thin" 2>/dev/null; then
      chmod "$mode" "${bin}.thin"
      mv "${bin}.thin" "$bin"
    else
      rm -f "${bin}.thin"
    fi
  fi
done < <(find "$STAGE/TunnelScout.app" -type f -print0)

# Ad-hoc re-sign after thinning (required on Apple Silicon so the bundle launches).
codesign --force --deep --sign - "$STAGE/TunnelScout.app"

# Verify the thinned app still boots cleanly.
"$STAGE/TunnelScout.app/Contents/MacOS/TunnelScout" --smoke-test </dev/null

ln -s /Applications "$STAGE/Applications"

# Retry hdiutil create to absorb transient macOS runner "Resource busy" flakes.
for attempt in 1 2 3 4; do
  if hdiutil create -volname "TunnelScout" -srcfolder "$STAGE" -ov -format ULMO "$OUT_DMG"; then
    break
  fi
  if [ "$attempt" -eq 4 ]; then
    echo "hdiutil create failed after ${attempt} attempts" >&2
    exit 1
  fi
  sleep_s=$((attempt * 5))
  echo "hdiutil create failed (attempt ${attempt}/4); retrying in ${sleep_s}s..." >&2
  rm -f "$OUT_DMG"
  sleep "$sleep_s"
done
