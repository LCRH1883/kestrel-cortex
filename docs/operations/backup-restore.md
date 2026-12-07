# Backup and restore

The database and the vault are backed up together, as one consistent set. Both scripts run on the host and
need only Docker. Run `scripts/backup.sh` regularly to an encrypted volume, and rehearse restores with
`scripts/restore.sh`.

```sh
deploy/backup.sh                       # → backups/<UTC timestamp>/{db.dump, vault.tar, manifest.json}
deploy/backup.sh --out /Volumes/Encrypted/caseorg
deploy/restore.sh backups/20261206T094353Z            # checks the backup, says what it would do
deploy/restore.sh backups/20261206T094353Z --yes      # restores into this compose project (must be empty)
deploy/restore.sh backups/20261206T094353Z --yes --force   # replaces this project's database and vault
```

## Backup

1. Runs `verify_vault`.
2. Stops `worker` and `app`, so no import, save or freeze can run.
3. Dumps PostgreSQL with `pg_dump -Fc` inside the `db` container.
4. Archives the vault's `blobs/` (not `tmp/`) through a throwaway container.
5. Writes `manifest.json`: time, git commit, row counts of the main tables, and the SHA-256 and size of both
   files.
6. Restarts what it stopped, also when it fails.

The web screen shows errors for the few seconds the API is down. `backups/` is ignored by Git.

A backup of real evidence is real evidence: keep it on encrypted storage, and keep a second copy.

## Restore

1. Checks both files against the manifest.
2. Starts `db`.
3. Refuses unless the target has no tables and no vault files, or `--force` is given.
4. Runs `pg_restore`.
5. Unpacks the blobs with their read-only modes.
6. Compares row counts with the manifest.
7. Starts the stack (the app applies any newer migrations).
8. Runs `verify_vault`.

It exits non-zero if any step fails. `.env` is not in the backup: restore with the same `.env`, or one with the
same database user, so you can sign in.

## Rehearse a restore without touching your instance

Restore into a separate compose project, then delete only that project:

```sh
WEB_PORT=5199 deploy/restore.sh backups/<stamp> --yes -p caseorg-restoretest
open http://127.0.0.1:5199                              # evidence, notes, binder editions
docker compose -p caseorg-restoretest down -v          # removes only the test project's volumes
```

## `manage.py verify_vault`

- **Checks** every `Blob` row: the file exists, is a regular read-only file, and its size and SHA-256 match.
- **Reports** each problem (`missing`, `hash_mismatch`, `size_mismatch`, `writable`, `unreadable`) and exits 1 if
  there is any.
- **Options:** `--json` prints a machine-readable report; `--quiet` prints only problems and the summary.
- **Orphans:** files under `blobs/` that no row refers to (left by an interrupted import) are counted but are not
  a failure.
- **Read-only:** it never changes the vault.
