# How Cortex Case works

A map of the running system: what each component does and what rules the code enforces.

## 1. Components

```
Browser (React SPA)
   │  same-origin /api/… (session cookie + CSRF)
   ▼
web: Vite dev server (dev) / Nginx with SPA fallback + CSP (prod)    web/vite.config.ts, web/nginx.conf
   │  proxies /api
   ▼
app: Django 5.2 + DRF (runserver in dev, Gunicorn in prod)      server/config/, 18 feature apps
   │                        │
   ▼                        ▼
db: PostgreSQL 17           vault volume: content-addressed files    server/documents/vault.py
   ▲                        ▲
   │                        │
worker: Django Q2 qcluster (ORM broker, same database)  — OCR, extraction, chat parsing, reconciliation
   └─ external tools: tesseract, ocrmypdf (ghostscript, qpdf), LibreOffice (soffice), pandoc
```

| Component | Where | Notes |
|---|---|---|
| SPA | `web/src/` (React 19, antd, react-pdf, SuperDoc, TipTap, CodeMirror) | One folder per screen in `features/`; shared shell, API client and readers in `shared/`. Routes: `/c/:code/…` per proceeding, `/inbox`, `/health` (`web/src/App.tsx`). |
| API | `server/config/urls.py` | Everything under `/api/`. Core routes are in `config/urls.py`; each feature app owns `<app>/urls.py`. |
| Auth | `server/core/views.py`, `REST_FRAMEWORK` in `config/settings.py` | Django session login. `IsAuthenticated` is the default for every route; only session, login and `health/live` are open. |
| Worker | `Q_CLUSTER` in `config/settings.py`, `server/extraction/jobs.py` | Django Q2 with the ORM broker, so PostgreSQL is the only queue. The timeout is under the retry window, so a live task is never leased twice. |
| Database | `compose.yaml` (`pgvector/pgvector:0.8.1-pg17`) | Uses PostgreSQL full-text search (GIN indexes), Row-Level Security on sensitive tables, sequences and triggers. Embeddings are stored as JSON, not pgvector. |
| Vault | `server/documents/vault.py` | `blobs/ab/cd/<sha256>`, mode 0444, written once and never deleted by the app. Uploads spool in `tmp/`. |
| Tools | `server/Dockerfile` | Installed in the image, so the host needs only Docker. The Health screen reports their versions (`core/views.py`). |

## 2. Django apps

| App | Responsibility |
|---|---|
| `core` | Sign-in, health and coverage, `verify_vault`, Row-Level Security + `setup_db_hardening` |
| `cases` | Proceedings, parties, pleading versions and paragraphs, claims, positions |
| `documents` | Import, immutable vault, evidence items, acquisitions, use grants; `scope.py` gates every evidence read |
| `extraction` | Background OCR and text extraction runs. Blocks are published only when a whole run succeeds, and older generations are kept. |
| `review` | Evidence Inbox, import batches, relevance, privilege, restrictions, tags; **`policy.py` is the canonical access policy** |
| `citations` | Immutable source anchors (page, region or section) into a pinned extraction run |
| `arguments` | Evidence uses and arguments per claim or factual proposition |
| `authorities` | Case law, paragraph pinpoints, and where each pinpoint is used |
| `chronology` | Events, competing accounts, roles, relations, links to claims |
| `analysis` | Legal elements, factual propositions, incidents, inference steps, graph views |
| `drafts` | Notes and Word drafts, immutable revisions, source links, derived restrictions, PDF export |
| `binders` | Case aliases, binders, editions (draft/frozen), court exhibits, disconnected hearing packs |
| `correspondence` | Email import (EML/MBOX/MSG), read-only IMAP/Graph connectors, MIME families, threading, safe HTML |
| `chats` | Chat exports (WhatsApp `.txt`/`.zip`, SMS Exporter `.txt`): upload or import-folder intake, format profiles, one parse generation per settings change, message reads, "Show in original" |
| `search` | One search service. Other apps register providers in their `apps.py` (`search/providers.py`). |
| `tasks` | Proceeding-scoped tasks with backlinks to any record |
| `ai` | Provider adapters, hybrid embeddings, durable snippets, scoped stdio MCP server, revocable MCP tokens |
| `research` | Case-law lookup through A2AJ. Off by default; sends only what you typed, and logs every request. |

