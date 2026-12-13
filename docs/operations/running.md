# Running Cortex Case

Run these commands from the repository root. See [backup and restore](backup-restore.md)
and the [architecture overview](../architecture/overview.md).

## Development stack

For a new checkout, follow the [local development guide](../../README.md#local-development) to set up `.env`
and start PostgreSQL, Django, the worker and Vite. The web server listens on loopback at
http://127.0.0.1:5173 by default. Set `WEB_PORT` in `.env` to change the port.

For code changes use the Docker development image and mounted source files. Check `docker compose ls`
first. A running installation may already use the default Compose project name or port. Keep a distinct
project name, loopback port, database and vault for development. Use only synthetic fixtures. For example,
with a development-only environment already configured, run the following from the repository root.

```sh
WEB_PORT=15173 docker compose -p cortex-case-dev --env-file .env -f apps/legal/server/compose.yaml up -d --no-build
docker compose -p cortex-case-dev --env-file .env -f apps/legal/server/compose.yaml restart worker
```

Django and Vite reload mounted source files. Restart the worker after Python changes and run migrations
inside the development app when the schema changes. If the image is missing or Python dependencies have
changed, run `docker compose -p cortex-case-dev --env-file .env -f apps/legal/server/compose.yaml build app`
before starting the services. This builds `caseorg-legal-server:dev`. Keep the same project name on
subsequent commands. Release packaging and the production update script are separate operations.

Run the offline document parser check against the development container from the repository root.

```sh
docker compose -p cortex-case-dev --env-file .env -f apps/legal/server/compose.yaml exec -T -w /app app \
  python -I -B - --repo /app < scripts/ci/check_parser_runtime.py
```

It checks pinned dependencies, XML protection, file detection, English and Korean PDF text, spreadsheet
readings and the queue entry points using synthetic files and a disabled database. It also fails if spaCy,
LangExtract, Docling, PaddleOCR or Paddle can be imported, because those optional engines must stay out
of the default runtime. Desktop staging
runs the same check with its bundled interpreter, including when reusing Python. On macOS the app
sends a bounded sample to the system `file` command. Other platforms use libmagic. Check **File type
detection** in Health if imports fail.

### Stage local PDF review

The PDF review packs are an opt-in development pilot for native Apple silicon macOS. They are not
bundled into releases and are disabled by default. Do not install either pack into the app environment.
Set `LAYOUT_PACK` and `OCR_PACK` to separate absolute paths in trusted, dedicated directories outside
all evidence volumes. Create both virtual environments from the same Python 3.13 base interpreter that
runs the development app and its worker:

```sh
python3.13 -m venv "$LAYOUT_PACK/venv"
python3.13 -m venv "$OCR_PACK/venv"
"$LAYOUT_PACK/venv/bin/python" -m pip install -r scripts/pdf-review/requirements-layout.txt
"$OCR_PACK/venv/bin/python" -m pip install -r scripts/pdf-review/requirements-ocr.txt
python3.13 scripts/pdf-review/stage_models.py layout "$LAYOUT_PACK"
python3.13 scripts/pdf-review/stage_models.py ocr "$OCR_PACK"
```

Set `CASEORG_PDF_LAYOUT_PACK` and/or `CASEORG_PDF_OCR_PACK` to those absolute paths in both the app
and Django Q worker environment, migrate the development DB and restart both processes. The stager
downloads only public model artifacts, pinned by revision and SHA-256. Docling provides reading order
and table structure (Heron and TableFormer); PaddleOCR provides line detection and Korean/English text
recognition. They are separate optional dependencies so default processing does not require either
runtime. Transitive package versions still need a qualified lock before any release.

The worker launches with the macOS sandbox, reads one verified and detached page, cannot access the
network, and writes only to its disposable work directory. The pilot handles PDFs up to 20 MiB and 300
pages, one active preview at a time. OCR does not deskew or rotate the image independently; positions
are relative to the displayed crop after intrinsic PDF rotation. A layout with unmatched text is not
publishable. No automatic replacement is enabled. A discarded running preview stops publishing immediately
but holds its worker slot until the subprocess exits. If a job fails, check worker availability and pack
paths, then choose **Retry preview** in the Reader. A retry queues a fresh job; it never publishes a reading.
Preview results expire after 24 hours; published readings keep their history.

With the OCR pack available, a failed or incomplete standard OCR run can retain the original's page
geometry as a review baseline, without making it searchable. Retry older failed extractions to prepare
that baseline. In synthetic qualification, Docling went from zero to four correct column-order
checks versus the stored reading and found a two-column merged header. On a rotated, cropped
and skewed bilingual scan, PaddleOCR matched five of five checked strings versus three for
Tesseract on the same raster. PaddleOCR misread a zero as `O` on the low-resolution fixture;
review numbers before publishing.

### Measure statement processing

With the development image and PostgreSQL image already on this machine, run the
[synthetic recovery rehearsal](backup-restore.md#rehearse-statement-recovery-with-synthetic-data)
with the optional workload. Use a development image that includes the Python test requirements.

```sh
CASE_DEV_IMAGE=caseorg-legal-server:dev-di tests/integration/statement-recovery.sh --with-baseline
```

The script runs the same 50-page statement through two fresh Python processes in isolated containers.
The first uses Docker's available resources. The second caps the app at two CPUs and 2 GiB of memory.
Both use the same disposable PostgreSQL service. The second profile approximates constrained hardware
and cannot qualify a native desktop installation.

Compare the two **M0 statement benchmark** records. They include versions, timings, peak memory by
process, stored payload sizes and checks of 200 amounts against their original spans. For comparable
timings, close other heavy workloads. The repeated pages test correctness and throughput on one layout.

To rehearse recovery under load, run the two-worker test separately. It uses a disposable PostgreSQL
database and temporary vault, not the running app. Allow up to 30 minutes for the queue to drain.

```sh
CASE_DEV_IMAGE=caseorg-legal-server:dev-di tests/integration/statement-recovery.sh --volume
```

This imports 500 synthetic CSV statements in five batches of 100. It repeats submissions, interrupts
a claiming process, disconnects and reconnects a temporary drive, and cancels a separate overlapping
run. It checks review counts before and after acceptance, exact amounts and citations, case isolation,
duplicate decisions and original hashes. With the rollout switches at their defaults, the local
Compose rehearsal verified all 500 originals and decisions and cancelled 99 outstanding items in
the overlapping run. The two-worker queue drained in 44.1 seconds, excluding intake and review.
This is a recovery test, not a PDF throughput or search latency benchmark.

The same benchmark test can run natively with a Python 3.13 environment built from
`apps/legal/backend/requirements.txt` plus pytest, against a disposable loopback PostgreSQL. Run the
parser preflight with that interpreter first. A staged desktop interpreter that fails the preflight is out
of date and must be restaged before it is measured or packaged.

### Check dictionary name matching

Document mention candidates use only names recorded for the current proceeding and bounded date
patterns, without any trained model. To compare spaCy phrase matching with that matcher on synthetic
English, Korean and mixed passages, run the following from the repository root.

```sh
CASE_DEV_IMAGE=caseorg-legal-server:dev-di tests/integration/mention-feasibility.sh
```

The script installs the hash-pinned spaCy set from `tests/integration/requirements-spacy-feasibility.txt`
into a temporary volume, which needs access to the package index. The comparison then runs with no
network, a read-only root and no database or vault. It fails on a mismatched offset, an installed trained
pipeline, a network attempt or a package licence outside the AGPL-3.0-compatible list. spaCy is not an
app dependency and no inference is enabled.

### Qualify local document fact extraction

Fact extraction is off by default and is not bundled into desktop or server releases. The development
pilot requires the optional `fact-extraction` extra (`pip install -e './modules/legal[fact-extraction]'`),
which pins Apache-2.0 LangExtract for its structured few-shot prompts. Install it only into the separate
Python 3.13 development runtime that runs Django and its worker, not a staged release interpreter.

Use a dedicated Ollama daemon with `OLLAMA_NO_CLOUD=1`, listening only on `127.0.0.1`. The initial
qualification target is Ollama 0.40.13 on native macOS arm64 with the Apache-2.0 `qwen3.5:4b` MLX
artifact pinned in `analysis/services/fact_model.py`. Check the installed digest using Ollama's
`/api/tags`; a different artifact or a daemon outside Django's loopback namespace is not supported.
The worker will not download weights, use an AI profile, or fall back to a remote provider.

Set `CASEORG_FACT_OLLAMA_PORT` to that daemon's port for both Django and the worker. In a development
environment configured as above, run the synthetic qualification before enabling real input:

```sh
PYTHONPATH=apps/legal/backend:core:modules/legal DJANGO_SETTINGS_MODULE=config.settings \
  CASEORG_FACT_OLLAMA_PORT=11434 python tests/integration/qualify_local_facts.py
```

The script checks synthetic English and Korean cases, including separate promise and deadline proposals.
The model can insert spaces into Korean numeric dates. Only differences in ordinary spaces within
a complete Korean month/day date (with or without a year) can be resolved to a unique source quote.
The saved text and offsets always come from that original quote. Changed wording elsewhere or an
ambiguous source match is refused. These checks do not qualify general Korean extraction or release
deployment. Setting the port does not enable processing of protected evidence unless the existing
local AI policy independently permits it.

### Enable optional evidence search

**Similar spelling:** check `python apps/legal/backend/manage.py configure_trigram_search` in a
configured development environment. It reports extension availability, installation privileges, and
index readiness. To enable it, run the command with `--install` as the database/table owner, outside
any migration transaction. Measure index size and build time in a representative test database before
enabling it on a large database. It uses concurrent GIN builds and repairs invalid indexes from interrupted
builds on retry. **Health** reports whether the optional indexes are ready. The passage index covers
the first 32,768 normalized code points of each block; ordinary keyword and literal search do not
have that cutoff. No default installation or migration installs `pg_trgm`.

**Meaning and Combined:** provision the MIT-licensed `bge-m3:latest` model in a dedicated Ollama daemon
with `OLLAMA_NO_CLOUD=1`, listening only on `127.0.0.1` in Django's network namespace. The development
pilot expects digest `7907646426070047a77226ac3e684fbbe8410524f7b4a74d02837e43f2146bab` and 1,024
dimensions. Set `CASEORG_SEARCH_OLLAMA_PORT` to that daemon's port. The app never downloads the model
or calls a remote provider. Leave the port unset to disable meaning search; ordinary search does not
require Ollama, `pg_trgm`, or `pgvector`.

Indexing starts only when you choose it from search. The pilot indexes up to 512 overlapping windows
of permitted, current evidence text per case, eight per request, and reports partial coverage. It
preserves original block offsets and excludes workbook rows. A changed reading or text hash never
reuses its stale vectors. Unusable vectors do not count toward coverage; running indexing again
rebuilds those windows without replacing usable ones. Revoked sources are excluded before ranking and
rechecked before hits are returned. The JSON vector index is disposable, not synced, and separate
from the assistant's existing retrieval index. This pilot uses exact cosine ranking; it does not
enable an approximate vector index. The settings and migration are development-only until qualified
through the release process.

### Measure evidence search at 10,000 pages

From the repository root, configure the [backend test environment](ci.md#running-the-same-checks-locally)
against a disposable PostgreSQL instance. The role needs permission to install `pg_trgm` and build indexes
in the test database. Do not use a production database server or reuse another test's database.

```sh
CASEORG_BENCHMARK_SEARCH=1 TEST_DB_NAME=test_search_volume \
  python -m pytest -q -s --create-db core/caseorg_core/search/test_search_volume.py
```

The test seeds 100 synthetic documents with 100 extracted pages each; it does not time PDF ingestion
or browser rendering. It sends 50 warm requests per language and mode through the search API:
25 narrow queries with known target pages and 25 broad queries. It checks case and grant scope,
target rank, exact references and fuzzy quote offsets. The report gives median, p95 and maximum
latency, extra fuzzy hits for narrow queries, index size and build time, and peak pytest memory.
The opt-in test requires warm p95 under two seconds in each group; it is not a CI timing gate.
Use the two-CPU, 2 GiB app profile described above for comparisons, and record the PostgreSQL locale.

On Apple Silicon Docker with that app limit and PostgreSQL 17.8 (`en_US.utf8`, libc), warm p95 was
0.22 s for English keyword, 0.28 s for English similar spelling, 0.24 s for Korean keyword and
0.23 s for Korean similar spelling. All narrow queries found their target in the top five, with no
extra fuzzy hits in these fixtures. The passage trigram index was 2.0 MiB; installing all four
trigram indexes took 0.20 s. Peak pytest memory, including corpus setup, was 243 MiB.

This benchmark does not qualify Meaning or Combined over 10,000 pages: the 512-window pilot cannot
cover that corpus. It also does not replace labelled retrieval evaluation or larger deployment
benchmarks.

### Document intelligence rollout and rollback

Set `CASEORG_DOCUMENT_INTELLIGENCE_DISABLED` to a comma-separated list in the environment of **both**
the API and worker. For Compose, set it in the installation's `.env` and recreate both containers;
restarting existing containers does not reload their environment. On a native installation, set it in
the process supervisor and restart both processes. Unknown names stop startup rather than silently
leaving a feature on. An empty list preserves current defaults; these switches do not install or opt
into optional engines.

| Switch | What stops |
|---|---|
| `tables`, `entity-matching` | New statement-row analysis or names-and-dates scans, respectively. Queued work stops; retry it after re-enabling the feature. Existing results and review decisions remain available. |
| `spreadsheet-import` | New standalone CSV/XLSX imports. Mail and archive attachments retain their original bytes and links without a spreadsheet reading. Already imported spreadsheets remain readable and can complete normal extraction. To read a spreadsheet attachment stored without a reading during the stop, import its original as a spreadsheet after re-enable. |
| `fact-extraction` | New scans, continuations and queued local fact inference. Existing proposals, decisions and citations remain accessible. |
| `similar-spelling`, `meaning-search`, `combined-search` | The named search modes, independently; a disabled mode falls back to ordinary search. The shared meaning index can be updated while either Meaning or Combined remains enabled. No index is dropped. |
| `pdf-layout`, `alternate-ocr` | New or retried previews, queued engine runs and promotion for the selected PDF engine. Existing previews can still be inspected or discarded, and earlier readings restored as a new generation. Standard PDF processing is still available. |
| `comparison` | New PDF/Word comparisons and the comparison panel's matching candidates. Saved tasks, their pinned source links and ordinary readers remain available. |

Use the [upgrade procedure](updates.md) before introducing workers that use a new schema. Bring up
compatible workers before exposing new UI actions. Start with synthetic fixtures and the optional packs
absent, then enable only qualified features for an explicit pilot in selected cases. Run bounded work
from the case: select sources for table or mention scans, continue fact scans one batch at a time, and
stop meaning indexing between requests. Cancel active document jobs from their status view and discard
unwanted PDF previews. Updating does not start a corpus-wide backfill.

For rollback, stop new submissions and pause UI traffic; drain running work or use those cancellation
controls before recreating the API and worker with the affected switch disabled. A settings change
does not interrupt work already running in an old process. If rolling a local model back, verify the
previous pinned model and matching index revision before re-enable. Rebuild disposable indexes with the
supported index commands instead of editing source data. Keep compatible readers, accepted records and
every cited reading generation. Rehearse a [coordinated database and vault restore](backup-restore.md)
on a disposable copy before production rollout; do not use database downgrade or deletion of cited
generations as a feature rollback.

Local qualification covered fresh API and worker startup on an isolated Compose network without
optional packs, an upgrade from `7143d19` including recovery from an injected migration failure, and
a separate coordinated restore with every switch disabled. The restored case retained the accepted
payment, comparison task, both cited statements and the pinned PDF reading; all restored vault blobs
passed hash verification.

On Apple Silicon, the ad-hoc-signed debug bundle passed the parser preflight and a headless packaged
watchdog test: it served the bundled web app and recovered PostgreSQL through launchd, as well as
Django and the worker, after each was stopped. A separate loopback-only run used the direct PostgreSQL
fallback, without optional packs. It upgraded a disposable profile seeded by the `7143d19` backend
with the current bundled Python and PostgreSQL, recorded a pre-upgrade restore point, and reopened a
citation to an older spreadsheet reading with its exact quote and original SHA-256 intact. The same
citation and digest survived removing and restoring the app bundle; ordinary search worked offline.

These are headless tests of runtime startup, recovery and bundle replacement, not tests of a signed
or notarized installer, Gatekeeper, the updater, or OS-level uninstall. Windows and Linux CI build
the desktop shell without a standalone bundle. Production rollout remains unqualified.

## Everyday commands

For an optional demo login, set `DEMO_USERNAME` and a unique `DEMO_PASSWORD` in the
development `.env` before starting Compose. Only run `seed_demo` in a disposable
development project. It creates a staff account or updates an existing account
with the selected name.

```sh
docker compose --env-file .env -f apps/legal/server/compose.yaml exec app python manage.py seed_demo --reset
docker compose --env-file .env -f apps/legal/server/compose.yaml exec app python manage.py makemigrations
docker compose --env-file .env -f apps/legal/server/compose.yaml logs -f app worker
docker compose --env-file .env -f apps/legal/server/compose.yaml exec app python manage.py verify_vault
docker compose --env-file .env -f apps/legal/server/compose.yaml down
```

`seed_demo --reset` removes only proceedings flagged `is_synthetic`. Reviews in those demo proceedings are removed,
including reviews of real evidence; the real evidence remains. A real proceeding's review of synthetic evidence
blocks the reset rather than deleting the real review. See [CI](ci.md#running-the-same-checks-locally)
for backend tests and web checks.

## Production startup (`compose.prod.yaml`)

Before loading real correspondence or evidence, run the hardened stack instead of the dev `runserver`/Vite stack:

1. Add non-superuser runtime credentials to `.env`:
   ```sh
   POSTGRES_APP_USER=caseorg_app
   POSTGRES_APP_PASSWORD=<strong-random-password>
   ```
2. Build and start the stack. Compose waits for the database and the one-shot upgrade job.
   The app and worker also require a healthy backup exporter.

   ```sh
   docker compose --env-file .env -f apps/legal/server/compose.prod.yaml up -d --build
   ```
3. Verify the runtime role (`NOSUPERUSER NOBYPASSRLS`) and Row-Level Security on all 5 sensitive tables:
   `review_privilegeassessment`, `review_restriction`, `documents_usegrant`, `ai_mcptoken`,
   `correspondence_mailaccount`.
   ```sh
   docker compose --env-file .env -f apps/legal/server/compose.prod.yaml exec app python manage.py setup_db_hardening --check
   ```
   The Health screen (`/api/health`) also reports `database_security` (role privileges and RLS coverage).
   Standalone SQL is in `apps/legal/server/postgres/harden.sql`.
4. Security headers: Django sets the Content-Security-Policy and the other security headers on every `/api/`
   response (`core/caseorg_core/platform/headers.py`); Nginx passes them through and sets the same policy only on
   the web app files it serves (`location /` in `apps/legal/server/nginx.conf`), so no header is sent twice. A change
   to the policy goes in both places. Use `curl -fsS -D - -o /dev/null http://127.0.0.1:<port>/api/health/live`
   and `curl -sI http://127.0.0.1:<port>/`. Each response should show one `Content-Security-Policy`.

The web container uses [Docker DNS](https://docs.docker.com/compose/how-tos/networking/) to
[refresh the app address](https://nginx.org/en/docs/http/ngx_http_upstream_module.html#server)
for both `/api/` and `/mcp`. After an app and worker restart, check `/api/health/live` through the web
port and reopen an evidence passage. This checks the route the browser uses even if Docker reassigned
the app address.

## Updating

Follow the [update guide](updates.md) for your installation. The paired TrueNAS and Mac
installation uses its own updater. The checkout-based Compose stacks use `scripts/update.sh`.

## Disconnected hearing packs

1. In **Binders**, freeze a binder edition to lock leaf ordering and exact document versions.
2. Export a **private** or **shareable** disconnected ZIP pack. Shareable packs automatically refuse privileged
   or non-shareable restricted items.
3. On an offline hearing laptop (only Python 3 required, no Docker or network):
   ```sh
   python3 verify_pack.py     # verifies every file in the pack against its SHA-256 manifest
   python3 open_reader.py     # opens the local loopback-only offline reader in your browser
   ```

## AI providers and MCP

- Configure AI providers with API keys in environment variables. Never commit secrets or store raw keys in Git.
- Cloud/hosted AI providers and `hosted_ai` MCP tokens are automatically refused:
  - items with active privilege assessments (`asserted`, `disputed`, `potential`);
  - items with non-shareable restrictions.

  The refusal comes from `review/policy.py`.
- To set up Codex, Claude Code and Hermes Agent over local stdio MCP (`python -m caseorg_core.ai.mcp_server`), see
  [mcp-setup.md](mcp-setup.md).

### Managed AI agents' folder (`AGENT_DATA_DIR`)

The command-line agents the app manages (Claude Code, Codex CLI, Gemini CLI) keep their sign-ins, settings,
caches and per-run scratch folders in `AGENT_DATA_DIR`. Both compose files set it to `/agent-data` on the
`agent_data` volume, beside the vault and never in it, so agent data is not in backups. Without the setting the
folder is `agent-data` beside `VAULT_DIR`.

- Agents refuse to start when `AGENT_DATA_DIR` is inside (or contains) the vault, the backup folder or a connected
  evidence drive. Health shows **AI agent data folder** and Settings › AI agents shows the reason.
- Older installs kept it at `VAULT_DIR/_agents`. It is moved once, the first time agent storage is used, or with
  `docker compose --env-file .env -f apps/legal/server/compose.yaml run --rm app python manage.py move_agent_data`. Sign-ins move
  with it; anything already at the new place is never overwritten (it stays in `_agents` and is listed in the log).
- Each agent runs inside a Linux Landlock sandbox (kernel feature, nothing to install): it and anything it starts
  can open only system program folders, its own home, the shared temp and cache folders, its installed versions
  and the run's scratch folder. Settings › AI agents says, per agent, how "case tools only" is enforced, or that the
  agent will not start. See [mcp-setup.md](mcp-setup.md#6-managed-agents-sandbox).

## Read-only mail connectors

- **Archive-only & read-only:** deleting or removing an imported email in the app never deletes or changes anything on
  the mail server, and a durable local archive ledger (`MailArchivedMessage`) prevents previously archived emails from
  being refetched.
- **IMAP** uses `BODY.PEEK[]` and `readonly=True` exclusively, so messages are never marked read, moved or changed on
  the mail server. Supports browsing personal and shared namespace folders, filtering by IMAP keywords/flags (or Gmail
  labels via `X-GM-LABELS`), and restricting collection to configured folders and tags.
- **Microsoft Graph** uses delegated `Mail.Read` for the signed-in mailbox and `Mail.Read.Shared` for a mailbox
  shared through Exchange. Register a public client in Microsoft Entra and enable public client flows for device
  sign-in. Enter the registration's directory and application IDs when adding the first Outlook account. Additional
  accounts can reuse the signed-in connection's registration. Microsoft Authentication Library (MSAL) handles token
  acquisition and renewal. The app also requests `User.Read` to bind the connection to the signed-in identity.
  See [Microsoft Authentication Library](https://learn.microsoft.com/en-us/entra/msal/python/getting-started/acquiring-tokens)
  and [shared folder access](https://learn.microsoft.com/en-us/graph/outlook-share-messages-folders).
- Set `CORRESPONDENCE_GRAPH_TOKEN_KEY` in the app and worker environment to a Fernet key generated inside a backend
  environment with `python -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'`.
  Keep the key with the deployment secrets. Graph access and refresh tokens are encrypted in the local database.
  IMAP and existing manual Graph connections can use their configured secret environment variable.
- Desktop installs use the local desktop secret for Graph encryption by default. To carry over an existing
  desktop connection that used a custom key, keep supplying that key in the environment or save it as
  `graph-token.key` in the desktop data folder with owner-only permissions.
- For an Entra application connection, enter the directory (tenant) ID, application (client) ID, **client secret
  value**, and exact mailbox email in Mail accounts. Cortex Case encrypts the secret and renews application access
  tokens automatically. Use **Test** to verify access to that mailbox before selecting folders. In Exchange, use
  [Application RBAC](https://learn.microsoft.com/en-us/exchange/permissions-exo/application-rbac) to scope
  application Mail.Read to the intended mailboxes. The connector uses the
  [Microsoft client credentials flow](https://learn.microsoft.com/en-us/entra/identity-platform/v2-oauth2-client-creds-grant-flow).
- A successful token request only confirms the Entra credentials. **Test** also asks Graph for folder metadata
  from the saved mailbox. If Graph denies access, the Exchange admin can run
  `Test-ServicePrincipalAuthorization -Identity <application-client-id> -Resource <mailbox-email>` and check
  for **Application Mail.Read** with **InScope = True**. When setting up Application RBAC, use the service
  principal object ID from **Enterprise applications**, and preview the recipient filter to confirm it matches
  exactly the intended mailbox. Unscoped Entra grants and Exchange-scoped grants are additive. The Exchange
  test bypasses the permissions cache, so Graph can take longer to reflect a change. See
  [Microsoft's scope and authorization checks](https://learn.microsoft.com/en-us/exchange/permissions-exo/application-rbac#testing-authorization).
- Each Graph connection is owned by the signed-in app user and selects folders from one mailbox. Use a separate
  connection for each additional mailbox. Folder sync follows Graph's folder-scoped delta pages and saves new mail
  to the Correspondence Inbox for later case assignment. Cursor checkpoints survive a failed page.
- Preview follows pages throughout the selected folder. Text search reads the subject, sender and body within
  that folder. Imports check required categories before requesting the original MIME and attachments. The Django Q
  worker checks enabled automatic connections every 15 minutes.
- Run `python manage.py review_legacy_mail_filing` to list mail with historical Evidence labels or conflicting
  placements for review. The report prints labels and current areas. Existing files, aliases and recorded evidence
  uses stay available for review.

## Court & trial calendar sync

- One-way push (`modules/legal/caseorg_legal/court_calendar/`) of **court and trial dates only** (trials, pre-trial
  conferences, application hearings, and court-ordered compliance deadlines — never evidence, correspondence, factual
  chronology, or privileged notes).
- Supports **Microsoft 365 / Outlook (Graph `Calendars.ReadWrite`, including shared mailboxes)**, **CalDAV (Apple
  iCloud, Fastmail, Nextcloud)**, and one-click **`.ics` export**.
- Users can load calendars from the server and choose a default target calendar per account plus an optional per-case
  override. Credentials stay in server environment variables (`secret_env_var`).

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
3. Recreate the containers: `docker compose --env-file .env -f apps/legal/server/compose.yaml up -d app worker`.

Keep an export folder in place until its attachments have finished importing in the background.
`compose.prod.yaml` does not mount an import folder yet.

## Speech models (voice-note transcripts)

Transcripts of voice notes are made by a Whisper model on the server itself (`faster-whisper`); sound is never sent
anywhere. Models are not in the image: one is downloaded from Hugging Face when someone presses **Download** under
Settings › Local AI: speech, and at no other time. Only the `worker` needs internet access for that, once per model.

- Models are kept in `SPEECH_MODELS_DIR`. Both compose files set it to `/models` on the `speech_models` volume, outside
  the vault (and so outside backups; a model can always be downloaded again). Without the setting the folder is
  `speech-models` beside `VAULT_DIR`. A folder inside the vault is refused.
- For a server that is never online, copy a model's files (`config.json`, `model.bin`, `tokenizer.json`,
  `vocabulary.*`) into `<SPEECH_MODELS_DIR>/faster-whisper/<name>/` and press **Check the folder**.
- Transcribing runs on the CPU in the `worker`, one file at a time. The larger models need a few GB of memory
  while they run (not measured for this app yet).

## External programs and fonts

OCR (Tesseract, OCRmyPDF with Ghostscript), Word → PDF (LibreOffice), Pandoc, qpdf and the PostgreSQL backup tools
(`pg_dump`, `pg_restore`) are separate programs. The server image installs them; a desktop install may bundle some
and find the others on the computer. The app finds each one (`core/caseorg_core/platform/tools.py`) in this order:

1. `CASEORG_TOOL_<NAME>`: the full path to that program, for example
   `CASEORG_TOOL_SOFFICE=/Applications/LibreOffice.app/Contents/MacOS/soffice`. Names: `SOFFICE`, `TESSERACT`,
   `OCRMYPDF`, `GS`, `QPDF`, `PANDOC`, `PG_DUMP`, `PG_RESTORE`. If it is set but wrong, the tool counts as not
   installed; the app does not look elsewhere.
2. `CASEORG_TOOLS_DIR` (setting `TOOLS_DIR`): a folder of bundled programs, `<folder>/<name>` or
   `<folder>/bin/<name>`.
3. `PATH`.
4. The usual install places: the LibreOffice and Postgres.app bundles on macOS, Homebrew (`/opt/homebrew/bin`,
   `/usr/local/bin`), `/usr/lib/libreoffice`, and `Program Files` on Windows.

What was found is remembered until the next **Check again** on the Health screen, which searches again and shows
each program's path and version, or "Not installed" and what stops working without it. OCR, Word → PDF, Pandoc
and qpdf are optional: without them files still import, and a file that needs the missing program is marked
**Needs review** with the reason ("LibreOffice is not installed on this computer …"). Install the program, then
**Retry** the file from Health. Word drafts still export to PDF from their text; freezing a Word revision needs
LibreOffice.

PDFs the app makes (chat exhibits and reports, email reading copies, binder indexes, notes, analysis exports) use
fonts shipped in `core/caseorg_core/platform/fonts/`, not the computer's: DejaVu Sans (regular, bold, oblique) and
DejaVu Sans Mono, and Noto Sans CJK KR (regular, bold) cut down to Latin, all of Hangul, kana and about 6,900 common
Han characters (14 MB together). Han characters outside that set print as empty boxes, like emoji. A missing font
file stops the PDF with an error naming the file; it never quietly falls back to a font without Korean.
`scripts/subset-cjk-font.py` rebuilds the Korean subset. Licences: `LICENSE-DejaVu.txt` (Bitstream Vera) and
`LICENSE-NotoSansCJK-OFL.txt` (SIL Open Font License 1.1) beside the fonts.

## Acceptance checks

The browser walk-through is `tests/acceptance/acceptance.mjs`. It uses Playwright, runs from the host
against the running stack, and uses synthetic data only; the comment at its top says how to run it.

The document intelligence M7 walk-through uses a freshly migrated disposable database and vault.
Install `apps/legal/backend/requirements-dev.txt` in the test environment. With that stack configured,
set `DEMO_USERNAME` and `DEMO_PASSWORD` to test-only values, `BASE` to the loopback frontend URL, and
`M7_FIXTURE` to an absolute path in the scratch directory. Use the same Playwright setup as above
(`CHROMIUM_PATH` is optional).

```sh
python apps/legal/backend/manage.py shell < tests/acceptance/seed-document-intelligence-m7.py
node tests/acceptance/document-intelligence-m7.mjs
```

The script follows a timeline source, comparison task, and payment, then verifies reviewed allocation
and undo, a reference recheck after import, and navigation to a pinned comparison reading. Start
with a fresh disposable stack each time; the walk-through records decisions and imports evidence.
