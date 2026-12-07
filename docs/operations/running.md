# Running Case Organizer

How to start, use and check the stack. Backups are in [backup-restore.md](backup-restore.md). How the parts fit
together is in [../architecture/overview.md](../architecture/overview.md).

## Development stack (`compose.yaml`)

`docker compose up --build` starts `db`, `app` (Django `runserver`), `worker` (Q2) and `web` (Vite).
Open http://127.0.0.1:5173; set `WEB_PORT` in `.env` to change it. Only the web port is published, and only on
loopback. Copy `.env.example` to `.env` first.

## Everyday commands

```sh
docker compose run --rm --no-deps app python -m pytest -q     # backend tests
cd web && npm install && npm run typecheck                    # UI type-check (host)
docker compose exec app python manage.py seed_demo --reset    # rebuild synthetic data only
docker compose exec app python manage.py makemigrations       # after model changes
docker compose logs -f app worker                             # follow logs
docker compose exec app python manage.py verify_vault         # check every vault file against its SHA-256
docker compose down                                           # stop (data is kept)
```

`seed_demo --reset` removes only proceedings flagged `is_synthetic`. Real records are never touched.

## Production startup (`compose.prod.yaml`)

Before loading real correspondence or evidence, run the hardened stack instead of the dev `runserver`/Vite stack:

1. Add non-superuser runtime credentials to `.env`:
   ```sh
   POSTGRES_APP_USER=caseorg_app
   POSTGRES_APP_PASSWORD=<strong-random-password>
   ```
2. Start the stack in three steps:
   1. PostgreSQL;
   2. migrations, the cache table and database hardening, run as the database owner role;
   3. Gunicorn, the Q2 worker and Nginx (Nginx bound strictly to `127.0.0.1`).

   ```sh
   docker compose -f compose.prod.yaml up -d --wait db
   docker compose -f compose.prod.yaml --profile migrate run --rm migrate
   docker compose -f compose.prod.yaml up -d --build app worker web
   ```
3. Verify the runtime role (`NOSUPERUSER NOBYPASSRLS`) and Row-Level Security on all 5 sensitive tables:
   `review_privilegeassessment`, `review_restriction`, `documents_usegrant`, `ai_mcptoken`,
   `correspondence_mailaccount`.
   ```sh
   docker compose -f compose.prod.yaml exec app python manage.py setup_db_hardening --check
   ```
   The Health screen (`/api/health`) also reports `database_security` (role privileges and RLS coverage).
   Standalone SQL is in `deploy/postgres/harden.sql`.

## Updating

Run `scripts/update.sh`. It upgrades the database only when needed, behind an automatic restore point, and
restores it if anything fails. See [updates.md](updates.md).

## Disconnected hearing packs

1. In **Binders**, freeze a binder edition to lock leaf ordering and exact document versions.
2. Export a **private** or **shareable** disconnected ZIP pack. Shareable packs automatically refuse privileged
   or non-shareable restricted items.
3. On an offline hearing laptop (only Python 3 required, no Docker or network):
   ```sh
   python3 verify_pack.py     # verifies every file in the pack against its SHA-256 manifest
   python3 open_reader.py     # opens the local loopback-only offline reader in your browser
   ```

## AI providers and stdio MCP

- Configure AI providers with API keys in environment variables. Never commit secrets or store raw keys in Git.
- Cloud/hosted AI providers and `hosted_ai` MCP tokens are automatically refused:
  - items with active privilege assessments (`asserted`, `disputed`, `potential`);
  - items with non-shareable restrictions.

  The refusal comes from `review/policy.py`.
- To set up Codex, Claude Code and Hermes Agent over local stdio MCP (`python -m ai.mcp_server`), see
  [mcp-setup.md](mcp-setup.md).

## Read-only mail connectors

- **IMAP** uses `BODY.PEEK[]` exclusively, so messages are never marked read, moved or changed on the mail
  server.
- **Microsoft Graph** needs only the read-only `Mail.Read` scope.
- Mail credentials and OAuth tokens go in environment variables, referenced by name. Raw secrets are never
  stored in the database or committed to Git.

## Chat import folder

Chat exports can be read from a folder on the host instead of uploaded: exports over the 512 MB upload cap, and
whole unzipped export folders whose other files become linked attachments.

1. Set the host folder in `.env` (see `apps/legal/server/.env.example`):
   ```sh
   CHAT_IMPORT_HOST_DIR=/Volumes/Evidence/chat-exports
   ```
   Without it, `compose.yaml` uses `imports/` at the repository root (git-ignored).
2. `compose.yaml` mounts that folder **read-only** at `/imports` in `app` and `worker`, and sets
   `CHAT_IMPORT_DIRS=/imports`. `CHAT_IMPORT_DIRS` takes colon-separated absolute paths; empty turns path import
   off. The app opens only regular files inside these folders (symlinks are refused) and copies what it imports into the
   vault.
3. Recreate the containers: `docker compose up -d app worker`.

Keep an export folder in place until its attachments have finished importing in the background.
`compose.prod.yaml` does not mount an import folder yet.

**First start after adding chat import:** the image needs two new Python packages (`regex`, `tzdata`), and the
database needs the migrations `chats 0001`, `documents 0006`, `extraction 0004` and `review 0003`. Rebuild with
`docker compose up -d --build app worker`; the dev `app` container runs `migrate` on start. `scripts/update.sh`
does both ([updates.md](updates.md)).

## Acceptance checks

The browser walk-through is `tests/acceptance/acceptance.mjs`. It uses Playwright, runs from the host
against the running stack, and uses synthetic data only; the comment at its top says how to run it.