## 3. A request, end to end

1. The SPA calls `/api/proceedings/<code>/…` with the session cookie (`web/src/shared/api.ts`).
2. The proxy (Vite or Nginx) forwards it to Django. DRF checks that you are signed in.
3. The view resolves the proceeding by its code. Records are addressed as proceeding + case-local id, so an id
   from one proceeding can't open another's record.
4. Any evidence read (list, detail, bytes, text, search, coverage) goes through `documents/scope.py`, which
   applies `review/policy.py` for the proceeding in the URL.
5. File bytes are streamed from the vault with Range support (`documents/files.py`).

## 4. Data rules the code enforces

| Rule | Where |
|---|---|
| Vault bytes are content-addressed, written once, read-only, and never deleted. `verify_vault` proves it after a restore. | `documents/vault.py`, `core/management/commands/verify_vault.py` |
| A proceeding sees an item only through an **approved UseGrant** on one of its acquisitions. Grants hang off acquisitions, never off bytes, so de-duplicated files never widen access. | `documents/models.py`, `review/policy.py` rule (a) |
| Inbox material has no grant, so it is invisible in every proceeding until it is assigned. | `review/policy.py` rule (d) |
| **Sealed** material is denied to every destination except the explicit `review` destination. | `review/policy.py` rule (e) |
| **Privilege** is your own "not for court" tag on one item; an email and each attachment are tagged separately. It never hides anything from you. It is refused by `export_shared` (shareable binders, court exhibits) and `hosted_ai`. | `review/policy.py` rule (c), `privilege_block` |
| Privilege assessments and review decisions are **append-only**: a change is a new row that supersedes the old one. | `review/models.py` |
| A filed pleading version is never edited. An amendment `supersedes` it, and the old paragraphs stay linked. | `cases/models.py` |
| Each draft save is an immutable revision whose bytes are in the vault. A stale save becomes a `conflict_of` branch, never an overwrite. | `drafts/models.py`, `drafts/services.py` |
| A note takes on its sources' restrictions. If a source stops being permitted, the note leaves that proceeding's search and its quotes are masked until you approve. | `drafts/` (DerivedUseApproval) |
| A frozen binder edition can't be changed. The service refuses, and a PostgreSQL trigger rejects any write. | `binders/models.py`, `binders/migrations/0002_frozen_edition_guard.py` |
| Anchors are immutable and point into a pinned extraction run, so citations keep resolving after a re-extraction. | `citations/models.py`, `extraction/models.py` |
| A chat export has three layers. (1) The **original** is an ordinary evidence item (`DocumentVersion` kind `chat`), stored before any parsing. (2) Each **parse generation** is an `ExtractionRun` with one `SourceBlock` and one `ChatMessage` per message, a `CHAT_JSONL` rendition in the vault, and a `ChatParseSettings` row freezing the profile spec, timezone, date order and owner it used. A settings change queues a new generation; older ones are kept. (3) **User overlays** (`ParticipantMapping` for now) point at these rows and never rewrite them. | `chats/models.py`, `chats/services/parse.py` |
| Every chat message records its line range, half-open byte range (in the chat text file; the zip member for a zip), timestamp text as written and the SHA-256 of those bytes. | `chats/parsers/engine.py` |
| Every chat read (list, detail, messages, original lines, preview, settings, timeline, density, search, saved views, clock) resolves the export through `documents/scope.py` for the proceeding in the URL. | `chats/api.py`, `chats/api_timeline.py` |
| The side-by-side timeline merges the chosen chats into one stream ordered by `(at, column, seq)`, where `at` = `sent_at` + the chat's clock offset. Pages are keyset queries per chat on the `(run, sent_at, seq)` index, merged in the server; the browser groups the stream into shared rows (`timeline/rows.ts`). A clock correction (`ChatSource.clock_offset_seconds`) changes only displayed times; each change is logged in the append-only `ClockCorrection`. Saved views are `ChatTimelineView` rows per proceeding. | `chats/services/timeline.py` |
| Sync classes: `ChatSource` and `ParticipantMapping` are mutable; `ChatParseSettings`, `ChatParticipant` and `ChatMessage` are derived and kept. | `sync/registry.py` |

