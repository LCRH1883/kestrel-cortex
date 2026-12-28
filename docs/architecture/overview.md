# How Cortex Case works

A map of the running system: what each component does and what rules the code enforces.

## 1. Components

```
Browser (React SPA)
   │  same-origin /api/… (session cookie + CSRF)
   ▼
web: Vite dev server (dev) / Nginx with SPA fallback + CSP (prod)    apps/legal/web/vite.config.ts, apps/legal/server/nginx.conf
   │  (Django sets the same CSP and security headers on every /api response: platform/headers.py)
   │  proxies /api
   ▼
app: Django 5.2 + DRF (runserver in dev, Gunicorn in prod)      apps/legal/backend/config/
   │                        │
   ▼                        ▼
db: PostgreSQL 17           vault volume: content-addressed files    core/caseorg_core/documents/vault.py
   ▲                        ▲
   │                        │
worker: Django Q2 qcluster (ORM broker, same database)  — OCR, extraction, chat parsing, reconciliation
   └─ external tools: tesseract, ocrmypdf (ghostscript, qpdf), LibreOffice (soffice), pandoc
```

| Component | Where | Notes |
|---|---|---|
| SPA | `apps/legal/web/src/App.tsx` | Routes include `/c/:code/…`, `/inbox` and `/health`. Screens live in `core/web/src/features/` and `modules/legal/web/src/features/`. The shell, HTTP client and readers live in `shared/`. |
| Desktop standalone serving | `config/settings.py`, `platform/desktop_config.py`, `platform/spa.py`, `platform/desktop_server.py`, `manage.py serve_desktop` | `CASEORG_MODE` (`desktop` \| `server`), `DATA_DIR` (derives `VAULT_DIR`, `BACKUP_DIR`, `AGENT_DATA_DIR`, `RESTORE_POINT_DIR`), `PUBLIC_URL`, `BASE_PATH`, `TIME_ZONE`, and `CASEORG_WEB_DIST_DIR` (enables WhiteNoise for built SPA assets + a fallback `index.html` view that returns 404 for missing static assets and keeps `SecurityHeadersMiddleware` headers). `manage.py serve_desktop` runs Waitress on `127.0.0.1:<port>` and emits a single JSON readiness line on stdout. |
| Desktop shell (Tauri 2) | `apps/legal/desktop/` (`src-tauri/src/{config,supervisor,launchd,support,updater,lib}.rs`, `splash/index.html`) | Native Cortex Case desktop shell (`com.kestrelcortex.case`, binary `cortex-case`). Manages OS-native `DATA_DIR` and `0600` `desktop-secrets.json`, supervises bundled PostgreSQL (on macOS as a per-user launchd job, `com.kestrelcortex.case.postgres.<port>`, so launchd restarts it and the system log records who stopped it; the watchdog copies that into `desktop.log`), `manage.py upgrade`, `serve_desktop`, and `qcluster` (or attaches to `CASEORG_DESKTOP_DEV_URL`), enforces single-instance launch, scopes IPC capabilities strictly to loopback origins, provides signed in-app updates (`tauri-plugin-updater`), and creates logs-only support bundles. |
| Sharing on the network (desktop) | `apps/legal/desktop/src-tauri/src/network/`, `src/supervisor/share.rs`, `platform/{network_share,network_identity}.py`, `core/web/src/features/settings/share*` | Off by default. The shell listens on the local network (TLS 1.3, both sides' certificates pinned by SHA-256; peers with a public address are dropped) and passes raw bytes to a **second** Django process on `127.0.0.1` (`serve_desktop` with `CASEORG_NETWORK_SHARE=1`). There no request counts as local, and `NetworkShareMiddleware` refuses whole prefixes (`/mcp`, `/api/setup`, `/api/sync`, `/api/settings`, `/api/ai`, mail accounts) except listed paths, so a new endpoint under one is closed by default. A computer gets on the list with a one-time invite code. The other computer shows the app in a private window (`shared-<id>`) that has no desktop commands. The main process stays loopback-only. |
| API | `apps/legal/backend/config/urls.py` | Django mounts the REST routes under `/api/` and the MCP endpoint at `/mcp`. |
| Auth & first-run setup | `platform/views.py`, `platform/setup_views.py`, `REST_FRAMEWORK` in `config/settings.py` | Django session login. `IsAuthenticated` is the default for every route; only session, login, `health/live`, `meta`, and first-run `GET/POST /api/setup` (loopback-only unless `CASEORG_SETUP_ALLOW_REMOTE=1`, 403 once any user exists) are open. `GET /api/auth/session` includes `needs_setup` so the web app shows `SetupWizardPage` before an owner account exists. |
| Account protection (server edition) | `platform/{two_step,session_limits,api_protection,access}.py`, `shared/ui/src/session/` | Optional two-step sign-in (TOTP): `POST /api/auth/login` answers 400 `code_required` until the same request also carries a `code`, so there is no half-signed-in state. `SessionLimitsMiddleware` ends browser sessions after the chosen idle time or longest length; the web app warns first and covers the screen. Bearer tokens (sync, MCP), the desktop app and sessions from before the update are left alone. `access.can(actor, action, case)` is the one place that says who may act; `cases.Membership` is an unread placeholder for several users. |
| Worker | `Q_CLUSTER` in `config/settings.py`, `core/caseorg_core/extraction/jobs.py` | Django Q2 with the ORM broker, so PostgreSQL is the only queue. The timeout is under the retry window, so a live task is never leased twice. |
| Database | `compose.yaml` (`pgvector/pgvector:0.8.1-pg17`) | Uses PostgreSQL full-text search (GIN indexes), Row-Level Security on sensitive tables, sequences and triggers. Embeddings are stored as JSON, not pgvector. |
| Vault | `core/caseorg_core/documents/vault.py` | Isolated per-case directories `cases/<storage_key>/blobs/ab/cd/<sha256>` (plus `inbox/blobs/ab/cd/<sha256>` for unassigned Evidence Inbox staging and legacy `blobs/` before `migrate_case_vaults`), mode 0444, written once. Uploads spool in `tmp/`. |
| Tools | `build/legal/Dockerfile`, `core/caseorg_core/platform/tools.py` | Installed in the image, so the host needs only Docker. Code never runs a bare program name: the platform layer's tool finder resolves each one (override, bundled folder, `PATH`, usual install places) and the Health screen shows what it found (`platform/tool_health.py`). OCR and Word → PDF are optional. |
| Fonts | `core/caseorg_core/platform/fonts/` | PDFs are drawn with bundled DejaVu and a Korean subset of Noto Sans CJK, through `font_path()`, never the computer's font folders. |

## 2. Django apps

Core apps live in `core/caseorg_core/` and legal apps in `modules/legal/caseorg_legal/`.
The Django project lives in `apps/legal/backend/config/`.

| App | Responsibility |
|---|---|
| `core` | Sign-in, health and coverage, `verify_vault`, Row-Level Security + `setup_db_hardening` |
| `cases` | Proceedings (a label is all a case needs; codes are generated and earlier codes kept as aliases), parties, people details (contact details, addresses, links), party groups, the parties on each side of a claim, linked cases, pleading versions and paragraphs, claims, positions |
| `documents` | Import, immutable vault, evidence items, acquisitions, use grants; `scope.py` gates every evidence read |
| `extraction` | Background OCR and text extraction runs. Blocks are published only when a whole run succeeds, and older generations are kept. |
| `review` | Evidence Inbox, import batches, relevance, privilege, restrictions, tags; **`policy.py` is the canonical access policy** |
| `citations` | Immutable source anchors (page, region or section) into a pinned extraction run |
| `arguments` | Evidence uses and arguments per claim or factual proposition |
| `authorities` | Case law, paragraph pinpoints, and where each pinpoint is used |
| `chronology` | Events, competing accounts, roles, relations, links to claims |
| `analysis` | Legal elements, factual propositions, incidents, inference steps, graph views |
| `drafts` | Notes and Word drafts, immutable revisions, source links, derived restrictions, PDF export, the check of each citation against its source (`citation_check.py`, comparing words with `citations/quote_compare.py`), and putting the source's words or page back (`citation_fix.py`, `citations/quote_repair.py`) |
| `people` (legal) | Lawyers, witnesses and other people around a case (`CaseRole`), with who a lawyer acts for and from/until dates; parties to the claim stay in core `ProceedingParty` |
| `relief` (legal) | Relief sought (`R1`, `R2`…), general or linked to claims, its parties, and each party's response |
| `intake` (legal) | Our pleading drafts built from the case (Form 1, and Form 2/4 responses answering a served pleading), record filing, suggestions read from a pleading |
| `register` (legal) | Court documents, version history, procedural events, paragraph comparisons and amendment review |
| `court_calendar` (legal) | Court dates and calendar exports |
| `applications` (legal) | Applications, their requests, hearings and orders; respondents chosen as parties or groups |
| `binders` | Case aliases, binders, editions (draft/frozen), court exhibits, disconnected hearing packs |
| `correspondence` | Email import (EML/MBOX/MSG), read-only IMAP/Graph connectors, MIME families, threading, safe HTML |
| `chats` | Chat exports (WhatsApp `.txt`/`.zip`, SMS Exporter `.txt`): upload or import-folder intake, format profiles, one parse generation per settings change, message reads, "Show in original" |
| `search` | One search service. Other apps register providers in their `apps.py` (`search/providers.py`). |
| `tasks` | Proceeding-scoped tasks with backlinks to any record |
| `ai` | Provider adapters, async Q&A via Django Q (`enqueue_question` / `run_question_task` + polling), hybrid embeddings, durable snippets, scoped stdio and Streamable HTTP (`/mcp`) MCP server, revocable MCP tokens, sandboxed managed CLI agent runs (`AgentRun`, `AgentEvent`, `agent_registry.py`, `agent_runner.py`), append-only per-run privilege overrides (`AgentPrivilegeOverride`), and the human-reviewed agent proposals queue (`Proposal`, plugin handler registry in `ai/services/proposals.py`, `propose_*` MCP write tools, REST accept/edit/reject API) |
| `audit` | The activity log: one append-only `AuditEvent` per thing someone did (sign-ins, imports, exports, privilege and restriction changes, use grants, AI requests, backups, updates, settings). Settings → Activity log lists it, staff only |
| `research` | Case-law lookup through A2AJ. Off by default; sends only what you typed, and logs every request. |
| `legislation` | Legislation imports, section notes and references |
| `lawcite` | Citation formatting, tables of authorities and research memos |
| `sync` | [Replica identities, label blocks and two-way sync](sync-ids-and-labels.md) |

The standalone `ai/services/identifier_candidates.py` extractor finds conservative email, labelled phone,
invoice-reference, single-line address and labelled amount candidates with exact source offsets. Amounts are
not parsed or assigned a currency or transaction meaning. It refuses oversized, non-NFC or overly prolific blocks
without partial results. It does not validate identities or access evidence itself: callers must provide scoped,
permitted text. A read-only preview in a completed name-and-date scan processes one permitted source block at a
time; it does not persist candidates or create review decisions. A separate email participant list uses the
scanned version's structured headers and unique verified case email identifiers, never names found in the text.

## 3. A request, end to end

1. The SPA calls `/api/proceedings/<code>/…` with the session cookie (`shared/api-client/src/api.ts`).
2. The proxy (Vite or Nginx) forwards it to Django. DRF checks that you are signed in.
3. The view resolves the proceeding by its code. Records are addressed as proceeding + case-local id, so an id
   from one proceeding can't open another's record.
4. Any evidence read (list, detail, bytes, text, search, coverage) goes through `documents/scope.py`, which
   applies `review/policy.py` for the proceeding in the URL.
5. File bytes are streamed from the vault with Range support (`documents/files.py`).

## 4. Data rules the code enforces

| Rule | Where |
|---|---|
| Vault bytes are content-addressed, written once, read-only, and isolated per case (`cases/<storage_key>/blobs/...`, plus `inbox/blobs/...` for unassigned intake). Erasing a trashed case deletes only that case's vault directory; copies sent to other cases remain independent, and an item it owns that another case still uses is handed to that case with its files first (`documents/ownership.py`). Labels repeat between cases, so a lookup by label always names its case (`scope.find_item`, `scope.item_or_404`) or is refused. `verify_vault` proves vault integrity after a restore, and `migrate_case_vaults` migrates pre-isolation shared vaults idempotently: it splits an item cases still share only when the other case has nothing recorded against it, and lists the rest as still shared (`documents/shared_split.py`). | `documents/vault.py`, `documents/transfer.py`, `core/management/commands/verify_vault.py`, `documents/management/commands/migrate_case_vaults.py` |
| **Storage volumes (evidence drives).** `Blob.volume` says where a blob's bytes live: empty = the main vault, else a `StorageVolume` (local to the machine, known by the id file `.cortex-volume-id` in its folder, never by its mount path). `Blob.path` is the one resolver for every read; for a drive that is not connected it raises `VolumeOffline`, which API views answer as HTTP 409 `{code: "volume_offline", drive}`. Parsed data stays usable. A move copies, re-reads the copy's SHA-256 on the destination, switches the pointer, and removes the old copy only when a verified backup (archive hash still matches its record and it holds the file) includes it; each attempt is an append-only `BlobMove` row. `verify_vault` checks each connected drive (all files present and sized, a sample hashed; `--full-drives` hashes all). | `documents/volumes.py`, `documents/moves.py`, `documents/volume_models.py`, `platform/backup_index.py`, `documents/api_volumes.py` |
| A proceeding sees an item only through an **approved UseGrant** on one of its acquisitions. Grants hang off acquisitions, never off bytes, so de-duplicated files never widen access. | `documents/models.py`, `review/policy.py` rule (a) |
| Case search selects permitted versions in one query. A single visible acquisition must match both the item and its stored bytes. A separate grant on an identical file elsewhere cannot complete the match. | `search/service.py` (`Scope.build`), `documents/scope.py` (`all_visible_versions`) |
| A parsed email is visible in a case only when its native version is permitted. Search, thread counts, filenames, family links and downloads check the linked attachment version. A grant covering a different version does not reveal those details. | `correspondence/services/visibility.py`, `documents/scope.py` |
| Inbox material has no grant, so it is invisible in every proceeding until it is assigned. | `review/policy.py` rule (d) |
| **Revoking a grant** (`POST proceedings/<code>/grants/<id>/revoke` `{reason}`; `…/approve` approves it again) sets its status, `reviewed_at` and `reviewed_by` and adds an append-only `UseGrantChange` row (from/to status, reason, by, at; sync class immutable, guarded by ORM checks and a PostgreSQL trigger). Initial grant creation (`documents.intake.import_file`, `review.services.assign`) also records a `UseGrantChange` row (`from_status=""`). A reason is required for revoke/approve; only an approved grant can be revoked and only a revoked or pending one approved. Nothing is deleted and the vault is not touched; scope and policy drop the item from that case on the next read unless another approved grant covers it. Immutable records that used the item (frozen binder editions, court exhibits, exhibit copies, court register entries) stay and are listed in the result through `documents.kept_uses` providers. Assigning a revoked copy again from the inbox is logged the same way. | `review/grants.py`, `review/api_grants.py`, `documents/kept_uses.py`, `documents/migrations/0011_use_grant_change_append_only_guard.py`, legal `binders/kept_uses.py`, `register/kept_uses.py` |
| **Where a file is used** is reported by the app that keeps each record, through one registry (`item_uses.register` in `AppConfig.ready()`). `shown` is for screens: visible versions only, and a provider that fails makes the answer `incomplete`. `kept` (read by `documents.kept_uses`) is for guards: every version counts and a failure raises. `places` (read by `documents.file_places`) names the places in Diagnostics. `GET proceedings/<code>/evidence/<label>/overview?v=2` answers `{groups, total, incomplete}`; without `v=2` it is the older list, kept for one release. | `core/caseorg_core/documents/item_uses.py`, `api_uses.py`; `uses.py` in chronology, correspondence, drafts, arguments, register, binders, production and testimony |
| **Sealed** material and other **restrictions** (`Restriction`, sync class `safety`) are created and lifted through `review/restrictions.py`: `Restriction` keeps `active`/`lifted_*` in sync while every creation and lift appends a `RestrictionChange` row (sync class immutable, guarded by ORM checks and a PostgreSQL trigger) and records an activity-log entry. Sealed material is denied to every destination except the explicit `review` destination. | `review/restrictions.py`, `review/policy.py` rule (e), `review/migrations/0006_restriction_change_append_only_guard.py` |
| **Privilege** is your own "not for court" tag on one item; an email and each attachment are tagged separately. It never hides anything from you. It is refused by `export_shared` (shareable binders, court exhibits) and `hosted_ai` — except when a managed agent run carries an explicit, one-run, append-only `AgentPrivilegeOverride` (sync class `immutable`, ORM + PostgreSQL trigger guarded) naming specific granted, non-sealed items/versions for its short-lived `McpToken`. Sealed and ungranted items can never be overridden. | `review/policy.py` rule (c), `privilege_block`, `ai/migrations/0005_agent_privilege_override_append_only_guard.py` |
| Privilege assessments and review decisions are **append-only**: a change is a new row that supersedes the old one. | `review/models.py` |
| A filed pleading version is never edited. An amendment `supersedes` it, and the old paragraphs stay linked. | `cases/models.py` |
| Each draft save is an immutable revision whose bytes are in the vault. A stale save becomes a `conflict_of` branch, never an overwrite. | `drafts/models.py`, `drafts/services.py` |
| A note takes on its sources' restrictions. If a source stops being permitted, the note leaves that proceeding's search and its quotes are masked until you approve. | `drafts/` (DerivedUseApproval) |
| A frozen binder edition can't be changed. The service refuses, and a PostgreSQL trigger rejects any write. | `binders/models.py`, `binders/migrations/0002_frozen_edition_guard.py` |
| **Activity log.** `audit.record(actor, action, target=, proceeding=, detail=)` adds one `AuditEvent` (actor and name, action code, target type/id/label, case and its code, `detail` JSON, IP address and browser from `AuditContextMiddleware`). It never raises: the insert runs in its own savepoint and a failure is logged and dropped; inside the caller's transaction the row commits or rolls back with the action. Rows are append-only: `save`/`delete` and bulk `update`/`delete` refuse, and a PostgreSQL trigger refuses UPDATE and DELETE from any client (no opt-out; kept forever, no delete UI). `actor` and `proceeding` carry no database constraint, so removing a user or a demo case keeps its history. `detail` holds labels, ids and states only, never evidence text, reasons, rationales, passwords, keys or tokens. One call sits in each service: `documents.intake.import_file` (every file, mail and chat import), `review.services.record_assessment`, `chats.services.marks`, `review.grants`, `ai.services.sent` (the AI question, chat assistant and translation runs, and the legal module's suggestion and memo runs; `hosted` says whether it left the computer), `platform.backups`, `platform.upgrade`, `documents.volumes`/`moves`, `chats.services.language_settings`, legal `binders.services.freeze` and `binders.export.build_hearing_pack`, and `analysis.services.export_jobs.freeze`; views record only where no service owns the change (restrictions, AI profiles and tokens, AI agent settings, backup schedule and download, speech models, account, draft PDF export, removing a drive). Sign-in, sign-out and failed sign-in come from Django's auth signals. Action codes and their plain words are in `audit/actions.py`; a product module registers its own in `AppConfig.ready`. Sync class immutable. | `audit/`, `audit/migrations/0002_append_only_guard.py` |
| **Security headers** are set by Django on every response (`platform/headers.py`, the outermost middleware), so the desktop app without Nginx has them too: the Content-Security-Policy that Nginx used (`default-src 'self'`; `blob:`/`data:` only where PDF.js and SuperDoc need them), `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer` (`SECURE_REFERRER_POLICY`) and `X-Frame-Options` (`DENY` from Django, `SAMEORIGIN` on the two preview views that are framed). A view's own, stricter header (file, preview and mail responses: `default-src 'none'` with `sandbox`) is kept. Nginx passes `/api/` responses through untouched and adds the same policy only to the web app files it serves itself; keep the two the same. | `platform/headers.py`, `apps/legal/server/nginx.conf` |
| Anchors are immutable and point into a pinned extraction run, so citations keep resolving after a re-extraction. Synced chat citations resolve each stable message block key inside that same run, including when the message blocks arrive after the citation. | `citations/models.py`, `citations/chat_blocks.py`, `extraction/models.py` |
| After a new reading, `post_save` of the READY run queues `citations.recheck.run`, which checks passages in batches of 100 and can be repeated safely. `anchor_match` follows a passage only when the same words (whitespace aside, whole words at both ends) stand once in the new reading and stood once in the old one; on PDFs and images only on the same page. It works case by case and writes `citations.followed` to the activity log. Everything else is listed for a person (`ocr_review`), with near matches from `anchor_proposals` offered but never applied. Decisions are recorded once per proceeding, anchor and target run. Re-anchoring moves that proceeding's registered mutable references to a new immutable anchor. Frozen binder placements and accepted evidence-link proposals are counted but never moved; filed pleading paragraphs and production entries are not registered at all. `carry` applies the same rule when a file is replaced, and what it leaves is reviewed on the new version. | `citations/recheck.py`, `citations/anchor_match.py`, `citations/ocr_review.py`, `citations/review_usage.py`, `citations/review_items.py`, `citations/review_state.py`, `citations/carry.py` |
| A chat export has three layers. (1) The **original** is an ordinary evidence item (`DocumentVersion` kind `chat`), stored before any parsing. (2) Each **parse generation** is an `ExtractionRun` with one `SourceBlock` and one `ChatMessage` per message, a `CHAT_JSONL` rendition in the vault, and a `ChatParseSettings` row freezing the profile spec, timezone, date order and owner it used. A settings change queues a new generation; older ones are kept. (3) **User overlays** (sender names in `ParticipantMapping`, notes, tags, excerpts) point at these rows and never rewrite them. | `chats/models.py`, `chats/services/parse.py` |
| Format profiles: built-ins are code data (`chats/parsers/profiles.py`) and read-only; your copies are `ChatFormatProfile` rows (key `custom-<id>`) whose rules live in immutable `ChatFormatProfileVersion` rows. A parse uses the newest version and records it in `ChatParseSettings.profile_version` (PROTECT). Edited rules are checked by `chats/parsers/spec.py` before they are saved or previewed. "What changed" (`chats/services/changes.py`) matches two readings of the same original by each message's starting byte. Sender names (`ParticipantMapping`, `chats/services/people.py`) are applied when messages are served; the raw sender is never rewritten. | `chats/services/profiles.py`, `chats/api_profiles.py` |
| Every chat message records its line range, half-open byte range (in the chat text file; the zip member for a zip), timestamp text as written and the SHA-256 of those bytes. | `chats/parsers/engine.py` |
| Every chat read (list, detail, messages, original lines, preview, settings, timeline, density, search, saved views, clock) resolves the export through `documents/scope.py` for the proceeding in the URL. | `chats/api.py`, `chats/api_timeline.py` |
| The side-by-side timeline merges the chosen chats into one stream ordered by `(at, column, seq)`, where `at` = `sent_at` + the chat's clock offset. Pages are keyset queries per chat on the `(run, sent_at, seq)` index, merged in the server; the browser groups the stream into shared rows (`timeline/rows.ts`). A clock correction (`ChatSource.clock_offset_seconds`) changes only displayed times; each change is logged in the append-only `ClockCorrection`. Saved views are `ChatTimelineView` rows per proceeding. | `chats/services/timeline.py` |
| Files inside a chat export stay part of the chat: `ChatMediaFile` is an index row (member path, size, kind sniffed from content, sha256 hashed while streaming; nothing is unpacked) and `ChatMediaLink` ties a file to a message by seq + `raw_sha256` (`exact_name`, or `numbering` as a suggestion until confirmed). The listing is a resumable queue task run after each parse (`ChatMediaIndex` is its local run log) with the chat text's zip limits plus per-member refusals (path outside the export, nested archive, password, ratio). File bytes (range requests) and previews are served only through the chat's scope check; previews are derived JPEGs cached by sha256 under `VAULT_DIR/_derived/chat-previews` (or `CHAT_PREVIEW_DIR`), never Blobs. **Add as evidence** streams the member into `documents.intake.import_file` and records one `FamilyLink` (role `archive_member`, locator = member path, request id from version + path). | `chats/media_models.py`, `chats/services/media_*.py`, `chats/api_media.py` |
| A run of messages inside a chat can carry the "not for court" tag (`ChatPrivilegeMark`, sync class `safety` — stricter wins in sync: the C4 anchor over the run, each message's seq + `raw_sha256`, and the run's byte range in the chat file, so it is found again in any reading; removal keeps the row; `ChatPrivilegeMarkLog` is append-only, guarded by ORM checks and a PostgreSQL trigger). `review/policy.py` decides what it stops: `marked_messages`, `marked_in_anchor`, `marked_in_excerpt`, `skipped_for`, `anchor_blocked`, `blocked_blocks`. Only `hosted_ai` and `export_shared` are affected: the translation job, the assistant's samples and the general AI search and passage tools leave the messages out (the job records `skipped`); shareable binder placements, shared analysis exports and the exhibit PDF refuse a passage that includes one. `ui`, `export_private` and `local_ai` are unaffected. A file sent by a marked message follows the mark until it is added as evidence. | `chats/privilege_models.py`, `chats/migrations/0019_privilege_mark_log_append_only_guard.py`, `chats/services/marks.py`, `chats/api_marks.py`, `review/policy.py` |
| The exhibit copy of chat messages is a fixed PDF made in the legal module from a `ChatExcerpt` or one chat's run, in the reading the excerpt was made in. Every page names one source chat: label, version, file sha256, reading and parser, timezone, clock correction; messages carry their line numbers; chosen translations are labelled; confirmed photos are printed small, other files listed (`_transcripts` is the hook for C7f). It is refused (400 with `refused`) through `review/policy.py` for a privileged, restricted or sealed chat, a privileged, restricted or sealed added media item, or a marked message. The PDF is stored once through `documents.intake.import_file` as a new evidence item (never a new version of an old copy); `ChatExhibit` / `ChatExhibitSource` record what it was made from and are never edited. Fonts are shared with the comparison report through `chats/services/pdf_base.py`. | `binders/chat_exhibit.py`, `binders/chat_exhibit_pdf.py`, `binders/api_chat_exhibit.py`, `binders/exhibit_models.py`, `chats/services/pdf_base.py` |
| Voice-note transcripts are local only: `ChatTranscript` (MUTABLE) hangs off a `ChatMediaFile`, never a message, with the audio sha256, language (detected or set), text, the unchanged `machine_text` and timed segments, engine, model name and model sha256, and status candidate / checked / rejected; `TranscriptReview` is its append-only log. `TranscriptJob` (LOCAL) works one file at a time within the queue's time limit, with a stop flag and follow-up tasks, re-asks `review.policy` (destination `local_ai`) before every file, and lists files it could not read or decode. The engine (faster-whisper, imported lazily) sits behind `speech_engine.engine`; models live outside the vault in `SPEECH_MODELS_DIR` (default: beside `VAULT_DIR`), are downloaded only on request by a resumable queue task, and `SpeechModel` (LOCAL) records each file's sha256, checked again before use. Global search reaches transcripts through the `chat_transcript` provider; the comparison and message search never see them. | `chats/transcript_models.py`, `chats/services/speech_*.py`, `transcripts.py`, `transcribe_job.py`, `chats/api_transcripts.py` |
| The language of a chat message is a derived row beside it, never a field on it: `MessageLanguage` (REBUILT, not synced; reading, seq, `raw_sha256`, language or blank = unknown or `mul` = mixed, confidence, detector and version, the languages chosen among). A resumable queue task fills it after each read and on request (`languages.run`); rows made with another language set or detector version are replaced. The detector (lingua, imported lazily) sits behind `language_detect.engine` and chooses among Korean, English, the chat's translation targets and `CHAT_LANGUAGES`; text is judged per writing system and too little text is unknown. Without the package detection is "not available" and nothing else changes. Used for the message mark, `?language=` on the messages endpoint, the Translation tab counts, and `translate_job`, which does not send messages already in the layer's language (`TranslationJob.same_language`; no row is stored for them). | `chats/language_models.py`, `chats/services/language_detect.py`, `languages.py`, `chats/api_languages.py` |
| Transcripts in the chat searches are their own hits (`transcripts/search`, `transcript_hits` of the timeline search): only the transcript shown for a file, never a rejected one, never as message text. A checked transcript's translation is `TranscriptTranslation` (MUTABLE; layer + transcript, sha256 of the transcript text it was made from, status and provider like `ChatTranslation`) with the append-only `TranscriptTranslationReview`; it has its own table because `ChatTranslation` is found by a message's seq and bytes. The layer's batch run sends checked transcripts after the messages under the same policy checks (chat decision before every request, marked messages and privately tagged added files never to a hosted AI). | `chats/services/transcript_search.py`, `transcript_translations.py`, `chats/translation_models.py`, `chats/api_translations.py` |
| Sync classes: `ChatSource` and `ParticipantMapping` are mutable; `ChatParseSettings`, `ChatParticipant` and `ChatMessage` are derived and kept. | `sync/registry.py` |
| **Per-machine fields in the sync registry.** A synced model can carry a foreign key to a `local` model (`Blob.volume` → `StorageVolume`: which drive of this machine holds the bytes; `TranslationLayer.ai_profile` and `AiQuestion.profile` → `AiProfile`). Such a field means something on one machine only, so `LOCAL_FIELDS` in the registry lists each one: a future sync must neither send it nor overwrite it (an incoming row is written without it; the local value of a known row is kept), and it must be nullable. `registry.undeclared_local_fields()` finds every foreign key from a synced class (`immutable`, `mutable`, `safety`, `derived_kept`) to a `local` model that is not listed, and `sync/tests.py` fails on one, so the next is caught when it is added. References to `auth.User` are not per-machine fields: users are `local` for now and will be mapped between replicas at pairing (`MAPPED_LOCAL`). | `sync/registry.py`, `sync/tests.py` |
| **Badges from other apps on evidence items.** `documents/item_flags.py` is a small registry: an app registers `fn(proceeding, items) -> {item id: [{code, label}]}` in its `AppConfig.ready`, and the evidence list and details append what it returns to the review badges. It is called once per list, never per item. The legal module registers "Source changed" for exhibit copies of chat messages (`binders/apps.py` → `chat_exhibit_links.item_flags`): one query finds the copies among the items, and `chat_exhibit_state.Reader` reads each source chat's state (visible, tagged, restricted, sealed, marks, files) once per request through `documents.scope` and `review.policy`. The same reader serves the paged `GET …/chat-exhibits` (`page`, `page_size` up to 200; `count`). Later changes that warn: a tag or mark, a restriction, a seal, or the loss of the case's use of the chat (`policy.shared_use_block`); for a file added from the chat, a withdrawn use counts only when it is dated after the copy. In the case the copy was made in, a sealed or withdrawn chat is named but nothing inside it is read; a linked case that can't see the chat gets one unnamed `source_changed` warning. | `documents/item_flags.py`, `binders/chat_exhibit_links.py`, `binders/chat_exhibit_state.py`, `binders/apps.py`, `review/policy.py` |

