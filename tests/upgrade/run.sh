#!/bin/sh
# Upgrade test: the previous version's demo database, upgraded by this version. Synthetic data only.
#
#   tests/upgrade/run.sh                 previous version = latest v* tag, else the fixed base commit below
#   UPGRADE_FROM=<ref> tests/upgrade/run.sh
#
# Needs Docker, the app image (caseorg-legal-server:dev, built from build/legal/Dockerfile) and a .env at the
# repository root (CI writes a synthetic one with scripts/ci/write-env.sh). Everything runs in a throwaway compose
# project with its own database and vault volumes, removed at the end; the dev stack is never touched.
#
# 1. Previous version: export its tree with `git archive`, then run ITS migrate + seed_demo through ITS compose
#    file (in this version's image: requirements have only grown since the base) and pg_dump the result.
# 2. Failure case: `upgrade` with a migration made to fail (written inside the container by probe.py, never
#    committed) must exit 2, restore the restore point and leave every table exactly as it was.
# 3. Success case: from the same dump, `upgrade` must exit 0, `upgrade --check` must then say up to date,
#    `verify_vault --quick` must pass and the started app must answer /api/meta with this version, up_to_date.
# shellcheck disable=SC2016 # db() commands are single-quoted on purpose: $POSTGRES_* expand inside the db container
set -eu

# Fixed base when there is no release tag yet: use the previous public snapshot when available.
FIXED_BASES="090cc80641e99d92247ffcbe019d81ec4aedcb905b2574c40c39d6e23cebe9f6 186cef4ce459ab2646e99c45ec784cf1f3a389383806bbc4de97ab4ce0d7e9bf 78608bba34430653750b66285911f551e887088c"
PROJECT=${UPGRADE_TEST_PROJECT:-caseorg-upgrade-test}

cd "$(dirname "$0")/../.."
ROOT=$(pwd)
[ -f .env ] || { echo "No .env at the repository root (CI: scripts/ci/write-env.sh)" >&2; exit 2; }

base=${UPGRADE_FROM:-}
if [ -z "$base" ]; then
    base=$(git tag --list 'v*' --sort=-v:refname | head -n 1)
fi
if [ -z "$base" ]; then
    for c in $FIXED_BASES; do
        if git cat-file -e "$c^{commit}" 2>/dev/null; then base=$c; break; fi
    done
fi
[ -n "$base" ] || { echo "No previous version found: no v* tag and no fixed base commit (fetch full history)" >&2; exit 2; }
echo "== Upgrade test: from $(git rev-parse --short "$base^{commit}") ($base) to the working tree"

WORK=$(mktemp -d "${RUNNER_TEMP:-${TMPDIR:-/tmp}}/upgrade-test.XXXXXX")
PREV=$WORK/prev
mkdir -p "$PREV" "$WORK/backups" "$WORK/imports"
git archive "$base" | tar -x -C "$PREV"
cp .env "$PREV/.env"

# Never mount the host's real backup or chat-import folders into the throwaway project.
export BACKUP_HOST_DIR="$WORK/backups" CHAT_IMPORT_HOST_DIR="$WORK/imports"
old() { docker compose -p "$PROJECT" -f "$PREV/apps/legal/server/compose.yaml" "$@"; }
new() { docker compose -p "$PROJECT" -f "$ROOT/apps/legal/server/compose.yaml" "$@"; }

cleanup() {
    status=$?
    if [ "$status" -ne 0 ]; then
        echo "== FAILED (exit $status); app log:" >&2
        new logs --no-color --tail 80 app >&2 2>/dev/null || true
    fi
    new down -v --remove-orphans >/dev/null 2>&1 || true
    if [ -n "${UPGRADE_TEST_KEEP:-}" ]; then echo "kept $WORK"; else rm -rf "$WORK"; fi
}
trap cleanup EXIT
trap 'exit 130' INT TERM

probe() { new run --rm --no-deps -T app python - "$@" < "$ROOT/tests/upgrade/probe.py"; }
db() { new exec -T db sh -c "$1"; }
reset_db() {
    db 'dropdb -U "$POSTGRES_USER" --force "$POSTGRES_DB" && createdb -U "$POSTGRES_USER" "$POSTGRES_DB"'
    db 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --exit-on-error' < "$WORK/prev.dump"
}

echo "== 1. Previous version: migrate + seed_demo"
old run --rm -T app sh -c \
    'python manage.py migrate --noinput && python manage.py createcachetable && python manage.py seed_demo'
db 'pg_dump -U "$POSTGRES_USER" -Fc "$POSTGRES_DB"' > "$WORK/prev.dump"
echo "previous version's demo database: $(wc -c < "$WORK/prev.dump" | tr -d ' ') bytes"
new run --rm --no-deps -T app python manage.py upgrade --check && rc=0 || rc=$?
echo "upgrade --check on the previous database: exit $rc (1 = upgrade needed, 0 = no schema change since base)"
[ "$rc" -le 1 ] || exit 1

echo "== 2. Failure case: a migration made to fail must leave the database as it was"
probe snapshot > "$WORK/before.json"
probe fail-upgrade > "$WORK/fail.json"
probe snapshot > "$WORK/after-fail.json"
python3 tests/upgrade/probe.py compare "$WORK/before.json" "$WORK/after-fail.json"
probe after-failure
echo "restored: every table matches the previous version's database"

echo "== 3. Success case: upgrade the same previous database"
reset_db
new run --rm --no-deps -T app python manage.py upgrade
new run --rm --no-deps -T app python manage.py upgrade --check
new run --rm --no-deps -T app python manage.py verify_vault --quick
new up -d --wait --wait-timeout 300 app
new exec -T app python - meta http://localhost:8000/api/meta < "$ROOT/tests/upgrade/probe.py"
echo "== Upgrade test passed (from $base)"
