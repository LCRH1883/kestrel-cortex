# Backup and restore

The database and the vault are backed up together, as one consistent set. Both scripts run on the host and
need only Docker. Run `scripts/backup.sh` regularly to an encrypted volume, and rehearse restores with
`scripts/restore.sh`.

```sh
scripts/backup.sh                       # → backups/<UTC timestamp>/{db.dump, vault.tar, manifest.json}
scripts/backup.sh --out /Volumes/Encrypted/caseorg
scripts/restore.sh backups/20261206T094353Z            # checks the backup, says what it would do
scripts/restore.sh backups/20261206T094353Z --yes      # restores into this compose project (must be empty)
scripts/restore.sh backups/20261206T094353Z --yes --force   # replaces this project's database and vault
```

## Backup

1. Runs `verify_vault`.
2. Stops `worker` and `app`, so no import, save or freeze can run.
3. Dumps PostgreSQL with `pg_dump -Fc` inside the `db` container.
4. Archives the vault's `cases/` (per-case vaults), `inbox/blobs/` (unassigned Evidence Inbox staging), and any
   legacy `blobs/` (never `tmp/`) through a throwaway container.
5. Writes `manifest.json`: time, git commit, row counts of the main tables, and the SHA-256 and size of both
   files.
6. Restarts what it stopped, also when it fails.

The web screen shows errors for the few seconds the API is down. `backups/` is ignored by Git.

A backup of real evidence is real evidence: keep it on encrypted storage, and keep a second copy.

## In-app backups (**Settings → Backups**)

- Every in-app backup includes the PostgreSQL database, the main evidence vault, and files on all connected evidence
  drives.
- **Backups to keep** defaults to one. Choose one or two completed backups across manual and scheduled runs.
  Older settings above two are capped at two when the app next prunes backups. Backups made before a restore
  and backups in use for a restore are protected.
- The paired Mac updater rotates its two newest dump and vault copies separately, preserving unique files.
  On TrueNAS sites opted in with `.cortex-keep-two` in the private configuration directory, successful updates
  keep two routine dumps and two complete pre-update snapshot sets. A standalone backup rotates only dumps.
  Held snapshots, clones and special recovery files stay in place.
- If an evidence drive is disconnected during a backup, the snapshot records a warning. Any older backup that is the
  only remaining verified copy covering files on a drive is protected from automatic pruning and requires explicit
  confirmation to delete.

### Production servers with row-level security

The production Compose stack runs `backup-export` from the same image as the API and worker.
It runs a fixed `pg_dump -Fc` as the database owner. The API and worker retain their restricted
database role. They request exports over a private Unix socket and check the database name, byte
count, SHA-256 and archive header before packaging the vault. A failed export stops the backup.
Desktop and standalone installations without `BACKUP_EXPORT_SOCKET` still use local PostgreSQL tools.

When updating a custom Compose installation, keep the exporter, its private socket volume and
the app and worker settings together. Only the exporter needs write access to the socket directory.
Use the same container UID for all three processes. For bind mounts, prepare the directory with
mode 0700 and that UID. Keep it separate from shared folders and the evidence vault.

If a backup fails on a protected table, check the exporter logs, image and socket mounts.
Keep row-level security enabled. Filtering rows can produce an incomplete recovery copy.
To back up before installing the exporter, set `COMPOSE_FILE` to the deployment's actual Compose
file and run `scripts/backup.sh -p <existing-project> --out <private-directory>` from the host.
The script pauses the app and worker and uses the database container for the export. It covers
only the main vault. Verify connected evidence drives separately and test the restore in isolation.

## Restore

1. Checks both files against the manifest.
2. Starts `db`.
3. Refuses unless the target has no tables and no evidence files in any place (`cases/`, `inbox/`, `blobs/`), or
   `--force` is given.
4. Runs `pg_restore`.
5. Unpacks the files and their folders with their owners and read-only modes.
6. Compares row counts with the manifest.
7. Starts the stack (the app applies any newer migrations).
8. Runs `verify_vault`.

