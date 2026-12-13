#!/bin/sh
# Rehearse document recovery entirely in ephemeral containers, with no host database or vault mounts.
set -eu
cd "$(dirname "$0")/../.."
if [ "$#" -gt 1 ] || { [ "$#" -eq 1 ] && [ "$1" != "--with-baseline" ] && [ "$1" != "--volume" ]; }; then
    echo "Usage: $0 [--with-baseline|--volume]" >&2
    exit 2
fi
image=${CASE_DEV_IMAGE:-caseorg-legal-server:dev}
case "$image" in
    caseorg-legal-server:dev|caseorg-legal-server:dev-*) ;;
    *) echo "Use a local Cortex Case development image." >&2; exit 2 ;;
esac
docker image inspect "$image" >/dev/null
network=$(docker network create --internal "statement-recovery-$$")
database=
cleanup() {
    if [ -n "$database" ]; then docker stop --timeout 10 "$database" >/dev/null; fi
    docker network rm "$network" >/dev/null
}
trap cleanup EXIT
trap 'exit 1' INT TERM HUP
export POSTGRES_USER=statement_test POSTGRES_DB=test_statements_source POSTGRES_HOST=db
POSTGRES_PASSWORD=$(docker run --rm --pull=never --network none "$image" python -c 'import secrets; print(secrets.token_urlsafe())')
export POSTGRES_PASSWORD
database=$(docker run --pull=never --rm -d --network "$network" --network-alias db \
    -e POSTGRES_USER -e POSTGRES_PASSWORD -e POSTGRES_DB pgvector/pgvector:0.8.1-pg17)
for attempt in $(seq 1 60); do
    if docker exec "$database" pg_isready -h 127.0.0.1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" >/dev/null; then break; fi
    if [ "$attempt" -eq 60 ]; then echo "Test database did not start." >&2; exit 1; fi
    sleep 1
done
run_statement_test() {
    docker run --pull=never --rm --network "$network" \
        -e POSTGRES_HOST -e POSTGRES_USER -e POSTGRES_PASSWORD -e POSTGRES_DB \
        -v "$PWD/core:/app/core:ro" -v "$PWD/modules/legal:/app/modules/legal:ro" \
        -v "$PWD/apps/legal/backend:/app/apps/legal/backend:ro" \
        -v "$PWD/apps/legal/product.toml:/app/apps/legal/product.toml:ro" \
        -v "$PWD/apps/legal/VERSION:/app/apps/legal/VERSION:ro" \
        -v "$PWD/tests/integration:/integration:ro" "$@"
}
if [ "${1:-}" = "--volume" ]; then
    run_statement_test -w /app/apps/legal/backend "$image" python -u /integration/statement_volume.py
    exit 0
fi
docker exec "$database" createdb -U "$POSTGRES_USER" test_statements_restored
run_statement_test "$image" python /integration/statement_recovery.py

if [ "${1:-}" = "--with-baseline" ]; then
    # Each profile starts a new interpreter and measures only the synthetic workload.
    # The database is separate from the two recovery databases and stays in this network.
    DJANGO_SECRET_KEY=$(docker run --rm --pull=never --network none "$image" python -c 'import secrets; print(secrets.token_urlsafe())')
    export DJANGO_SECRET_KEY
    for profile in server limited; do
        set --
        if [ "$profile" = limited ]; then set -- --cpus=2 --memory=2g --memory-swap=2g; fi
        echo "Statement baseline ($profile)"
        run_statement_test "$@" -w /app -v "$PWD/pyproject.toml:/app/pyproject.toml:ro" \
            -e DJANGO_SECRET_KEY -e TEST_DB_NAME=test_statements_baseline -e VAULT_DIR=/tmp/vault \
            -e BACKUP_DIR=/tmp/backups "$image" sh -ec '
                printf "Visible CPUs: "; nproc
                grep "^MemTotal:" /proc/meminfo
                for file in /sys/fs/cgroup/cpu.max /sys/fs/cgroup/memory.max; do
                    if [ -r "$file" ]; then printf "%s " "$file"; cat "$file"; fi
                done
                python -m pytest -q -s -p no:cacheprovider --reuse-db \
                    modules/legal/caseorg_legal/analysis/test_document_jobs.py::test_statement_baseline
            '
    done
fi