| A side of a claim, relief item or application names parties **or whole groups**. A group covers its current members, so someone added to the role later is covered and flagged as added after the choice; removed parties drop out. | `cases/parties.py` (`covered_by_links`, `replace_selection`), `cases/groups.py` |
| A party something refers to is never deleted: removing it marks it Removed with a date. | `cases/parties.py` (`remove_party`, `party_references`) |
| **Per-case evidence & sending copies.** Evidence items, numbering (`EV-0001`, `COR-0001`, etc.), and vault files are strictly owned by one case and never shared live across cases. **Send copy to another case** (`POST proceedings/<code>/send-evidence`, and legacy alias `…/evidence-to-linked-case`) creates an independent copy in the destination case's vault with its own number, copies privilege/restriction safeguards and ready text, records non-blocking origin provenance (`origin_case_code`, `origin_item_label`), and logs audit events in both cases. **Linked cases** stay separate; linking only provides read-only cross-case comparison and puts linked cases first in the send-copy destination picker. | `documents/transfer.py`, `cases/links.py`, `review/linked_use.py`, `review/api_linked.py`, `arguments/linked_cases.py` |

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
  re-queues stuck runs and cleans `vault/tmp/*.part`. The extraction worker matches the running state,
  attempt number and start time before publishing a success or failure. A delayed worker cannot replace
  the outcome of a newer attempt. Terminal saves wake waiting jobs after commit.
