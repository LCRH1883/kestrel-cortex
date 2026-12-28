#!/usr/bin/env bash
# Build the self-contained Linux desktop app in Docker. Works from macOS or Linux; the Mac's own staged
# resources are not touched. The packages land in dist/linux/<arch>/.
#
# Usage:
#   scripts/build-linux-desktop.sh [arm64|amd64] [deb|appimage|deb,appimage]
# The other processor type is emulated by Docker and takes much longer. CARGO_BUILD_JOBS limits the processors used.
# Set TAURI_UPDATER_PUBKEY to the public publisher key; without it the app cannot check signed update files.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
case "$(uname -m)" in arm64|aarch64) HOST_ARCH=arm64 ;; *) HOST_ARCH=amd64 ;; esac
ARCH="${1:-$HOST_ARCH}"
BUNDLES="${2:-deb}"
case "$ARCH" in arm64|amd64) ;; *) echo "Unknown processor type: $ARCH" >&2; exit 2 ;; esac

case ",$BUNDLES," in *,deb,*|*,appimage,*) ;; *) echo "Unknown package type: $BUNDLES" >&2; exit 2 ;; esac

IMAGE="cortex-desktop-linux:$ARCH"
OUT="$ROOT/dist/linux/$ARCH"
mkdir -p "$OUT"
# Refresh the local cache age even for builds whose containers disappear before the daily check.
mark_build() {
  if [[ $(uname -s) == Darwin ]]; then
    local dir="$HOME/Library/Application Support/Cortex Case Updater/cache-age"
    mkdir -p "$dir" && touch "$dir/linux-$ARCH"
  fi
}
mark_build

echo "==> Preparing the Linux toolchain ($ARCH)..."
docker build --platform "linux/$ARCH" -t "$IMAGE" -f "$ROOT/build/legal/Dockerfile.desktop-linux" "$ROOT/build/legal"

# Only files Git knows or would add: never local data, secrets or resources staged for macOS.
SOURCE="$(mktemp -t cortex-linux-source.XXXXXX)"
trap 'rm -f "$SOURCE"; mark_build' EXIT
(cd "$ROOT" && git -c core.fsmonitor=false ls-files -z --cached --others --exclude-standard \
  | COPYFILE_DISABLE=1 tar --null -T - -cf "$SOURCE")

docker run --rm --platform "linux/$ARCH" \
  -v "$SOURCE:/source.tar:ro" -v "$OUT:/out" \
  -v "cortex-desktop-linux-$ARCH:/cache" \
  -e CARGO_HOME=/cache/cargo -e CARGO_TARGET_DIR=/cache/target -e UV_CACHE_DIR=/cache/uv -e UV_LINK_MODE=copy \
  -e npm_config_cache=/cache/npm -e XDG_CACHE_HOME=/cache/xdg -e CARGO_BUILD_JOBS -e TAURI_UPDATER_PUBKEY \
  -e BUNDLES="$BUNDLES" -e APPIMAGE_EXTRACT_AND_RUN=1 \
  -e "GIT_COMMIT=$(git -c core.fsmonitor=false -C "$ROOT" rev-parse --short=12 HEAD)" \
  "$IMAGE" bash -euo pipefail -c '
    export PATH="/usr/local/cargo/bin:$PATH"
    mkdir /src && tar -xf /source.tar -C /src && cd /src
    # Always compile the app itself again: a file edited during an earlier build looks older than its result.
    find apps/legal/desktop/src-tauri -type f -exec touch {} +
    npm ci --no-fund --no-audit
    npm --prefix apps/legal/desktop ci --no-fund --no-audit
    scripts/stage-desktop-resources.sh
    rm -rf /cache/target/release/bundle
    tauri() { npm --prefix apps/legal/desktop run tauri -- "$@"; }
    case ",$BUNDLES," in *,deb,*) first="--bundles=deb" ;; *) first=--no-bundle ;; esac
    tauri build "$first" --config "{\"bundle\":{\"createUpdaterArtifacts\":false}}" -- --locked
    case ",$BUNDLES," in *,appimage,*)
      # The window only; the next script adds the database, Python and tools unchanged.
      window() {
        tauri bundle --bundles appimage --config "{\"bundle\":{\"createUpdaterArtifacts\":false,\"resources\":null}}"
      }
      # Docker on a Mac cannot start an emulated AppImage while its three-byte AppImage mark is there, and the packing
      # tools Tauri downloads are AppImages themselves. Take the mark off those copies and try once more.
      window || {
        for tool in /cache/xdg/tauri/*/*.AppImage; do
          head -c 3 /dev/zero | dd of="$tool" bs=1 seek=8 conv=notrunc status=none
        done
        window
      }
      scripts/pack-linux-appimage.sh /cache/target/release/bundle/appimage apps/legal/desktop/src-tauri/resources
    esac
    find /cache/target/release/bundle -maxdepth 2 -type f \( -name "*.deb" -o -name "*.AppImage" \) \
      -exec cp -v {} /out/ \;
  '
echo "==> Built:"
ls -lh "$OUT"
