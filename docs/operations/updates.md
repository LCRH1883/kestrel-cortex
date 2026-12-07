# Updating Cortex Case

How a running installation gets a new version, and what keeps the database and evidence safe while it does.

## Manual update (`scripts/update.sh`)

```sh
# Production stack (apps/legal/server/compose.prod.yaml)
scripts/update.sh --pull                # git pull --ff-only, rebuild, upgrade DB safely, restart
scripts/update.sh                       # same, without git pull (after fetching code/images yourself)
scripts/update.sh --check               # read-only check: is a database upgrade needed?
scripts/update.sh -p <project>          # target another compose project (e.g. a rehearsal copy)

# Local development stack (apps/legal/server/compose.yaml)
scripts/update.sh --dev --pull          # git pull --ff-only, rebuild, upgrade DB with restore point, restart
scripts/update.sh --dev --check         # read-only check on the dev stack
```

`scripts/update.sh` runs these steps in order:
1. Optionally runs `git pull --ff-only` (when `--pull` is passed; refuses if the working tree is dirty).
2. Pulls published images and rebuilds locally built images.
3. **Stops `app` and `worker`,** so nothing writes during the upgrade.
4. Runs `python manage.py upgrade` (via the one-shot **`migrate`** service in production, or directly before restarting in `--dev`). `app` and `worker` only start after it **succeeds**, so new code never runs on an old database.
5. Prints the upgrade log and the running version from `/api/meta`.
6. Exits non-zero if the upgrade didn't complete. The database is then either untouched or restored, and the log says which.

Plain `docker compose -f apps/legal/server/compose.prod.yaml up -d --build` also runs `migrate` first. `scripts/update.sh` is preferred because it stops the old app before the upgrade.

## What `manage.py upgrade` does

1. Takes a database lock, so only one upgrade runs at a time.
2. **Guard:** if the database was used by a *newer* version, it stops and changes nothing (exit 3).
3. **Only if needed:** if no database changes are pending, it finishes in seconds with no restore point.
4. Otherwise it takes a **restore point**: `pg_dump` plus a manifest with versions, row counts, the vault
   file list and schema access rules.
5. Applies the migrations, creates the cache table, and re-applies the non-superuser database role and
   row-level security when `POSTGRES_APP_USER` is set.
6. **Verifies:**
   - Django checks;
   - row counts are not lower than at the restore point;
   - row-level security is on for every sensitive table and the runtime role is unprivileged;
   - every vault file exists with the right size.
7. If anything fails after step 4, it **restores the database** from the restore point and exits 2.
8. Records the result in the `AppUpgrade` table and in `result.json` in the restore-point folder.

The vault is never rewritten. Evidence files are write-once and content-addressed, so the restore point
lists them rather than copying them.

### Exit codes

| Code | Meaning | What to do |
|---|---|---|
| 0 | Up to date, or upgraded | Nothing |
| 1 | (`--check` only) an upgrade is needed | Run `update.sh` |
| 2 | The upgrade failed; the database was **restored**, nothing lost | Keep using the previous version; report the log |
| 3 | The database is from a **newer** version; nothing changed | Install the latest version |
| 4 | Failed before changing anything (e.g. not enough disk space for the restore point) | Fix the cause and run again |
| 5 | The upgrade failed **and** the automatic restore failed | Don't start the app. Restore by hand from the folder named in the message (below) |

### Useful commands

```sh
# Is an upgrade needed? (changes nothing)
scripts/update.sh --check

# Version, edition and schema state (no sign-in needed)
docker compose -f apps/legal/server/compose.prod.yaml exec app curl -fsS http://localhost:8000/api/meta

# Quick vault check: every file present with the right size (no hashing). Drop --quick for full SHA-256.
docker compose -f apps/legal/server/compose.prod.yaml exec app python manage.py verify_vault --quick
```

## Restore points

- **Where:** `/vault/restore-points/<UTC stamp>_<from>_to_<to>/` inside the vault volume, or wherever
  `RESTORE_POINT_DIR` points.
- **Contents:**
  - `db.dump` (PostgreSQL custom format);
  - `manifest.json` (versions, schema fingerprint, row counts, vault blob list, `public` schema owner and
    grants);
  - `result.json` (what the upgrade did).
- **Retention:** the newest 3 are kept.
- **Not a backup.** They protect the upgrade only. Keep taking regular backups with `scripts/backup.sh` or
  **Settings → Backups**; see [backup-restore.md](backup-restore.md).

**Manual restore after exit 5:** stop `app` and `worker`, then restore `db.dump` into the database as its
owner role (`pg_restore --single-transaction` into an empty `public` schema), then run
`python manage.py verify_vault`. If unsure, restore the last full backup with `scripts/restore.sh` instead.

## Versions

- `apps/legal/VERSION` holds the app version (currently 0.9.0).
- `GET /api/meta` returns `version`, `edition`, `api_version`, `sync_protocol`, `commit` and
  `schema {fingerprint, status}`.
- The schema status is `up_to_date`, `needs_upgrade` or `newer_database`.

## Development stack

The dev stack (`compose.yaml`) still runs plain `migrate` on start and takes no restore points. Use
`python manage.py upgrade --no-restore-point` only in development; it refuses unless `DJANGO_DEBUG=1`.