- **Embedding reindexing** runs on request. Explicit profiles must be enabled for embeddings, use a local
  destination and point at a loopback URL. The local adapter disables proxy and redirect handling. A local
  service must itself be configured for offline inference. **Settings → Meaning search → Passages for AI
  answers → The app's own method** (offline hash) uses no endpoint. The indexer checks current readings, source grants, message restrictions and the complete
  quoted text of approved snippets. It reports fallback counts if the selected local service fails.
- **Spreadsheets** use `extraction/sheets.py` to publish searchable row sections. Their geometry stores
  code-point intervals and cell metadata. CSV records track logical row numbers separately from physical
  line ranges. Quoting, delimiter and encoding are part of the reading. Package checks run before
  streaming workbooks. Only the origin of a merged range can supply text. Formulas keep cached results
  and error flags in metadata, outside the quoted text. The reader pins historical spreadsheet rows and
  PDF bytes to the cited generation.
- **Workbook visibility** defaults to visible cells. CSV and workbook previews bind the actor, proceeding,
  version, hash, generation and settings in a signed token valid for 15 minutes. Each confirmed change
  creates a local `WorkbookReview` for one pending run and records an audit event in the same transaction.
  The worker checks the actor, source and current permissions before reading and again under lock before
  publication. It removes the approval on success or terminal failure. A manual retry requires a new
  review to include hidden content. Completed blocks retain hidden-cell flags. An empty visible selection
  can supersede a previous reading to remove its hidden text from current search. Older workbooks
  with combined counts require a visible-only reading before a reviewer can select hidden groups.
