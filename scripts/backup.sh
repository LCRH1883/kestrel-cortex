#!/usr/bin/env bash
# Coordinated backup of the database and the evidence vault.
#
#   scripts/backup.sh [--out DIR] [-p PROJECT] [--skip-verify]
#
# Run on the host, from anywhere. It:
#   1. checks the vault with `manage.py verify_vault` (skip with --skip-verify),
#   2. stops `worker` and `app`, so no import, save or freeze can change data mid-backup,
#   3. dumps PostgreSQL with `pg_dump -Fc` inside the `db` container,
#   4. archives the vault's immutable blobs (every case, the Evidence Inbox and the older single folder; not tmp/)
#      through a throwaway container,
#   5. writes manifest.json (time, git commit, row counts, SHA-256 of both files),
#   6. restarts whatever it stopped, also on failure.
#
# Output: ./backups/<UTC timestamp>/{db.dump,vault.tar,manifest.json} (or --out DIR/<timestamp>).
# The backup holds real evidence when the instance does: keep it on encrypted storage.
# Restore with scripts/restore.sh <that directory>.
set -euo pipefail
. "$(dirname "$0")/_common.sh"

OUT_ROOT="$REPO_DIR/backups"
PROJECT_ARG=""
VERIFY=1
while [ $# -gt 0 ]; do
  case "$1" in
    --out) OUT_ROOT="$2"; shift 2 ;;
    -p|--project) PROJECT_ARG="$2"; shift 2 ;;
    --skip-verify) VERIFY=0; shift ;;
    -h|--help) sed -n '2,17p' "$0"; exit 0 ;;
    *) die "Unknown argument: $1 (see --help)" 2 ;;
  esac
done

compose_init "$PROJECT_ARG"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -p "$OUT_ROOT"
OUT="$(cd "$OUT_ROOT" && pwd)/$STAMP"
[ -e "$OUT" ] && die "$OUT already exists"
mkdir -m 700 "$OUT"
log "Backing up compose project '$PROJECT' to $OUT"

RUNNING="$(running_services)"
echo "$RUNNING" | grep -qx db || die "The db service is not running in project '$PROJECT'"

VERIFY_RESULT="skipped"
if [ "$VERIFY" = 1 ]; then
  log "Verifying the vault before backup"
  if "${COMPOSE[@]}" run --rm --no-deps -T app python manage.py verify_vault --quiet >&2; then
    VERIFY_RESULT="passed"
  else
    rmdir "$OUT" 2>/dev/null || true
    die "verify_vault failed: the vault is damaged; fix that before backing it up (or pass --skip-verify)"
  fi
fi

TO_RESTART=""
for svc in worker app; do
  if echo "$RUNNING" | grep -qx "$svc"; then TO_RESTART="$TO_RESTART $svc"; fi
done
restart() {
  local status=$?
  if [ -n "$TO_RESTART" ]; then
    log "Restarting:$TO_RESTART"
    # shellcheck disable=SC2086
    "${COMPOSE[@]}" start $TO_RESTART >&2 || log "WARNING: could not restart$TO_RESTART; start the stopped services in compose project '$PROJECT'"
  fi
  if [ $status -ne 0 ]; then log "Backup FAILED; partial files left in $OUT for inspection"; fi
}
trap restart EXIT

if [ -n "$TO_RESTART" ]; then
  log "Pausing intake: stopping$TO_RESTART"
  # shellcheck disable=SC2086
  "${COMPOSE[@]}" stop $TO_RESTART >&2
fi
PAUSED_AT="$(date -u +%Y-%m-%dT%H:%M:%SZ)"

log "Dumping the database (pg_dump -Fc)"
"${COMPOSE[@]}" exec -T db sh -c 'pg_dump -Fc -U "$POSTGRES_USER" -d "$POSTGRES_DB"' >"$OUT/db.dump"
PG_VERSION="$(psql_db "SHOW server_version")"
COUNTS="$(table_counts)"
BLOB_BYTES="$(psql_db "SELECT coalesce(sum(size), 0) FROM documents_blob")"

