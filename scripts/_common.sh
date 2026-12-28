# Shared helpers for scripts/backup.sh and scripts/restore.sh. Sourced, not run.
# shellcheck shell=bash

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

# Tables whose row counts go in the manifest and are compared after a restore.
COUNT_TABLES="cases_proceeding cases_claimissue cases_pleadingversion cases_pleadingparagraph
documents_blob documents_evidenceitem documents_acquisition documents_documentversion documents_usegrant
extraction_extractionrun extraction_rendition extraction_sourceblock citations_anchor arguments_evidenceuse
drafts_workingdocument drafts_workingrevision drafts_documentsourcelink
binders_binder binders_binderedition binders_binderleaf binders_binderplacement binders_casealias
review_inboxentry review_privilegeassessment review_restriction review_reviewdecision
correspondence_emailmessage auth_user"

log() { printf '%s %s\n' "$(date -u +%H:%M:%SZ)" "$*" >&2; }
die() { log "ERROR: $1"; exit "${2:-1}"; }

# compose_init [project]: sets the COMPOSE array for this repo (and an optional -p project).
# Set COMPOSE_FILE=apps/legal/server/compose.prod.yaml to target the production stack.
compose_init() {
  local file="${COMPOSE_FILE:-$REPO_DIR/apps/legal/server/compose.yaml}"
  COMPOSE=(docker compose -f "$file")
  if [ -n "${1:-}" ]; then COMPOSE+=(-p "$1"); fi
  PROJECT="$("${COMPOSE[@]}" config --format json | sed -n 's/^  "name": "\(.*\)",$/\1/p' | head -1)"
  [ -n "$PROJECT" ] || die "Could not read the compose project name"
}

sha256_file() {
  if command -v sha256sum >/dev/null 2>&1; then sha256sum "$1" | cut -d' ' -f1
  else shasum -a 256 "$1" | cut -d' ' -f1; fi
}

file_size() { wc -c <"$1" | tr -d ' '; }

# psql_db "SQL": run one statement in the db container, unaligned output.
psql_db() {
  "${COMPOSE[@]}" exec -T db sh -c 'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Atc "$1"' psql "$1"
}

# table_counts: "table count" lines for COUNT_TABLES (-1 when the table does not exist).
table_counts() {
  local t n
  for t in $COUNT_TABLES; do
    if [ "$(psql_db "SELECT to_regclass('public.$t') IS NOT NULL")" = "t" ]; then
      n="$(psql_db "SELECT count(*) FROM $t")"
    else
      n=-1
    fi
    printf '%s %s\n' "$t" "$n"
  done
}

running_services() { "${COMPOSE[@]}" ps --status running --services 2>/dev/null || true; }

# vault_run CMD...: a throwaway container of the server image with this project's vault volume at /vault.
vault_run() {
  "${COMPOSE[@]}" run --rm --no-deps -T --user 0 --entrypoint sh ${VAULT_RUN_ARGS[@]+"${VAULT_RUN_ARGS[@]}"} app -c "$1"
}

# Where the vault keeps evidence (core/caseorg_core/documents/vault.py): one folder per case, the Evidence Inbox, and
# the older single folder. Everything else in the volume (tmp/, restore-points/) is not evidence.
# vault_places CMD: sh code that runs CMD for each place that exists, as "$d", from inside /vault.
vault_places() {
  printf 'set -e; cd /vault; for d in blobs inbox/blobs cases/*/blobs; do if [ -d "$d" ]; then %s; fi; done' "$1"
}

# vault_file_count: how many evidence files the vault volume holds, in all places together.
vault_file_count() { vault_run "$(vault_places 'find "$d" -type f')" | wc -l | tr -d ' '; }
