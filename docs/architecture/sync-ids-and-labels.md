# Sync ids and label blocks

The sync identity layer maps synced rows to stable UUIDv7 identifiers across copies of the database and
provides reserved label ranges for visible identifiers (`EV-0042`, `P3`, `INC-4`). The code lives in
`core/caseorg_core/sync/`.

## Row identities: the identity map

Integer primary keys remain local. A separate table, `sync_identity`, maps each covered row to a UUIDv7:

| Column | Meaning |
|---|---|
| `table_name`, `row_pk` | the row on this copy (`cases_proceeding`, `"12"`) |
| `uuid` | its stable UUIDv7 identifier (sortable by creation time) |
| `origin_replica` | the copy that created the row |
| `deleted_at` | set when the row is deleted (tombstone) |

Each covered table has three statement-level PostgreSQL triggers:
- `caseorg_sync_ins` (`AFTER INSERT`) assigns an identity to every inserted row;
- `caseorg_sync_upd` (`AFTER UPDATE`) records the change (see "Change capture" below);
- `caseorg_sync_del` (`AFTER DELETE`) marks the identity as deleted.

Because identities are maintained by database triggers, `bulk_create`, raw SQL, `QuerySet.delete()`, and
cascades are all covered. A partial unique index enforces at most one live identity per row; if a primary key
is reused after a delete, the new row receives a new UUID.

**SQL functions** (installed by `install_identity`):
- `caseorg_uuid_v7()`: generates an RFC 9562 UUIDv7 in PostgreSQL.
- `caseorg_replica_uuid()`: returns this copy's UUID from the `sync.Replica` row.
- `SET LOCAL caseorg.sync_uuid = '<uuid>'`: preserves a supplied UUID on a single-row insert.

**Installation.** `install_identity()` runs via a `post_migrate` handler in `sync/apps.py`. It is idempotent:
it attaches triggers to any newly covered tables and backfills missing identities.

### Looking up ids in code

```python
from caseorg_core.sync.identity import uuid_for, uuids_for, object_for

uuid_for(proceeding)                     # UUID, or None for a local-only model
uuids_for(Party.objects.filter(...))     # {pk: uuid} in one query
object_for(Proceeding, some_uuid)        # the live object, or Proceeding.DoesNotExist
```

## Classifying models: the registry

`core/caseorg_core/sync/registry.py` classifies every Django model:

| Class | Identity triggers | Meaning |
|---|---|---|
| `immutable` | yes | created once, never edited (includes append-only change logs: `UseGrantChange`, `RestrictionChange`, `ChatPrivilegeMarkLog`, `AuditEvent`) |
| `mutable` | yes | edited in place |
| `safety` | yes | access and review state where the stricter state wins in sync, except a restriction lifted by staff (`UseGrant`, `Restriction`, `InboxEntry`, `ChatPrivilegeMark`) |
| `derived_kept` | yes | derived generations referenced by anchors |
| `rebuilt` | no | rebuilt locally (embeddings) |
| `local` | no | installation-local only: secrets, settings, sessions, queues, users |

Every new model (including auto-created many-to-many tables) must be added to `REGISTRY`.
`sync/tests.py::test_every_model_is_classified` verifies that all models are classified.

## Commands

```sh
python manage.py sync_identity --check     # tables missing any of the three triggers, rows missing identities; exit 1 if any
python manage.py sync_identity             # add missing triggers, backfill newly covered tables
python manage.py sync_identity --backfill  # also backfill every covered table (e.g. after a raw restore)
```

Add `--json` for a machine-readable report.

## Label series and blocks

A **series** is a sequence of visible identifiers:
- `evidence`: `EV-NNNN`.
- `analysis:<proceeding sync uuid>:<prefix>`: `P`, `INC-`, `I` per proceeding (keyed by proceeding sync UUID).

`sync.labels.next_number(series)` allocates the next number:
- On a hub instance, it reads the next value from `LabelCounter` under a row lock and skips any reserved
  `LabelBlock` ranges.
- On a spoke instance, `next_number` allocates only from its own `LabelBlock` ranges and raises `NoLabelBlock`
  when exhausted. Callers (`documents.intake.next_label`, `analysis.services.common.next_local_id`,
  `analysis.services.export_jobs._next_export_id`) catch `NoLabelBlock` and fall back to
  `next_provisional_label` (`EV-<6hex>-NNNN` for evidence, `<prefix><4hex>-N` for analysis) using the trailing
  random digits of the local replica UUID and a local `provisional:<series>` counter, so sync never blocks
  uploads or edits when offline or paused. Once a reserved block is synced, subsequent items resume standard
  sequential labels.

`reserve_block(series, size, replica_uuid)` advances the counter past a range and records it as that
replica's block so separate copies can allocate identifiers without colliding.