log "Archiving vault blobs (tmp/ excluded)"
VAULT_RUN_ARGS=(-v "$OUT:/backup")
# Folders are listed too, parents first, so a restore gives them back their owner and mode.
vault_run "$(vault_places 'case "$d" in */*) echo "${d%%/*}"; echo "${d%/*}" ;; esac >>/tmp/list; find "$d" -type d -o -type f >>/tmp/list')
           touch /tmp/list; LC_ALL=C sort -u /tmp/list | tar --no-recursion -cf /backup/vault.tar -T -
           chown $(id -u):$(id -g) /backup/vault.tar"
VAULT_FILES="$(tar -tf "$OUT/vault.tar" | grep -vc '/$' || true)"

DUMP_SHA="$(sha256_file "$OUT/db.dump")"
TAR_SHA="$(sha256_file "$OUT/vault.tar")"
GIT_COMMIT="$(git -C "$REPO_DIR" rev-parse HEAD 2>/dev/null || echo unknown)"
GIT_DIRTY=false
[ -n "$(git -C "$REPO_DIR" status --porcelain 2>/dev/null | head -1)" ] && GIT_DIRTY=true

{
  printf '{\n'
  printf '  "format": "case-organizer-backup/1",\n'
  printf '  "created_at": "%s",\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  printf '  "intake_paused_at": "%s",\n' "$PAUSED_AT"
  printf '  "compose_project": "%s",\n' "$PROJECT"
  printf '  "git_commit": "%s",\n' "$GIT_COMMIT"
  printf '  "git_dirty": %s,\n' "$GIT_DIRTY"
  printf '  "postgres_version": "%s",\n' "$PG_VERSION"
  printf '  "verify_vault_before_backup": "%s",\n' "$VERIFY_RESULT"
  printf '  "files": {\n'
  printf '    "db.dump": {"sha256": "%s", "bytes": %s},\n' "$DUMP_SHA" "$(file_size "$OUT/db.dump")"
  printf '    "vault.tar": {"sha256": "%s", "bytes": %s, "blob_files": %s}\n' "$TAR_SHA" "$(file_size "$OUT/vault.tar")" "$VAULT_FILES"
  printf '  },\n'
  printf '  "blob_bytes": %s,\n' "$BLOB_BYTES"
  printf '  "counts": {\n'
  echo "$COUNTS" | awk 'NR>1{printf ",\n"} {printf "    \"%s\": %s", $1, $2} END{printf "\n"}'
  printf '  }\n'
  printf '}\n'
} >"$OUT/manifest.json"
chmod 600 "$OUT"/*

MAIN_BLOBS="$(psql_db "SELECT count(*) FROM documents_blob WHERE volume_id IS NULL")"
DRIVE_BLOBS="$(psql_db "SELECT count(*) FROM documents_blob WHERE volume_id IS NOT NULL")"
if [ "$VAULT_FILES" -lt "$MAIN_BLOBS" ]; then
  die "Database lists $MAIN_BLOBS main-vault blob(s) but the vault archive holds only $VAULT_FILES file(s)"
elif [ "$VAULT_FILES" -gt "$MAIN_BLOBS" ]; then
  log "Note: the archive holds $((VAULT_FILES - MAIN_BLOBS)) file(s) no main-vault blob row refers to (left by an interrupted import or kept old copy)"
fi
if [ "$DRIVE_BLOBS" -gt 0 ]; then
  log "WARNING: $DRIVE_BLOBS blob(s) live on external evidence drive(s) and are not in /vault; use Settings -> Backups with the drive connected to include them."
fi

log "Backup complete: $OUT"
log "  db.dump   $DUMP_SHA"
log "  vault.tar $TAR_SHA ($VAULT_FILES blob file(s))"
echo "$OUT"