Policy destinations: `ui`, `review`, `local_ai`, `hosted_ai`, `export_private`, `export_shared`
(`review/policy.py`). Nothing is cached: each call reads the current grants, assessments and restrictions.

## 5. Background work

- **Extraction:** importing a document version queues `extraction.jobs.run_extraction`. It runs pdfplumber,
  OCR through ocrmypdf/tesseract, Word through LibreOffice, and email parsing. Results are published
  atomically.
- **Chat parsing:** `run_extraction` hands versions of kind `chat` to `chats.services.parse.run_chat`. It reads
  the original (a zip's chat member in memory, with entry, size and ratio caps; never extracted to disk), picks
  the format profile by structure score unless one is set, parses, and publishes messages, participants, settings
  and the `CHAT_JSONL` working copy in one transaction. Ambiguous date order, a count mismatch, unread timestamps
  or no messages leave the run in `needs_review`.
- **Format profiles:** built-in profiles are plain data (`chats/parsers/profiles.py`): `lines` (WhatsApp) or
  `blocks` (SMS Exporter) layouts written as templates of bounded named pieces, plus raw marker patterns. All
  patterns run through the `regex` package with a 50 ms per-line timeout (`chats/parsers/patterns.py`), and a
  timeout counts as no match. Date order, timezone and daylight-saving handling are in `chats/parsers/dates.py`.
- **Chat attachments:** a folder import queues `chats.services.imports.import_companions`, which stores each other
  file in the folder as its own item (`FamilyLink`, role attachment) and then queues a re-parse. Path imports
  accept only regular files and folders inside `CHAT_IMPORT_DIRS`; symlinks and special files are refused.
- **Reconciler:** a Q2 schedule created by a migration (`extraction/migrations/0002_reconcile_schedule.py`)
  re-queues stuck runs and cleans `vault/tmp/*.part`.
- **Embeddings:** reindexing runs on request. It uses a local Ollama or OpenAI-compatible endpoint, or a
  deterministic offline hash fallback (`ai/services/embeddings.py`).

## 6. AI and MCP boundary

- Provider profiles (`ai/models.py` `AiProfile`) name an environment variable for the key; raw keys are
  never stored. A provider is either `local_ai` (on this machine) or `hosted_ai` (leaves the machine).
- Every AI tool call, through the in-app Q&A or the stdio MCP server (`python -m ai.mcp_server`), runs one of
  7 scoped tools in `ai/services/tools.py` and is checked by `review/policy.py` for the token's or
  profile's destination.
- MCP tokens are hashed, revocable, can expire and can be pinned to one proceeding.
- Setup: [operations/mcp-setup.md](../operations/mcp-setup.md).

## 7. Outbound network

The app works offline. It reaches the network only through:
- case-law research (A2AJ, off by default);
- mail connectors you configure (IMAP `BODY.PEEK[]`, Graph `Mail.Read`, both read-only);
- hosted AI providers you configure, where the policy refuses privileged and non-shareable items.

Legislation downloads (Justice Canada's files on GitHub, and Ontario and BC laws one at a time) run only when
the user clicks, and send nothing about a case. CanLII is never contacted. Every research host, switch, log and
rate guard is listed in [legal-research.md](legal-research.md).

## 8. Deployment

- **Dev:** `apps/legal/server/compose.yaml` runs `runserver` and Vite on `127.0.0.1:5173`.
- **Prod:** `apps/legal/server/compose.prod.yaml` runs Gunicorn and Nginx, a non-superuser database role and Row-Level
  Security, on loopback only.

See [operations/running.md](../operations/running.md).