- **Embedded PDF text** uses a document-local resource manager. For a supported fixed-width embedded
  character map that the default loader could not resolve, `extraction/pdf_fonts.py` checks explicit
  code pairs against the embedded Unicode mapping. Missing mappings trigger a review warning. The
  fallback limits decompressed map data to 1 MiB and leaves other documents' font handling unchanged.
- **Common-origin check** (`analysis/services/origin_scan.py`): a ten-minute schedule queues one short batch per case
  with readings not yet compared; a batch queues the next. `OriginPrint` (hashes), `OriginCheck` (progress) and
  `OriginMatch` (positions of shared text, never the text) are local and rebuilt from the readings. Matches join the
  candidates of `OriginIndex` and are filtered by the case's current scope on every request. Only a person's
  `SourceOriginGroup` review, which syncs, changes a source count or adds a `SAME_SOURCE` edge to the map.
- **Statement analysis** runs under `/api/proceedings/<code>/intelligence/jobs`. The legal module processes
  five pinned PDF pages or 500 spreadsheet blocks per Django Q2 task. PDF grid detection and hash checks
  run in an isolated Python child with a 90-second timeout. The parent maps geometry to the stored words.
  Bounded layout samples label page changes, repeated headings, ambiguous boundaries and nearby loose
  text. Text outside the grid provides context only and cannot become a transaction or a header.
  A legal-module receiver wakes waiting items after the extraction transaction commits. For an item submitted
  without a usable reading, the first successful completion supplies its pinned run. A five-minute schedule
  recovers stranded jobs. Leases guard publication and version locks serialize reviews.
  Scope and UI policy are checked on submission, processing, publication and review. Work items, preview
  samples, layouts and requests for sources remain local. Accepted and rejected decisions are immutable case
  records. The decision preserves the original username in its provenance. A paired device can map the
  user reference to a local fallback account, so the UI uses only the recorded name for attribution.
  A failed audit write rolls back the decision and its new anchor or the request for sources.
  The sync hooks remap the cited block by UUID, verify the quote and report competing reviews
  as integrity alarms. Other spreadsheet citations resolve by pinned reading and row key. The sender
  [pauses the page](sync-ids-and-labels.md#optional-record-support) if the receiving peer lacks support.
  The transaction list is accessible from Suggestions and uses its own typed review service. It compares
  the new proposal with the previous proposal before applying the reviewer's stored corrections. A layout
  change can produce a warning without duplicating the transaction. No AI provider is required.
  `GET intelligence/transactions` lists visible accepted decisions independently of local jobs. It groups
  totals by currency and signs the user, case, version filter and matching decision set for 15 minutes.
  `POST intelligence/transactions/csv` rechecks private export policy, the pinned reading, source and quote
  digests and the selected records. A download requires a successful audit write. Its event detail contains
  only counts and destination. The CSV omits reviewer names. A stale selection
  requires another preview. No transaction export is available to a shared destination.
- **Local fact extraction (M4):** An opt-in `SuggestionRun` sends up to four overlapping windows of one
  pinned reading per batch. It accepts prose and chat-message blocks, not workbook grids. LangExtract
  formats the few-shot examples; `fact_model.py` contacts a digest-checked, loopback-only Ollama model
  with no tools, proxy, redirects, downloads or hosted fallback. `fact_grounding.py` rejects output
  without unique, exact support for each field. The worker rechecks the case, reading, access and window
  text and stores the batch atomically as Suggestions with immutable anchors and relative field offsets.
  Quotes and field wording are read through the citation's current scope. A rejected or invalid reply
  cannot create records. The case timeline marks proposed facts separately; uncertain dates stay unplaced.
  Event and date-assertion proposals require explicit reviewer selection and acceptance.

## 6. AI and MCP boundary

- Provider profiles (`ai/models.py` `AiProfile`) name an environment variable for the key; raw keys are
  never stored. A provider is either `local_ai` (on this machine) or `hosted_ai` (leaves the machine).
- Every AI tool call, through the in-app Q&A, the stdio MCP server (`python -m caseorg_core.ai.mcp_server`), or Streamable
  HTTP (`/mcp`), runs a scoped tool in `ai/services/tools.py` and is checked by `review/policy.py` for the
  token's or profile's destination.
- Passage retrieval keeps only the requested number of top matches while scanning the case. Before
  returning them, it rechecks each source against the current reading, access rules and restricted
  blocks for that destination. It drops withdrawn or edited snippets and checks every linked anchor.
  A change during ranking can therefore leave fewer results than requested.
- **No direct agent writes (Proposals queue):** AI agents never write directly to case records, court filings,
  binders, privilege decisions, grants, restrictions, or the evidence vault. Every write MCP tool
  (`propose_claim`, `propose_position`, `propose_argument`, `propose_evidence_use`, `propose_comment`,
  `propose_tag`, `propose_draft`, `propose_snippet`) only creates a `Proposal` (`status="pending"`, sync class
  `mutable`, `run` FK declared in `LOCAL_FIELDS`). Product modules register their own proposal kinds via
  `register_proposal_handler(kind, validate=..., accept=...)` in `ai/services/proposals.py` (legal registers
  `argument` and `evidence_use` in `arguments/proposal_handlers.py`). Real domain records are only created when
  an authenticated human explicitly accepts (or edits and accepts) the proposal through the review API/UI, which
  re-checks `review/policy.decide(..., destination=UI)` at accept time and calls the normal application service.
- MCP tokens are hashed, revocable, can expire and can be pinned to one proceeding.
- Setup: [operations/mcp-setup.md](../operations/mcp-setup.md).
- Managed command-line agents (`ai/services/agent_runtime.py`, `agent_launch.py`) keep their homes and scratch in
  `AGENT_DATA_DIR`, never in the vault, and run under a Linux Landlock sandbox (`landlock_exec.py`) that cannot
  open the vault, backups, evidence drives or app code. A launch whose confinement cannot be enforced is refused;
  `effective_capabilities.enforced_by` says which (`os-sandbox`, `cli-flags` or `refused`).

## 7. Outbound network

The app works offline. It reaches the network only through:
- case-law research (A2AJ, off by default);
- mail connectors you configure (IMAP `BODY.PEEK[]`, Graph `Mail.Read`, both read-only);
- hosted AI providers you configure, where the policy refuses privileged and non-shareable items;
- downloads of command-line agents, only when you press Download or Update in Settings (Claude Code from
  `downloads.claude.ai`, Codex CLI from GitHub, Gemini CLI from `registry.npmjs.org` with Node.js from `nodejs.org`).
- another computer on the same network that you allowed, while **Share on my network** is on (desktop, off by default).

Before a hosted AI request, `ai/services/contact_details.py` masks recognizable email addresses, phone
numbers, web addresses and postal addresses in prompts, evidence excerpts and tool results. It also matches
recorded contact details for the case's parties, case roles, firms and directly linked people. This applies to
OpenAI, Anthropic, Google Gemini and hosted OpenAI-compatible endpoints, managed agent prompts and hosted-scope MCP
tool results. Local AI receives the original text. The app stops a send when it cannot apply masking.
Recognition depends on the format and the available contact records. An unrecorded address in an unusual
format or garbled OCR can escape matching.

Legislation downloads (Justice Canada's files on GitHub, and Ontario and BC laws one at a time) run only when
the user clicks, and send nothing about a case. CanLII is never contacted. Every research host, switch, log and
rate guard is listed in [legal-research.md](legal-research.md).

## 8. Deployment

- **Dev:** `apps/legal/server/compose.yaml` runs `runserver` and Vite on `127.0.0.1:5173`.
- **Prod:** `apps/legal/server/compose.prod.yaml` runs Gunicorn and Nginx, a non-superuser database role and Row-Level
  Security, on loopback only.

See [operations/running.md](../operations/running.md).
