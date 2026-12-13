#!/usr/bin/env bash
# Build the standalone macOS Cortex Case .app and .dmg without Finder AppleScript.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DESKTOP_DIR="$ROOT/apps/legal/desktop"
TAURI_DIR="$DESKTOP_DIR/src-tauri"

if [ -d "/opt/homebrew/opt/rustup/bin" ]; then
  export PATH="/opt/homebrew/opt/rustup/bin:$HOME/.cargo/bin:$PATH"
fi

if [ "${1:-}" = "--stage" ] || [ ! -d "$TAURI_DIR/resources/backend" ] || [ ! -d "$TAURI_DIR/resources/postgres" ] || [ ! -d "$TAURI_DIR/resources/tools" ]; then
  "$ROOT/scripts/stage-desktop-resources.sh"
fi

echo "==> Building Cortex Case.app via Tauri..."
TAURI_ARGS=(--bundles app)
if [ -z "${TAURI_SIGNING_PRIVATE_KEY:-}" ]; then
  TAURI_ARGS+=(--config '{"bundle":{"createUpdaterArtifacts":false}}')
fi
npm --prefix "$DESKTOP_DIR" run tauri -- build "${TAURI_ARGS[@]}"

VERSION="$(python3 -c "import json; print(json.load(open('$TAURI_DIR/tauri.conf.json'))['version'])")"
ARCH="$(uname -m)"
if [ "$ARCH" = "arm64" ]; then
  ARCH="aarch64"
fi

APP_PATH="$TAURI_DIR/target/release/bundle/macos/Cortex Case.app"
DMG_DIR="$TAURI_DIR/target/release/bundle/dmg"
DMG_PATH="$DMG_DIR/Cortex Case_${VERSION}_${ARCH}.dmg"
mkdir -p "$DMG_DIR"

STAGE_DIR="$(mktemp -d /tmp/cortex-dmg-stage-XXXXXX)"
trap 'rm -rf "$STAGE_DIR"' EXIT

cp -R "$APP_PATH" "$STAGE_DIR/"
ln -s /Applications "$STAGE_DIR/Applications"

echo "==> Packaging $DMG_PATH ..."
rm -f "$DMG_PATH"
hdiutil create \
  -volname "Cortex Case" \
  -srcfolder "$STAGE_DIR" \
  -ov \
  -format UDZO \
  "$DMG_PATH"

echo "==> Built standalone macOS artifacts:"
echo "    App: $APP_PATH"
echo "    DMG: $DMG_PATH ($(du -sh "$DMG_PATH" | cut -f1))"
