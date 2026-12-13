# Contributing to Kestrel Cortex / Cortex Case

## First-time setup

1. Enable the repository pre-commit hook:
   ```sh
   git config core.hooksPath .githooks
   ```
2. Copy `apps/legal/server/.env.example` to `.env` at the repository root and set local dev credentials.
3. Start the dev stack:
   ```sh
   docker compose -f apps/legal/server/compose.yaml up --build
   ```
4. Seed synthetic demo data:
   ```sh
   docker compose -f apps/legal/server/compose.yaml run --rm app python manage.py seed_demo
   ```

## Running checks

CI runs these and more on every pull request; [docs/operations/ci.md](docs/operations/ci.md) shows how to run
exactly what CI runs, including the upgrade test (`tests/upgrade/run.sh`).

- **Backend tests:**
  ```sh
  docker compose -f apps/legal/server/compose.yaml run --rm --no-deps -e TEST_DB_NAME=test_dev app python -m pytest -q -p no:logging
  ```
- **Migrations check:**
  ```sh
  docker compose -f apps/legal/server/compose.yaml exec -T app python manage.py makemigrations --check --dry-run
  ```
- **Web typecheck & build:**
  ```sh
  npm run typecheck -w apps/legal/web
  npm run build -w apps/legal/web
  ```
- **Guards & boundaries:**
  ```sh
  scripts/check-no-agent-files.sh
  python3 scripts/check-boundaries.py
  ```

## Rules

- Read `AGENTS.md`, `ARCHITECTURE.md`, and `BRANCHING.md` before opening a PR.
- Use synthetic data only. Never commit real evidence, privileged material, PII, or `.env` files.
- Classify every new Django model in `core/caseorg_core/sync/registry.py`.
- Keep migrations backward-compatible and preserve Django Q task path aliases.
- All contributions are licensed under AGPL-3.0 (see `LICENSE`).
