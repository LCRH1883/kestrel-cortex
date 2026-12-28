#!/bin/sh
# Manually update Cortex Case to the latest code/images, with automatic DB restore point & rollback.
#
#   scripts/update.sh                        update the production stack (compose.prod.yaml)
#   scripts/update.sh --pull                 git pull --ff-only first, then update production stack
#   scripts/update.sh --dev                  update the local dev stack (compose.yaml)
#   scripts/update.sh --dev --pull           git pull --ff-only first, then update local dev stack
#   scripts/update.sh --check [--dev]        check whether a database upgrade is needed (read-only)
#   scripts/update.sh -p <project>           target another compose project (e.g. a rehearsal copy)
#
# Uses `python manage.py upgrade`: takes a pg_dump restore point whenever migrations are pending,
# verifies row counts and vault integrity, and automatically restores the database on failure.
set -eu

cd "$(dirname "$0")/.."

MODE="prod"
DO_PULL=0
DO_CHECK=0
PROJECT_ARG=""

while [ "$#" -gt 0 ]; do
    case "$1" in
        --dev)   MODE="dev"; shift ;;
        --prod)  MODE="prod"; shift ;;
        --pull)  DO_PULL=1; shift ;;
        --check) DO_CHECK=1; shift ;;
        -p)
            [ -n "${2:-}" ] || { echo "Missing value for -p" >&2; exit 2; }
            PROJECT_ARG="$2"; shift 2 ;;
        -h|--help)
            sed -n '2,12p' "$0" | sed 's/^# \{0,1\}//'
            exit 0 ;;
        *)
            echo "Unknown argument: $1 (try --help)" >&2
            exit 2 ;;
    esac
done

if [ "$MODE" = "dev" ]; then
    COMPOSE_FILE="apps/legal/server/compose.yaml"
else
    COMPOSE_FILE="apps/legal/server/compose.prod.yaml"
fi

COMPOSE="docker compose -f $COMPOSE_FILE"
if [ -n "$PROJECT_ARG" ]; then
    COMPOSE="$COMPOSE -p $PROJECT_ARG"
fi

if [ "$DO_CHECK" -eq 1 ]; then
    if [ "$MODE" = "dev" ]; then
        exec $COMPOSE exec -T app python manage.py upgrade --check
    else
        exec $COMPOSE run --rm migrate python manage.py upgrade --check
    fi
fi

if [ "$DO_PULL" -eq 1 ]; then
    echo "==> Pulling latest commits (fast-forward only)"
    if [ -n "$(git status --porcelain)" ]; then
        echo "Working tree has uncommitted changes. Commit or stash them before using --pull." >&2
        exit 2
    fi
    git pull --ff-only
fi

echo "==> Fetching/building the new version ($MODE)"
# Published images are pulled when available; locally built ones are rebuilt.
$COMPOSE pull --ignore-buildable --quiet 2>/dev/null || true
$COMPOSE build

echo "==> Stopping app and worker so nothing writes during the upgrade"
$COMPOSE stop app worker 2>/dev/null || true

status=0
if [ "$MODE" = "dev" ]; then
    echo "==> Ensuring database is running and upgrading (with automatic restore point)"
    $COMPOSE up -d --wait db
    $COMPOSE run --rm --no-deps app python manage.py upgrade || status=$?
    if [ "$status" -eq 0 ]; then
        echo "==> Starting updated services"
        $COMPOSE up -d --wait app worker web || status=$?
    fi
else
    echo "==> Upgrading the database (if needed) and restarting"
    $COMPOSE up -d --wait || status=$?
    echo "==> Upgrade log"
    $COMPOSE logs --no-log-prefix --tail 40 migrate || true
fi

if [ "$status" -ne 0 ]; then
    echo "Update did not complete (exit $status). See the upgrade log above." >&2
    echo "If it says the database upgrade failed (manage.py upgrade exit 6), keep the app stopped. The next" >&2
    echo "update run resumes from the same restore point, or put the database back to that restore point with:" >&2
    if [ "$MODE" = "dev" ]; then
        echo "  $COMPOSE run --rm --no-deps app python manage.py upgrade --restore-pending" >&2
    else
        echo "  $COMPOSE run --rm migrate python manage.py upgrade --restore-pending" >&2
    fi
    echo "Otherwise nothing was changed (exits 3 and 4) and the previous version can be started again." >&2
    exit "$status"
fi

echo "==> Running version"
$COMPOSE exec -T app curl -fsS http://localhost:8000/api/meta
echo
