# Continuous integration (CI)

`.github/workflows/ci.yml` runs on every push to `main` and every pull request to `main`, on GitHub-hosted
`ubuntu-latest` runners. It needs no secrets and only reads the repository (`permissions: contents: read`). A newer
push to the same branch or pull request cancels the run still going. Every third-party action is pinned to a full
commit SHA, with its version in a comment.

Forgejo also runs [release checks](../../.forgejo/workflows/cortex.yml) on pushes to `main`
and manual dispatch. These include updater tests, the web build, an offline CSV, XLSX and PDF
parser check, and selected migration, evidence, embedding, statement review, backup and sync
tests. See [release automation](updates.md#release-automation)
for the paired installation.

## GitHub Actions jobs

| Job | What it runs |
|---|---|
| **guards** | `scripts/check-no-agent-files.sh`, `python3 scripts/check-boundaries.py`, `python3 scripts/ci/test_boundaries.py`, `python3 scripts/ci/test_parser_runtime.py`, `python3 scripts/ci/test_release_manifest.py`, and a check that the test shards cover every test file exactly once |
| **web** | `npm ci`, `npm run typecheck`, `npm run test:web` (Node 22, npm cache) |
| **image** | Builds the dev image from `build/legal/Dockerfile` (as `apps/legal/server/compose.yaml` does) and fills the Docker layer cache |
| **backend** (4 shards) | The whole pytest suite, split by package, inside that image against compose's PostgreSQL (`pgvector/pgvector:0.8.1-pg17`) |
| **upgrade** | `manage.py makemigrations --check --dry-run`, then the upgrade test (below) |

The backend and upgrade jobs write a synthetic `.env` with `scripts/ci/write-env.sh` (throwaway values, test
database `test_ci`) and use the same compose file as the dev stack.

**Test shards.** `scripts/ci/test-shards.py` splits the packages under pyproject's `testpaths` into 4 groups of
about the same number of tests. A new package is picked up without editing the workflow, and the guards job fails
if any test file is left out. No extra test dependency is used.

## Upgrade test

`tests/upgrade/run.sh` checks that this version upgrades the previous version's data safely:

1. **Previous version.** It takes the latest `v*` tag. With no tag yet, it takes a fixed base: the first public
   commit (`186cef4…` on GitHub, the same tree as `78608bb` in the internal repository). It exports that tree with
   `git archive`, runs that version's `migrate` and `seed_demo` through that version's compose file, and
   `pg_dump`s the result. The previous code runs in this version's image, which works because requirements have
   only been added since the base. `UPGRADE_FROM=<ref>` picks another version.
2. **Failure case.** It runs `manage.py upgrade` with an extra migration that fails. The migration is written
   inside the container at run time and is never committed. It runs after all of this version's real
   migrations, then fails. `upgrade` must exit 2 and restore the restore point. Row counts and checksums must
   match the previous database, except for the upgrade log, its audit events and their corresponding sync
   rows. The half-made table must be gone.
3. **Success case.** It reloads the same dump, then:
   - `upgrade` must exit 0;
   - `upgrade --check` must then report the database as up to date;
   - `verify_vault --quick` must pass;
   - the started app must answer `/api/meta` with this version and `up_to_date`.

Everything runs in a separate compose project, `caseorg-upgrade-test`. It has its own database and vault volumes,
which are removed at the end. Host backup and chat-import folders are never mounted. Set `UPGRADE_TEST_KEEP=1` to
keep the work folder (dump, snapshots, upgrade result) for inspection.

## Running the same checks locally

From the repository root, with Docker running and a `.env` (your dev one, or `scripts/ci/write-env.sh` in a fresh
clone):

```sh
# guards
scripts/check-no-agent-files.sh
python3 scripts/check-boundaries.py
python3 scripts/ci/test_parser_runtime.py
python3 scripts/ci/test-shards.py 4 --check

# web
npm ci && npm run typecheck && npm run test:web

# image (the dev image; compose reuses it)
docker compose -f apps/legal/server/compose.yaml build app

# backend: one shard, as CI runs it (shards 1-4); or drop the paths to run everything.
# Use your own TEST_DB_NAME starting with test_. --no-deps uses the running dev database server.
python3 scripts/ci/test-shards.py 4 --list
docker compose -f apps/legal/server/compose.yaml run --rm --no-deps -T -e TEST_DB_NAME=test_mine app \
  python -m pytest -q -p no:logging -p no:cacheprovider --create-db $(python3 scripts/ci/test-shards.py 4 1)

# migrations
docker compose -f apps/legal/server/compose.yaml run --rm --no-deps -T app python manage.py makemigrations --check --dry-run

# upgrade test (about a minute; leaves the dev stack alone)
tests/upgrade/run.sh
```