Counters are initialized on first use:
- `evidence` continues from `evidence_label_seq` (kept in step by `documents.intake.next_label`).
- Analysis series start at the highest existing id + 1 in the proceeding (`analysis.services.common.next_local_id`).

## Replica identity

The replica UUID is created on first use and stored in `sync.Replica`. A database restored from a backup of
the same installation keeps its replica UUID.

## Change capture (S1)

The same triggers append one row per changed row to the outbox `sync_syncchange` (`SyncChange`):

| Column | Meaning |
|---|---|
| `seq` | monotonic cursor; a spoke pulls everything after its last cursor |
| `table_name`, `row_pk`, `row_uuid` | the row and its sync uuid (a deleted row's uuid is captured before it becomes a tombstone) |
| `op` | `I` insert, `U` update, `D` delete |
| `origin_replica`, `changed_at` | where and when (a desktop's push applied on the hub carries that desktop, S4) |

Only identity-covered tables (immutable, mutable, safety, derived_kept) are captured; `local` and `rebuilt`
tables never are. Backfilled identities are not captured.

**Applying incoming changes.** Code that applies changes from another replica wraps them in
`identity.suppress_change_capture()`. It sets `caseorg.sync_applying = '1'` for the transaction: identities
are still assigned (honouring `caseorg.sync_uuid`), but nothing is written to the outbox, so a change is
never echoed back to where it came from. (A desktop's push is the exception on the hub: it is captured, tagged
with the desktop as origin, so other desktops receive it; see S4.)

## Pairing and device tokens (S1)

A site is a single trust boundary. All signed-in users can open its cases. Use independent
sites with separate databases, vaults and desktop profiles for groups that need different
access. Pairing can upload cases already held on the desktop.

A hub (the server) pairs with a desktop in two steps.

1. Staff create a one-time pairing code in **Settings → Sync** (`POST /api/settings/sync/pairing-codes`).
   When another account is active, staff must confirm that everyone using this desktop may
   see the site's cases (`trust_site: true`).
   It looks like `ABCD-EFGH-JKLM`, expires after 15 minutes (at most 60), and only its SHA-256 is stored.
2. The desktop sends it to `POST /api/sync/v1/pair` with its replica uuid. The hub returns a device token
   (`cxs_…`) once and stores only its SHA-256 (`SyncDevice`). Pairing the same replica again replaces its
   token only for the same account, even after revocation. Pairing is audited (`sync.device_paired`).

Every other `/api/sync/v1/` endpoint needs `Authorization: Bearer <device token>`. Session cookies are
never accepted there (the endpoints are CSRF-exempt for that reason only). Staff can revoke a device
(`POST /api/settings/sync/devices/<id>/revoke`, audited `sync.device_revoked`); its token then gets 401.

On the desktop, `SyncPeer` (singleton) holds the hub's address, the device token, the pull cursor, status
and file/case selection. Desktop settings never return the token. Disabling the issuing account
or removing its staff role suspends access and pairing. Revoking a device permanently invalidates
its token. Downloaded data stays on the desktop after revocation or disconnect.

After disconnect, the desktop checks its local pairing history and sends `expected_hub_uuid`
on the next pairing attempt. It validates the returned hub identity even with older servers,
and checks that identity again during each handshake before exchanging case data.

## Version handshake: `POST /api/sync/v1/hello`

The desktop sends `{sync_protocol, schema_fingerprint, app_version, replica_uuid}`. The hub answers with
`{ok, status, detail, server_version, sync_protocol, schema_fingerprint, replica_uuid, replica_name,
latest_cursor, sync_capabilities, restores}`. Sync runs only when `ok` is true and the server was not put back from
an older backup (see "A server restored from an older backup").

| `status` | When |
|---|---|
| `compatible` | same protocol and same schema fingerprint |
| `protocol_mismatch` | `sync_protocol` differs (`platform/version.py`, now 2) |
| `update_desktop` | the server's app version is newer (equal versions: more migrations applied) |
| `update_server` | the desktop's app version is newer |
| `schema_mismatch` | same version, different schema |

`detail` is a plain-language sentence for the Settings → Sync screen.

### Optional record support

The hub advertises `sync_capabilities` in its hello response. The desktop advertises its own comma-separated
list in the `capabilities` argument to `GET /api/sync/v1/changes`. An older peer that omits a list advertises
no optional capabilities. The sender checks the serialized records in each permitted page after case and
visibility filtering. Ordinary pages can still travel between peers with different capabilities.

* `statement-reviews-v1` covers immutable transaction decisions and their pinned statement citations.
* `evidence-relationships-v1` preserves the type of directional evidence links. Generic `related` links and deletions remain compatible with older peers.
* `sheet-anchors-v1` covers other spreadsheet citations. Each segment uses a stable row key under the
  synchronized reading. The receiver resolves its local block IDs and validates ranges, quote and hash.
* `name-rejections-v1` covers names a reviewer ruled out for a person in one case (`cases.NameRejection`)
  and their withdrawals. Both are append-only. A rejection made on any copy stays in force until that
  rejection itself is withdrawn, so sync never reverses one.
* `mention-reviews-v1` covers reviewer decisions about names and dates found in documents
  (`analysis.MentionDecision`) and the citations they pin. Each decision cites the exact text in one page or
  keyed section of a synchronized reading. The receiver resolves its local block ID from the block's UUID,
  checks the quote, offsets and occurrence fingerprint, and raises an alarm for an independent second
  decision on the same occurrence. A link must name one of the people the reviewer was shown. The receiver
  finds a date again in its own block text and requires the same readings and precision. The fingerprint
  includes the matcher engine, so copies running different engines cannot exchange these decisions. The
  scan rows themselves (`analysis.MentionRow`) stay on each machine.

If the desktop lacks required support, the hub answers HTTP 409 with `update_desktop`. If the hub lacks
support, the desktop pauses before uploading blobs or records for that page. Neither path acknowledges the
incompatible page. Update the receiving peer and retry sync to resume. This check does not recover records
skipped by earlier clients that already advanced their cursors.

### Mixed-version qualification

Run `tests/integration/mixed_version_sync.py` with the Python interpreter from an extracted Mac app.
The script creates a temporary PostgreSQL cluster, starts two loopback servers and tests both roles.
Use `--compare-release` with a second extracted app for saved-view round trips between releases.
For a release paired with the checkout, `--fixture-pythonpath` can supply pytest and its test-only
dependencies for the synthetic evidence fixture. Keep them outside the app. The harness checks the
actual API version metadata, verifies the blocked cursor on two attempts, then migrates the receiving
profile in place and checks the accepted link and its source after repeated sync.

## Label blocks over sync

`POST /api/sync/v1/labels/reserve` `{series, size}` (size 1–500, default 50) reserves a block for the calling
desktop on the hub (`labels.reserve_block`) and returns `{series, start, end, next_value, replica}`. A copy
that is not a hub answers 400. A block always starts after the highest number the hub holds in that series
(`initial_value`, read from the items and their old labels), not only after its counter: a desktop's own
cases reach the hub by sync without moving the hub's counters, so the desktop's next block continues after
them (COR-0346, not COR-0001).

## Files (S2)

Files move by SHA-256. All endpoints need a device token.

- `POST /api/sync/v1/blobs/missing` `{hashes: [...]}` (at most 500) → `{missing, present}`. Present means
  the hub has the row and the file on disk.
- `GET /api/sync/v1/blobs/<sha256>` downloads a file, whole (200) or one `Range: bytes=…` (206 with
  `Content-Range`). Every response carries `X-Content-SHA256` and `Accept-Ranges: bytes`.
- `POST /api/sync/v1/blobs/uploads` `{sha256, size, media_type?}` starts a resumable upload (201
  `{upload_id, offset: 0}`), or answers `{status: "exists"}` when the hub already holds verified bytes.
- `PATCH /api/sync/v1/blobs/uploads/<id>` appends the body at `Upload-Offset` (409 with the real `offset`
  if it does not match). An optional `Upload-Chunk-SHA256` is checked first (400, chunk dropped). Bytes
  past the announced size abort the upload. When the last byte arrives the whole file is hashed; a
  mismatch aborts (400), a match commits with `vault.commit` (write-once, never overwriting).
- `GET /api/sync/v1/blobs/uploads/<id>` → `{upload_id, sha256, offset, expected_size, completed}` to resume.

Partial uploads live in `VAULT_DIR/tmp/sync_uploads/` (`SyncBlobUpload` tracks them).

### What may leave this installation

`blobs.is_blob_sync_allowed(blob, user)` decides downloads, using the items, copies, renditions and
draft revisions that use the file. Sealing and privilege come from `review/policy.py`.

- **Sealed**: an active sealed restriction on any item or copy using the file → refused, always.
- **Privileged** (a holding privilege state, the user's "not for court" tag) → refused unless every case
  the tag applies to has `allow_privileged_sync` on. It is off by default (decision B6).
- **Keep local only**: refused when every case using the file has `keep_local_only` on. A file waiting in
  the Evidence Inbox (no case yet) is not held back by this rule.
- A file nothing uses is refused (fail closed).

Per-case policy (`SyncCasePolicy`, keyed by the case's sync uuid) is managed by staff with
`GET /api/settings/sync/policies` and `PUT /api/settings/sync/policies/<proceeding uuid>`; every change is
audited (`sync.policy_changed`).

## One-way pull: server → desktop (S3)

A desktop connected to a server downloads the server's cases and files to work offline. What it changes
flows back with S4 (below).

### Pairing and disconnecting (desktop)

`client.pair_with_hub(server_url, pairing_code, device_name, user)` calls `POST /api/sync/v1/pair`, stores
`SyncPeer` (pk 1, with the device token) and makes this copy a spoke (`Replica.role = spoke`), so new
evidence labels come from reserved blocks. Settings → Sync → Connect then queues the first sync at once
(`tasks.run_background_sync`) instead of reserving numbers: the desktop's cases go up first, so the blocks the
hub then hands out continue after them. `client.disconnect_from_hub(user)` forgets the server and makes the
copy a hub again; local data is kept. Both are audited (`sync.device_paired`, `sync.disconnected`). Nothing
disconnects automatically: updates, version differences and outages never unpair a desktop.

### Staying connected

- **Background sync.** The Django Q schedule `sync-with-server` (migration `sync.0004`) runs
  `tasks.run_background_sync` every 2 minutes. It does nothing on an unpaired copy or on the server, and runs
  `sync_once` until nothing is left (at most 20 rounds). An overdue schedule runs as soon as the worker starts.
- **Server restarting or updating.** Unreachable, or a `502`/`503`/`504` answer (`transport.RESTARTING_STATUSES`),
  is `Offline`: status `offline` ("Waiting for the server") with a plain detail, and the next run tries again.
- **One sync at a time.** `_run` takes the Postgres advisory lock `client.SYNC_LOCK_KEY`; a second sync
  (background or Sync now) returns `{busy: true, detail}` without contacting the server.
- **Plain numbers.** After each sync the desktop tops up every numbered series that has fewer than
  `LABEL_LOW_WATER` (10) reserved numbers left, so it falls back to provisional labels (`CD-<tag>-0001`) only
  when it has been offline long enough to use them all.
- **A desktop that already holds cases.** Rows made before change capture existed have a sync identity but
  no `SyncChange`, so they were never sent. `identity.seed_outbox` queues an upsert for every live row this
  copy made (`origin_replica` = this replica) that has no change yet; pulled rows are never queued. It runs
  when a desktop pairs with a new server and once on upgrade (migration `sync.0005`); it is idempotent.
- **Acting as the paired user.** Device-token requests run inside `rls_context(actor_id=device.user_id)`
  (`auth.sync_endpoint`), as signed-in requests do, so row-level security on sensitive tables (use grants)
  neither hides rows from a pull nor refuses them in a push.
- **Pairs stored in order.** `applier.ORDERED_PAIRS` (`cases.ProceedingLink` first < second) puts a pair back
  in order after its uuids are resolved, because ids differ between copies.
- **A server restored from an older backup** (`restored.py`). See below: sync stops with status `server_restored`
  until a person chooses **Compare and continue**. The pairing stays.
- **Audit.** `sync.pull_completed` is recorded only for runs that moved something (rows, files, conflicts or
  alarms), so the 2-minute schedule does not flood the audit log.

Public server addresses must use `https://`; plain `http://` is accepted for `localhost`/`127.0.0.1`/`::1`
and private local-network addresses (RFC 1918, `100.64.0.0/10`, link-local, IPv6 ULA, `*.local`/`*.lan`/
`*.home.arpa`/`*.internal`, or single-label LAN hostnames), with an unencrypted-LAN warning in the UI.
Redirects are refused, so the token is never sent elsewhere (`transport.py`, Python's `urllib`, no new
dependency).

### A server restored from an older backup

A desktop asks for changes after a number. A restored server starts again from a lower number, so the desktop would
silently miss its new changes. `hello` gives two signs, checked before anything is sent or received:

- `latest_cursor` is lower than `SyncPeer.hub_position`, the highest number this desktop has seen (pulled, or answered
  to a push). Works with every server version.
- `restores`: `[{id, position, at}]`, the notes that `manage.py restore` and `scripts/restore.sh` leave as the comment
  on `sync_replica` (`restore_mark.py`; a comment also fits a backup from an older schema and is part of later backups).
  A note newer than `SyncPeer.hub_restore_id` whose `position` is lower than `hub_position` tells the desktop even after
  the server has passed that number. A raw `pg_restore` leaves no note, so then only the first sign works.

An upgrade, putting back its restore point, pairing again, or a restore that lost nothing this desktop had seen do not
stop it. Disconnecting records what the desktop had seen, so pairing again cannot hide a restore.

**The way out** is Settings → Sync → **Compare and continue** (`POST /api/settings/sync/rejoin`, `client.rejoin_hub`),
once on each desktop that stopped. No new code is needed unless the backup is older than that desktop's pairing.
Every synced record held there is offered to the server, parents first (what the server has already changes nothing);
only then is everything read again from the start, with `own=1` so that the desktop's own records are included.
Records changed on both sides since the restore become conflicts. With a note, `rejoin_base` says up to where the two
histories agree; without one it is 0 and every difference is asked about. Deletions sent before the restore are not
repeated, so a record deleted since the backup comes back. Records the server holds back are refused once and not
retried. Reserved numbers are given up and new ones reserved.

### Change export (hub): `GET /api/sync/v1/changes`

Query: `since` (cursor, default 0), `limit` (1–500, default 200), `proceedings` (optional comma-separated
case uuids). Answer: `{changes, next_cursor, has_more, blob_hashes, latest_cursor}`. The device's
`last_cursor` on the hub moves to `since`.

Each change is `{seq, op, table, model, class, uuid, fields?, natural_key?}` (`serializer.py`):

- events for one row in a batch collapse to one: `U` (an upsert with the row as it is now) or `D`;
- only identity classes are exported, never `local` or `rebuilt`;
- foreign keys to synced rows travel as sync uuids, users as `{"username": …}`; per-machine fields
  (`LOCAL_FIELDS`), auto-numbered keys and search vectors never travel (`rows.py`);
- dates, decimals, uuids and durations travel as text that `field.to_python` reads back exactly;
- `natural_key` is attached for `registry.NATURAL_KEYS` (`documents.Blob` by `sha256`,
  `legislation.Instrument` by jurisdiction/kind/code, `legislation.Section` by `instrument_uuid` + label,
  `documents.EvidenceLink` by case and both items, `documents.SavedEvidenceView` by case, owner and
  `client_key`, `review.Tag` by name, `review.ItemTag` by item, tag and case). Users in a key travel as
  `<name>_user` (the username); an empty reference is part of the key, so a tag "everywhere" (no case)
  never adopts the same tag for one case.

**What is held back** (`export_scope.py`). A row is tied to cases and evidence items by following its
foreign keys. A row tied to cases is sent when one of them is in scope (not `keep_local_only`, and among the
chosen cases if the desktop chose some). A row tied to an evidence item is sent only when the item is not
sealed, its privilege tags are allowed by their cases (`allow_privileged_sync`), and one of its cases is in
scope (an item in no case yet is not held back by case scope). Files follow `blobs.is_blob_sync_allowed`.
Controls (restrictions, privilege assessments, grants, chat marks and their logs) skip the item rules, so a
seal made on the server reaches a desktop that already holds the item. Rows tied to nothing (parties, public
law) are sent. A personal row (`registry.PERSONAL_FIELDS`, e.g. a saved evidence view) is sent only to
devices paired by its owner. Changing a case rule later does not resend old rows; widening the desktop's case choice
resets its cursor so the next pull starts again (applying twice is harmless).

### Protocol 2 and complete records

Both peers must use protocol 2 on the existing HTTP routes. A frozen edition travels once as a
snapshot with its leaves and placements. If one source is held back, the sender withholds the
entire edition, including the manifest. The receiver stages a draft inside one transaction, checks
the manifest hash, source references and page map, then freezes it. Failure rolls back that snapshot.
Database guards remain active. The old app cannot process this format.

Controls marked `target_withheld` still apply if the destination already has the file. A missing
withheld target is an expected skip. An actual write error or integrity alarm marks sync incomplete
and leaves the last successful sync time unchanged. Pull retries start at the failed page. Push
retries use the local outbox. See [upgrade recovery checks](../operations/updates.md#maintenance-window).

An attachment's letter classification is shared within its case. If both copies classify the
same attachment independently, matching choices converge under the server's identity and
different choices appear as a sync conflict. A page containing these choices waits for the
receiver to support `attachment-letter-choices-v1`.

### Applying a batch (desktop): `applier.apply_batch`

One transaction, change capture suppressed (nothing is echoed back), constraints deferred, each change in its
own savepoint. Upserts run parents first, deletes children first. Returns
`{applied, skipped, integrity_alarms, errors}`.

- A row is found by its sync uuid. A new row with a natural key first adopts a local row with that key (the
  local row takes the server's uuid), so a law or file both copies imported is not duplicated.
- New rows are inserted raw with the server's uuid (`caseorg.sync_uuid`) and timestamps: no model `save()`,
  no signals.
- A missing required parent (held back by the server) skips the row; a missing optional one is left empty.
  Unknown usernames map to the desktop's owner.
- Immutable content stays intact. When all other fields match, sync can fill a previously empty
  message thread or attachment reference after its parent arrives. Changing a populated reference
  or original content raises an **integrity alarm**.
- A draft is created before its revisions. An arriving current revision can fill an empty head.
  This handles a document and revision arriving on different pages.
- `safety`: stricter state wins (`safety_merge.py`): a revoked grant stays revoked, a sealed restriction stays
  sealed, an active chat mark stays, a sorted inbox entry is not reset. One exception: a restriction lifted by staff
  is lifted on every copy. The person named as lifting it and the person who paired the copies must both be active
  staff where the change arrives. A lift is final, so an older active copy cannot undo it, and of two lifts every copy
  keeps the earlier. Any other lift stays where it was made. Lifts made before this rule are not sent again by themselves.
- `mutable` / `derived_kept`: take the server's values. Deletes apply to these only.

Search vectors (`legislation.Section.search`) are not synced, so pulled sections are missing from full-text
search on a desktop until they are rebuilt there (follow-up).

### Text that holds ids: `sync.hooks`

Text can embed this database's ids (in-app citation links in drafts). A product module registers
`hooks.register_text_rewriter(model_label, field_name, export_fn=…, import_fn=…)`; export turns ids into
sync uuids, import turns them back into the desktop's ids and leaves anything unresolvable as it was. Core
never imports product modules. Lawcite registers `drafts.WorkingRevision.text`
(`/c/<code>/authorities?id=&pin=`, `/c/<code>/legislation?section=` / `?inst=`).

### Pulling: `client.pull_once`

1. `POST hello`: 401 → `revoked`; unreachable → `offline`; not compatible → `paused_update_desktop`,
   `paused_update_server` or `paused_protocol` with the server's plain-language detail. Nothing is changed.
2. `GET changes` from `SyncPeer.last_cursor` (with the chosen cases), up to 50 batches. With "Download all
   files", each batch's missing files are downloaded first into `VAULT_DIR/tmp`, checked against their
   SHA-256 and moved write-once to `blobs/ab/cd/<sha256>` (mode 0444). A damaged file stops the pull before
   the batch is applied. The receive cursor advances only after the page succeeds.
3. For each numbered series with fewer than 10 reserved numbers left, `POST labels/reserve` (50 numbers).
4. Status `synced`, `last_synced_at`, audit `sync.pull_completed` (only when something moved).

`pull_once` still pulls only. **Settings → Sync → Sync now**, `python manage.py sync_pull [--json]`, the
background schedule (`run_background_sync`) and the Django Q task `caseorg_core.sync.tasks.run_sync_pull_task`
(name kept for queued jobs) run `sync_once`, which pushes first (S4, below).

### Settings → Sync

| Endpoint | Who | What |
|---|---|---|
| `GET /api/settings/sync/status` | any signed-in user | `{edition, replica, peer}`; never the token. Feeds the top-bar tag |
| `POST /api/settings/sync/pair` | staff | `{server_url, pairing_code, device_name?}` |
| `PUT /api/settings/sync/peer` | staff | `file_mode` (`all` / `on_demand`), `sync_all_cases`, `selected_proceeding_uuids` |
| `POST /api/settings/sync/pull` | staff | sync now (push, then pull; S4); `{peer, result}` |
| `POST /api/settings/sync/rejoin` | staff | "Compare and continue" with a server restored from an older backup |
| `POST /api/settings/sync/disconnect` | staff | forget the server, keep the data |
| `GET /api/settings/sync/cases` | staff | cases with sync uuids and per-case rules |

The screen shows "Connect to a server" on a desktop that is not paired, the connection (status, last synced,
files, cases, Sync now, Disconnect) once paired, and on a hub the paired devices (pairing codes, revoke) and
per-case rules. The top bar shows a small status tag (Synced, Syncing…, Offline, Sync paused, Sync stopped)
only on a paired desktop, linking to `/settings/sync`.

Not yet: "Download files when opened" skips downloads but fetching a file on open comes later.

## Two-way sync: desktop → server push (S4)

A paired desktop sends back what was made or changed on it: records, and the files they point at.

### Sending (desktop): `client.push_once` / `client.sync_once`

`sync_once` runs **hello → push → pull → label block**. Pushing first means an offline edit reaches the
server, and is compared with the server's own edits there, before the pull brings the server's version down.
`push_once` (hello → push) and `pull_once` (hello → pull → label block) do one direction each.

1. `serializer.export_local_changes` reads this copy's own outbox after `SyncPeer.last_pushed_cursor`
   (200 events per batch) in the same format as a pull, filtered by the same rules on this copy: the chosen
   cases, `keep_local_only`, sealing, privilege, the file rule. Pulled rows are never in the outbox.
2. `push_missing_blobs`: `POST blobs/missing` for the batch's files, then `transport.upload_blob` for each
   one the server lacks: `POST blobs/uploads` (`exists` → done) and `PATCH blobs/uploads/<id>` chunks of
   8 MiB with `Upload-Offset` and `Upload-Chunk-SHA256`, resuming at the server's offset on a 409.
3. `POST /api/sync/v1/push` with `{last_pulled_cursor: SyncPeer.last_cursor, changes}`. On 200 the push
   cursor moves to the batch's `next_cursor`; on any other answer it stays and the status says why
   (401 → `revoked`).

The result adds `pushed`, `push_skipped`, `blobs_uploaded`, `conflicts`, `push_integrity_alarms`,
`push_errors` and `push_cursor` to the successful pull's keys. Audit `sync.pull_completed` records both directions.

### Receiving (hub): `POST /api/sync/v1/push` (`push.py`)

Device token; only a hub (`Replica.role == hub`) accepts pushes (400 otherwise). At most 500 changes and
32 MiB per request. Answer: `{applied, skipped, conflicts, integrity_alarms, errors, latest_cursor}`; audit
`sync.push_received` when anything was applied, conflicted or alarmed.

Checked on the server, never only in a UI:

- A table unknown to the hub stops the entire push with HTTP 409 and `update_server` before any
  writes. A desktop receiving the older untyped “This kind of record does not sync.” reply also pauses
  without advancing its push cursor. An older hub may have applied part of the page. After upgrading,
  the same UUIDs are replayed. A known `local` or `rebuilt` table receives the per-row
  `record_not_syncable` code and stays out of the retry queue. Ordinary policy refusals remain retryable.
- A personal row (`PERSONAL_FIELDS`) always belongs to the device's paired user, in its fields and its
  natural key, whatever the desktop calls its own account; a desktop cannot change another person's row.
- A row deleted by a field (`registry.TOMBSTONE_FIELDS`, e.g. a saved view's `deleted_at`) stays deleted
  on every copy. An edit of a row the hub holds as deleted is skipped, setting the field wins over a
  concurrent edit without a conflict, and neither a pull nor **Use desktop version** clears it.
- Sync's own bookkeeping (`sync.pull_completed`, `sync.push_received` audit rows) is applied but counted
  as `bookkeeping`, not as moved data. A round that only moves bookkeeping reports nothing new and records no
  new audit row, so two copies never answer each other's sync entries forever.
- A `documents.Blob` row is refused until its file is in this vault (upload first). The uploaded file's
  hub row is adopted by natural key (sha256) and takes the desktop's uuid; the hub records a change for it
  so other desktops learn the new uuid.
- `registry.PULL_ONLY_NATURAL_KEYS` (`documents.SavedEvidenceView`, `review.Tag`, `review.ItemTag`) are never
  adopted on the hub: a pushed twin (a new uuid whose natural key matches a hub row) never re-keys the hub's
  row. Other desktops may already hold the hub's uuid, and a key can change (a tag's name), so re-keying
  could split one row in two or skip its conflict checks. The desktop adopts the hub's row when it pulls it.
  - A twin of a row held back from the device gets the usual held-back answer, which does not say that the
    row exists.
  - A saved view's twin is applied as an edit of the hub's row under the hub's uuid (its `created_at` is
    dropped). Identical copies merge in one sync. A copy deleted on the desktop before its first sync deletes
    the hub's copy. Any other difference is a sync conflict: a twin never saw the hub's row, so the
    difference counts as concurrent even when the device's cursor is past the row.
  - A tag's or item tag's twin is refused ("The server already has a tag with this name…") and kept to
    retry, because an item tag later in the same batch names the desktop's tag, which the hub cannot resolve
    yet. The first sync reports the refusal; the next one finishes.
  - The hub records nothing for a twin it does not change. Such a change would look like a hub edit to every
    device that already holds the row and turn its next edit into a conflict. The desktop receives the hub's
    row on its pull because the row is newer than its cursor. A row held back from that device until a case
    policy changed is not sent again until it next changes on the hub, as for any row held back then. Until
    then, a tag twin of such a row is refused on each sync.
- Every other row must be one the hub would send to that device (`ExportScope`): not in a
  `keep_local_only` case, not in a sealed item or copy, not privileged unless the case has
  `allow_privileged_sync`. An existing row is judged before the change (a held-back row cannot be edited
  or deleted from a desktop); every written row is judged again after the whole batch, so a new item is
  judged with the case links that came with it. When something is refused after the batch, the batch is
  rolled back and applied again without it, until nothing more is refused.

By class:

| Class | Push |
|---|---|
| `immutable` | never overwritten or deleted; same content (or natural-key adoption) = applied, different = integrity alarm |
| `safety` | `safety_merge`: the stricter state wins, except a restriction lifted by staff; never deleted |
| `mutable`, `derived_kept` | new → inserted with the desktop's uuid; edit/delete of an existing row → applied, unless a **concurrent hub edit** |

A concurrent hub edit is a `SyncChange` of the row after the desktop's `last_pulled_cursor` whose
`origin_replica` is not that desktop. If the incoming values equal the hub's (ignoring `auto_now`
timestamps) the change counts as applied; otherwise the hub keeps its row and records (or refreshes the
pending) `SyncConflict` with `server_fields`, `desktop_fields`, `changed_fields`, `op`, the device and the case.
The desktop then receives the hub's version on the pull that follows.

**Origin and echo.** The hub applies a push with normal change capture, inside
`identity.tag_change_origin(device.replica_uuid)`: `SET LOCAL caseorg.sync_origin`, read by the trigger
function `caseorg_sync_origin()`, so new identities and outbox rows carry the desktop as their origin.
Other desktops pull them; `export_changes` leaves out events whose origin is the pulling device, so a
desktop never pulls back its own edits (its cursor still moves past them).

### Conflicts (hub): Settings → Sync

| Endpoint | Who | What |
|---|---|---|
| `GET /api/settings/sync/conflicts[?resolved=1]` | staff | pending conflicts (and the 20 latest resolved) with device, fields and both versions |
| `POST /api/settings/sync/conflicts/<id>/resolve` | staff | `{choice: "keep_server" \| "apply_desktop", shown_token?}`; 409 when the server's row changed; audit `sync.conflict_resolved` |

`keep_server` only marks the conflict. `apply_desktop` re-checks the hub's rules, writes the desktop's
values (or the delete) as an ordinary hub change, so every desktop converges on its next pull, and marks it.
The **Sync conflicts** block on the server's Settings → Sync shows each pending one with the differing
fields side by side and **Keep server version** / **Use desktop version**.

Each conflict lists `choices: [{key, allowed, reason, choice}]` for `keep_server`, `apply_desktop`, `merge` and
`keep_both` (`conflict_choices.py`): what is possible and one plain sentence for what is not. The server's side is shown
as it is now, with a `shown_token`; `apply_desktop` on any other row is refused with "The server's copy changed. Look
again". A conflict about a record this user may not see shows no details and can only keep the server's copy.

A completed linked review has two records. The product handler returns the conflict IDs, summaries and
a token bound to both snapshots in `linked_review`. The client posts that token as `review_token` with
the choice. The server locks the live rows and both conflicts, checks the current source and permissions
and commits both decisions with one audit entry. Missing, stale and single-row confirmations cannot
replace a protected decision. A withheld review exposes neither snapshot.

**Historical review identities** use a local `SyncIdentityAlias` in migration `sync.0006`. The identity
map allows only one live UUID per row, but an older copy can already have a different UUID for the same
selection. The alias records a peer UUID and remote row UUID against the original identity, leaving the
outbox, original IDs and past review history intact. Only the registered product handler can establish a
match. It checks the selection, source and scope on receipt. Aliases resolve foreign keys on later pages
from that peer. They cannot authorize edits, deletes or access to tombstoned rows. Restore this local
table with its identity map. Reverting the migration drops the local mappings and requires reconciliation
before dependent records can sync again.

An older approval can refer to a UUIDv7 evidence use that was created separately. The acceptance event
alone cannot distinguish a newly created link from a reused manual link. The
`evidence-use-reference-v1` capability carries the exact UUID as a reference. When the receiver already
has the selection, it checks that the active use matches the acquisition, proposition, direction and
pinned passage under current access rules. It keeps the original use ID and creates no alias for it.
A historical reference in a batch follows the use it depends on. When an earlier outbox insert already
shows the latest approval, a later update can complete the review after the use arrives. An unresolved
final reference raises an integrity alarm. A second identity for the same linked passage cannot silently
replace the original.

Edge-case protections:

- **Retries without blocking**: rows refused by the hub (policy, missing file) are re-queued at the end of the
  desktop's local outbox in the same transaction as the page checkpoint. A newer queued event for the same row
  takes precedence. A missing acknowledgement leaves the original page available to retry.
- **Widening case selection**: adding cases or switching to "All cases" resets both `last_cursor` and
  `last_pushed_cursor` so earlier local rows in newly chosen cases are resent.
- **Edit vs. server delete**: a desktop edit to a mutable row that was deleted on the server becomes a
  `SyncConflict` (`server_fields = {}`). Choosing `apply_desktop` restores the row with its original sync uuid.
- **Cascade-safe deletes**: before deleting a mutable row on the hub, Django's `Collector` inspects cascaded
  children. Deletes that would remove `immutable`, `safety`, or held-back rows are refused; deletes that would
  remove a concurrently edited child become a `SyncConflict`.
