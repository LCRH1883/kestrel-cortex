#!/bin/sh
# Two independent copies (a server and a desktop) sync saved evidence views over HTTP. Synthetic data only.
#
#   tests/integration/saved-views-sync.sh
#
# Runs saved_views_sync.py inside the running development app container (no image is built). It uses two
# throwaway databases (svsync_hub, svsync_desk) on the development PostgreSQL server and vaults under /tmp/svsync
# in the container, and removes them at the end (SVSYNC_KEEP=1 keeps them for inspection).
set -eu
CONTAINER=${CASE_DEV_CONTAINER:-case-organizer-dev-app-1}
cd "$(dirname "$0")/../.."
docker exec -i -e SVSYNC_KEEP="${SVSYNC_KEEP:-}" -w /app "$CONTAINER" python -B - < tests/integration/saved_views_sync.py
