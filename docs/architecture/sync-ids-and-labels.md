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

Each covered table has two statement-level PostgreSQL triggers:
- `caseorg_sync_ins` (`AFTER INSERT`) assigns an identity to every inserted row;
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
| `immutable` | yes | created once, never edited |
| `mutable` | yes | edited in place |
| `safety` | yes | access and review state |
| `derived_kept` | yes | derived generations referenced by anchors |
| `rebuilt` | no | rebuilt locally (embeddings) |
| `local` | no | installation-local only: secrets, settings, sessions, queues, users |

Every new model (including auto-created many-to-many tables) must be added to `REGISTRY`.
`sync/tests.py::test_every_model_is_classified` verifies that all models are classified.

## Commands

```sh
python manage.py sync_identity --check     # tables missing triggers, rows missing identities; exit 1 if any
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
- On a spoke instance, it allocates only from its own `LabelBlock` ranges and raises `NoLabelBlock` when
  exhausted.

`reserve_block(series, size, replica_uuid)` advances the counter past a range and records it as that
replica's block so separate copies can allocate identifiers without colliding.

Counters are initialized on first use:
- `evidence` continues from `evidence_label_seq` (kept in step by `documents.intake.next_label`).
- Analysis series start at the highest existing id + 1 in the proceeding (`analysis.services.common.next_local_id`).

## Replica identity

The replica UUID is created on first use and stored in `sync.Replica`. A database restored from a backup of
the same installation keeps its replica UUID.
