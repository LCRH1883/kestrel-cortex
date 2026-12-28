#!/usr/bin/env bash
# Build the self-contained Windows desktop app (64-bit Intel and AMD) and its installer in Docker. Works from macOS or
# Linux; no Windows computer or Microsoft SDK is needed, and the Mac's own staged resources are not touched.
#
#   dist/windows/runtime/   the staged app files (python, postgres, tools, backend, web-dist); READY marks a full copy
#   dist/windows/*.exe      the installer, not signed
#
# Usage:
#   scripts/build-windows-desktop.sh [--runtime-only]
# Set TAURI_UPDATER_PUBKEY to the publisher's PUBLIC key to let the app check signed update files.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
RUNTIME_ONLY=0
case "${1:-}" in "") ;; --runtime-only) RUNTIME_ONLY=1 ;; *) echo "Unknown option: $1" >&2; exit 2 ;; esac

IMAGE="cortex-desktop-windows:build"
OUT="$ROOT/dist/windows"
mkdir -p "$OUT"
# Refresh the local cache age even for builds whose containers disappear before the daily check.
mark_build() {
  if [[ $(uname -s) == Darwin ]]; then
    local dir="$HOME/Library/Application Support/Cortex Case Updater/cache-age"
    mkdir -p "$dir" && touch "$dir/windows"
  fi
}
mark_build

echo "==> Preparing the Windows toolchain..."
docker build -t "$IMAGE" -f "$ROOT/build/legal/Dockerfile.desktop-windows" "$ROOT/build/legal"

# Only files Git knows or would add: never local data, secrets or resources staged for macOS.
SOURCE="$(mktemp -t cortex-windows-source.XXXXXX)"
trap 'rm -f "$SOURCE"; mark_build' EXIT
(cd "$ROOT" && git -c core.fsmonitor=false ls-files -z --cached --others --exclude-standard \
  | COPYFILE_DISABLE=1 tar --null -T - -cf "$SOURCE")

docker run --rm --init --cpus "${CORTEX_BUILD_CPUS:-4}" \
  -v "$SOURCE:/source.tar:ro" -v "$OUT:/out" -v cortex-desktop-windows:/cache \
  -e CARGO_HOME=/cache/cargo -e CARGO_TARGET_DIR=/cache/target -e CARGO_BUILD_JOBS="${CORTEX_BUILD_CPUS:-4}" \
  -e UV_CACHE_DIR=/cache/uv -e UV_LINK_MODE=copy -e npm_config_cache=/cache/npm -e XDG_CACHE_HOME=/cache/xdg \
  -e RUNTIME_ONLY="$RUNTIME_ONLY" ${TAURI_UPDATER_PUBKEY:+-e TAURI_UPDATER_PUBKEY} \
  -e "GIT_COMMIT=$(git -c core.fsmonitor=false -C "$ROOT" rev-parse --short=12 HEAD)" \
  "$IMAGE" bash -euo pipefail -c '
    export PATH="/usr/local/cargo/bin:$PATH"
    mkdir /src && tar -xf /source.tar -C /src && cd /src
    RES=apps/legal/desktop/src-tauri/resources
    npm ci --no-fund --no-audit
    # The same files scripts/stage-desktop-resources.sh takes; that script ends by running the staged Python, which
    # cannot run here.
    npm run build
    cp -R apps/legal/web/dist "$RES/web-dist"
    mkdir -p "$RES/backend/core" "$RES/backend/modules/legal" "$RES/backend/staticfiles" "$RES/backend/apps/legal"
    copy() {
      rsync -a --exclude=__pycache__ --exclude="*.pyc" --exclude=.pytest_cache --exclude="test_*.py" \
        --exclude=tests.py --exclude=tests/ "$@"
    }
    copy apps/legal/backend/ "$RES/backend/"
    copy core/caseorg_core "$RES/backend/core/"
    copy modules/legal/caseorg_legal "$RES/backend/modules/legal/"
    cp apps/legal/product.toml "$RES/backend/product.toml"
    cp apps/legal/VERSION "$RES/backend/apps/legal/VERSION"
    python3 -I scripts/stage_windows_runtime.py stage "$RES" /cache/downloads

    echo "==> Copying the staged app to dist/windows/runtime..."
    mkdir -p /out/runtime && rm -f /out/runtime/READY
    rsync -a --checksum --delete --exclude=.gitkeep "$RES/" /out/runtime/
    touch /out/runtime/READY
    [ "$RUNTIME_ONLY" = 0 ] || exit 0

    npm --prefix apps/legal/desktop ci --no-fund --no-audit
    rm -rf /cache/target/x86_64-pc-windows-gnu/release/bundle
    npm --prefix apps/legal/desktop run tauri -- build --target x86_64-pc-windows-gnu --bundles nsis \
      --config "{\"bundle\":{\"createUpdaterArtifacts\":false}}" -- --locked
    cp -v /cache/target/x86_64-pc-windows-gnu/release/bundle/nsis/*.exe /out/
  '
echo "==> Built:"
ls -lh "$OUT"
