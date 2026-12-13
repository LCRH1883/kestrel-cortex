#!/bin/bash
# Build exclusively from the pinned Git archive. The output stays private on this Mac.
set -euo pipefail
umask 077
sha=$1
out=$2
[[ $sha =~ ^[a-f0-9]{40}$ && $(uname -m) == arm64 ]]
export GIT_COMMIT=$sha
export PATH="/opt/homebrew/opt/rustup/bin:$PATH"
src=$(mktemp -d /tmp/cortex-build.XXXXXXXX)
trap 'if [[ -n ${server_pid:-} ]]; then wait "$server_pid" || :; fi; rm -rf "$src"' EXIT
mkdir -p "$out" "$src/server" "$src/desktop"
# Separate clean contexts so npm and Rust output never enters a Docker build.
git archive "$sha" | tar -C "$src/server" -xf -
git archive "$sha" | tar -C "$src/desktop" -xf -
version=$(cat "$src/server/apps/legal/VERSION")
(
cd "$src/server"
for role in server web; do
  file=build/legal/Dockerfile
  if [[ $role == web ]]; then file=$file.web; fi
  image="ghcr.io/lcrh1883/caseorg-legal-$role:${sha:0:12}"
  docker buildx build --platform linux/amd64 --load --label "org.opencontainers.image.revision=$sha" \
    --build-arg "GIT_COMMIT=$sha" --build-arg REQUIREMENTS=requirements.txt -f "$file" -t "$image" .
  docker image inspect --format '{{.Id}}' "$image" > "$out/$role.local"
  # Docker Desktop reports an OCI index ID. TrueNAS loads the platform config digest.
  docker save --platform linux/amd64 "$image" | tar -xOf - manifest.json |
    jq -er '.[0].Config | capture("(?<digest>[a-f0-9]{64})(.json)?$") | "sha256:" + .digest' > "$out/$role.id"
done
docker run --rm --platform linux/amd64 -e DJANGO_SECRET_KEY="$(openssl rand -hex 40)" \
  "ghcr.io/lcrh1883/caseorg-legal-server:${sha:0:12}" python -c '
import django,sys
django.setup()
from django.db.migrations.loader import MigrationLoader
from caseorg_core.platform.version import APP_VERSION,GIT_COMMIT,SYNC_PROTOCOL,fingerprint
state=fingerprint([".".join(k) for k in MigrationLoader(None,ignore_no_migrations=True).graph.nodes])
assert (APP_VERSION,GIT_COMMIT,SYNC_PROTOCOL,state)==(sys.argv[1],sys.argv[2],2,"s-192-f6361c")
' "$version" "$sha"
# Smoke test the exact web image before taking down the live application.
docker run --rm --platform linux/amd64 --add-host app:127.0.0.1 \
  "ghcr.io/lcrh1883/caseorg-legal-web:${sha:0:12}" sh -ec '
    nginx
    cd /usr/share/nginx/html
    wget -q -O /dev/null http://127.0.0.1/favicon.svg
    for worker in assets/pdf.worker*.mjs; do
      test -s "$worker"
      wget -S -O /dev/null "http://127.0.0.1/$worker" 2>&1 | grep -qi "Content-Type: application/javascript"
    done
  '
) &
server_pid=$!
cd "$src/desktop"
desktop=apps/legal/desktop
tauri="$desktop/src-tauri"
export CARGO_TARGET_DIR="$out/../rust"
# Reuse compiled dependencies across immutable Git archive paths.
export CARGO_BUILD_BUILD_DIR="$CARGO_TARGET_DIR/cache"
npm ci --no-audit --no-fund
npm --prefix "$desktop" ci --no-audit --no-fund
# Use the verified runtime cache only while its inputs match the reviewed release.
runtime="$out/../runtime"
if cmp -s apps/legal/backend/requirements.txt "$runtime/requirements.txt" && cmp -s scripts/stage-desktop-resources.sh "$runtime/stage.sh"; then
  for part in python postgres tools; do cp -cR "$runtime/$part" "$tauri/resources/"; done
  scripts/stage-desktop-resources.sh --skip-python --skip-postgres --skip-tools
else
  scripts/stage-desktop-resources.sh
fi
npm --prefix "$desktop" run tauri -- build --bundles app --config '{"bundle":{"createUpdaterArtifacts":false}}'
app="$out/Cortex Case.app"
test ! -e "$app"
cp -cR "$CARGO_TARGET_DIR/release/bundle/macos/Cortex Case.app" "$app"
id=$(security find-identity -v -p codesigning | awk '/Developer ID Application:/ && !found { print $2; found=1 }')
test -n "$id"
codesign --force --sign "$id" --timestamp "$app"
codesign --verify --strict --deep "$app"
test "$(plutil -extract CFBundleShortVersionString raw "$app/Contents/Info.plist")" = "$version"
test -f "$app/Contents/Resources/backend/core/caseorg_core/documents/migrations/0017_evidence_link_relationship.py"
test -f "$app/Contents/Resources/backend/modules/legal/caseorg_legal/analysis/migrations/0011_statement_review.py"
ditto -c -k --keepParent "$app" "$out/Cortex Case.zip"
(cd "$out" && shasum -a 256 'Cortex Case.zip' >SHA256SUMS)
wait "$server_pid"
server_pid=