It exits non-zero if any step fails. `.env` is not in the backup: restore with the same `.env`, or one with the
same database user, so you can sign in.

A server restored from an older backup no longer matches its paired desktops. Open **Settings → Sync** on each desktop and
choose **Compare and continue**.

## Rehearse a restore without touching your instance

Restore into a separate compose project, then delete only that project:

```sh
WEB_PORT=5199 scripts/restore.sh backups/20261206T094353Z --yes -p caseorg-restoretest
open http://127.0.0.1:5199                              # evidence, notes, binder editions
docker compose -f apps/legal/server/compose.yaml -p caseorg-restoretest down -v          # removes only the test project's volumes
```

### Rehearse statement recovery with synthetic data

From the repository root, run `tests/integration/statement-recovery.sh` with the local
`caseorg-legal-server:dev` and `pgvector/pgvector:0.8.1-pg17` images already available. To use an
existing development variant, run `CASE_DEV_IMAGE=caseorg-legal-server:dev-di tests/integration/statement-recovery.sh`.
The test uses a private Docker network, two disposable databases and separate temporary vaults.
It mounts source code read-only. It does not connect to the running app, mount its vault or use its credentials.

The rehearsal creates PDF, Excel and CSV reviews, makes a backup through Django, verifies the archive,
then restores it to the empty target. It checks hashes, decisions and recorded reviewers, audit history,
earlier citations, saved layouts and the private CSV. A pending workbook approval must survive the restore,
apply only once and permit a new visible-only reading. The test also resumes a waiting job and verifies
that a revoked source cannot be downloaded with an earlier preview. Keep the source tree unchanged
during the comparison. The [optional baseline](running.md#measure-statement-processing) runs afterwards.
Continue to rehearse your own encrypted backups separately.

## `manage.py backup` and `manage.py restore` (Python CLI)

Desktop installs and non-Docker hosts can create and restore the same backup format directly through Django without
Docker:

```sh
python manage.py backup                           # writes a .tar.gz archive to BACKUP_DIR
python manage.py backup --output /path/to/dir --json
python manage.py restore /path/to/backup.tar.gz   # dry run: verifies manifest, checksums, and tar safety
python manage.py restore /path/to/backup.tar.gz --yes           # restores into an empty database and vault
python manage.py restore /path/to/backup.tar.gz --yes --force   # replaces a non-empty database and vault
```

- `manage.py restore` accepts either a `.tar.gz` archive produced by `manage.py backup` / **Settings → Backups** or a
  directory produced by `scripts/backup.sh`.
- Before touching the database or vault, it validates every tar entry (blocking path traversal and unsafe links) and
  checks the SHA-256 checksums of `db.dump` and `vault.tar` against `manifest.json`.
- Without `--yes`, nothing is modified. With `--yes`, a non-empty target is refused unless `--force` is passed.
- Backups made by the app are restored with `manage.py restore <file> --yes --force`, not with `scripts/restore.sh`.
- Updating a paused desktop resumes sync for the update and pauses it again afterwards.
- `manage.py restore_safely` is for made-up data only and refuses any other database.
- `CASEORG_RESTORE_WINDOW=1` in the desktop app's environment shows **Restore…** in a backup's menu under **Settings →
  Backups**. It is off by default, and never offered on the server edition or on a copy that other computers sync with.
  Its log is `logs/restore.log`.
- `manage.py upgrade` exits with 7 when an unfinished restore cannot be put right. Nothing was changed: keep the app
  closed and save a support file.

## `manage.py verify_vault`

- **Checks** every `Blob` row: the file exists, is a regular read-only file, and its size and SHA-256 match.
- **Reports** each problem (`missing`, `hash_mismatch`, `size_mismatch`, `writable`, `unreadable`) and exits 1 if
  there is any.
- **Options:** `--json` prints a machine-readable report; `--quiet` prints only problems and the summary.
- **Orphans:** files under `cases/<storage_key>/blobs/`, `inbox/blobs/`, or legacy `blobs/` that no row refers to
  (left by an interrupted import) are counted but are not a failure.
- **Read-only:** it never changes the vault.
