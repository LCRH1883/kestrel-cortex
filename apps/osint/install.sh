#!/bin/sh
# Install a local, self-contained OSINT server from this checkout.
set -eu
umask 077
product=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
repo=$(CDPATH= cd -- "$product/../.." && pwd)
if [ "$(uname -s)" = Darwin ]; then
    default_dir="$HOME/Library/Application Support/Kestrel Cortex OSINT"
else
    default_dir="${XDG_DATA_HOME:-$HOME/.local/share}/kestrel-cortex-osint"
fi
destination=${OSINT_INSTALL_DIR:-$default_dir}
version=$(cat "$product/VERSION")
docker build -f "$repo/build/osint/Dockerfile" -t "kestrel-cortex-osint:$version" "$repo"
mkdir -p "$destination"
if [ ! -e "$destination/.env" ]; then
    tmp=$(mktemp "$destination/.osint-env.XXXXXX")
    trap 'rm -f "$tmp"' EXIT
    secret=$(openssl rand -hex 48)
    db_password=$(openssl rand -hex 32)
    printf 'OSINT_SECRET_KEY=%s\nOSINT_DB_PASSWORD=%s\nOSINT_PORT=%s\n' \
        "$secret" "$db_password" "${OSINT_PORT:-5184}" > "$tmp"
    # Another installer may have initialized this directory while the image was building.
    ln "$tmp" "$destination/.env" || test -f "$destination/.env"
fi
install -m 600 "$product/server/compose.yaml" "$product/VERSION" "$destination/"
install -m 700 "$product/server/osint" "$destination/osint"
mkdir -p "$destination/browser-helper"
for asset in popup.html popup.css popup.js handoff.js manifest.json; do
    install -m 600 "$product/browser/$asset" "$destination/browser-helper/$asset"
done
"$destination/osint" start
"$destination/osint" url
if [ "$(uname -s)" = Darwin ] && [ "${OSINT_SERVER_ONLY:-0}" != 1 ]; then
    "$product/macos/install.sh" "$destination"
fi
