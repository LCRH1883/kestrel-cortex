#!/usr/bin/env bash
# Restore a backup made by scripts/backup.sh into a compose project, then verify it.
#
#   scripts/restore.sh <backup-dir> --yes [--force] [-p PROJECT] [--no-start]
#
# Without --yes it only checks the backup and says what it would do.
# The target (the current compose project, or -p PROJECT) must be empty: no tables in
# the database and no evidence files in the vault volume (of any case, in the Evidence Inbox
# or in the older single folder). --force wipes a non-empty target first (drops and recreates
# the database, empties the vault volume). Nothing else is touched.
#
# Steps: check both files against manifest.json; start `db`; stop `app`/`worker`;
# pg_restore; unpack the vault blobs (modes and owners preserved); compare row counts
# with the manifest; start the stack (app migrates on start); run `manage.py verify_vault`.
# Exits non-zero if any check fails.
#
# To rehearse without touching your instance, restore into a separate project:
#   WEB_PORT=5199 scripts/restore.sh backups/20261206T094353Z --yes -p caseorg-restoretest
#   ... open http://127.0.0.1:5199 ...
#   docker compose -f apps/legal/server/compose.yaml -p caseorg-restoretest down -v     # removes only that project's volumes
set -euo pipefail
. "$(dirname "$0")/_common.sh"

BACKUP=""
PROJECT_ARG=""
YES=0
FORCE=0
START=1
while [ $# -gt 0 ]; do
  case "$1" in
    --yes) YES=1; shift ;;
    --force) FORCE=1; shift ;;
    --no-start) START=0; shift ;;
    -p|--project) PROJECT_ARG="$2"; shift 2 ;;
    -h|--help) sed -n '2,20p' "$0"; exit 0 ;;
    -*) die "Unknown argument: $1 (see --help)" 2 ;;
    *) [ -z "$BACKUP" ] || die "Only one backup directory, please" 2; BACKUP="$1"; shift ;;
  esac
done
[ -n "$BACKUP" ] || die "Usage: scripts/restore.sh <backup-dir> --yes [--force] [-p PROJECT]" 2
BACKUP="$(cd "$BACKUP" && pwd)" || die "No such directory"
MANIFEST="$BACKUP/manifest.json"
for f in "$MANIFEST" "$BACKUP/db.dump" "$BACKUP/vault.tar"; do
  [ -f "$f" ] || die "Missing $f"
done
grep -q '"format": "case-organizer-backup/1"' "$MANIFEST" || die "$MANIFEST is not a case-organizer backup manifest"

manifest_sha() { sed -n "s/.*\"$1\": {\"sha256\": \"\([0-9a-f]*\)\".*/\1/p" "$MANIFEST"; }
manifest_count() { sed -n "s/^ *\"$1\": \(-\{0,1\}[0-9]*\),\{0,1\}$/\1/p" "$MANIFEST" | head -1; }

log "Checking backup files against $MANIFEST"
for f in db.dump vault.tar; do
  want="$(manifest_sha "$f")"
  got="$(sha256_file "$BACKUP/$f")"
  [ -n "$want" ] && [ "$want" = "$got" ] || die "$f does not match the manifest (expected ${want:-?}, got $got)"
  log "  $f sha256 OK"
done

compose_init "$PROJECT_ARG"
if [ "$YES" != 1 ]; then
  log "Backup is intact. Would restore it into compose project '$PROJECT' (must be empty unless --force)."
  log "Re-run with --yes to proceed."
  exit 2
fi
log "Restoring into compose project '$PROJECT'"

log "Starting db"
"${COMPOSE[@]}" up -d --wait db >&2
TABLES="$(psql_db "SELECT count(*) FROM information_schema.tables WHERE table_schema = 'public'")"
VAULT_FILES="$(vault_file_count)"
if [ "$TABLES" != 0 ] || [ "$VAULT_FILES" != 0 ]; then
  if [ "$FORCE" != 1 ]; then
    die "Target project '$PROJECT' is not empty ($TABLES table(s), $VAULT_FILES vault file(s)). Use --force to replace it." 3
  fi
  log "--force: project '$PROJECT' will be replaced"
fi

log "Stopping app and worker"
"${COMPOSE[@]}" stop app worker >&2 2>/dev/null || true
if [ "$FORCE" = 1 ] && { [ "$TABLES" != 0 ] || [ "$VAULT_FILES" != 0 ]; }; then
  log "--force: dropping database and emptying the vault of project '$PROJECT'"
  "${COMPOSE[@]}" exec -T db sh -c \
    'dropdb -U "$POSTGRES_USER" --if-exists --force "$POSTGRES_DB" && createdb -U "$POSTGRES_USER" -O "$POSTGRES_USER" "$POSTGRES_DB"' >&2
  vault_run 'find /vault -mindepth 1 -delete' >&2
fi

log "Restoring the database (pg_restore)"
"${COMPOSE[@]}" exec -T db sh -c \
  'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --no-owner --no-privileges --exit-on-error' <"$BACKUP/db.dump"

log "Noting the restore, so paired desktops notice that this server went back in time"
"${COMPOSE[@]}" run --rm --no-deps -T --entrypoint python app -c \
  'from caseorg_core.sync.restore_mark import MARK_SQL; print(MARK_SQL)' \
  | "${COMPOSE[@]}" exec -T db sh -c 'psql -q -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"' >&2

log "Restoring vault blobs"
VAULT_RUN_ARGS=(-v "$BACKUP:/backup:ro")
vault_run 'tar -C /vault -xpf /backup/vault.tar && mkdir -p /vault/tmp && chown 1000:1000 /vault /vault/tmp && chmod 700 /vault/tmp' >&2
VAULT_RUN_ARGS=()

log "Comparing row counts with the manifest"
MISMATCH=0
while read -r table n; do
  want="$(manifest_count "$table")"
  if [ -n "$want" ] && [ "$want" != "$n" ]; then
    log "  MISMATCH $table: backup $want, restored $n"
    MISMATCH=1
  fi
done <<EOF
$(table_counts)
EOF
[ "$MISMATCH" = 0 ] || die "Restored row counts differ from the manifest"
log "  row counts match ($(echo "$COUNT_TABLES" | wc -w | tr -d ' ') tables)"

if [ "$START" = 1 ]; then
  log "Starting the stack (app migrates on start)"
  "${COMPOSE[@]}" up -d --wait app worker >&2
  "${COMPOSE[@]}" up -d web >&2
  log "Verifying the vault"
  "${COMPOSE[@]}" exec -T app python manage.py verify_vault
else
  "${COMPOSE[@]}" run --rm --no-deps -T app python manage.py verify_vault
fi
log "Restore complete and verified: project '$PROJECT'"
