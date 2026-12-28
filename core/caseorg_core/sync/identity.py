"""Replica-independent row identities (UUIDv7) kept in ``sync_identity`` by PostgreSQL triggers.

- ``install_identity()`` creates the SQL functions, adds statement-level triggers to every table whose
  model is classified immutable/mutable/safety/derived_kept (sync/registry.py), and backfills rows of
  newly covered tables. It runs after every ``migrate`` (post_migrate), as the database owner role.
- Insert trigger: one identity per new row. ``SET LOCAL caseorg.sync_uuid = '<uuid>'`` before a
  single-row insert keeps a given uuid (for the future sync applier).
- Delete trigger: marks the identity ``deleted_at`` (the tombstone). A re-used pk gets a new identity.
- Change capture (S1): the insert, update and delete triggers also append one ``sync_syncchange`` row
  per changed row (op I/U/D) — the outbox other replicas pull from. While
  ``caseorg.sync_applying = '1'`` (``suppress_change_capture``) identities are still kept but nothing
  is captured, so changes applied from another replica are never echoed back.
- Push origin (S4): while ``caseorg.sync_origin = '<replica uuid>'`` (``tag_change_origin``) new
  identities and captured changes carry that replica as their origin instead of this one, so the hub
  records a desktop's pushed rows for other desktops without sending them back to the one that pushed.
"""

from __future__ import annotations

import uuid as uuid_mod
from contextlib import contextmanager

from django.db import connections, router, transaction

from . import registry

INSERT_TRIGGER = "caseorg_sync_ins"
DELETE_TRIGGER = "caseorg_sync_del"
UPDATE_TRIGGER = "caseorg_sync_upd"
TRIGGERS = (INSERT_TRIGGER, DELETE_TRIGGER, UPDATE_TRIGGER)

_FUNCTIONS_TEMPLATE = r"""
CREATE OR REPLACE FUNCTION caseorg_uuid_v7() RETURNS uuid
LANGUAGE plpgsql VOLATILE AS $$
DECLARE
    b bytea := uuid_send(gen_random_uuid());
    ts bytea := substring(int8send((extract(epoch FROM clock_timestamp()) * 1000)::bigint) FROM 3);
BEGIN
    -- 48-bit Unix time in ms, version 7, and gen_random_uuid's RFC 9562 variant bits (RFC 9562 §5.7).
    b := overlay(b PLACING ts FROM 1 FOR 6);
    b := set_byte(b, 6, (get_byte(b, 6) & 15) | 112);
    RETURN encode(b, 'hex')::uuid;
END $$;

CREATE OR REPLACE FUNCTION caseorg_sync_capturing() RETURNS boolean
LANGUAGE sql STABLE AS $$
    SELECT coalesce(current_setting('caseorg.sync_applying', true), '') <> '1'
$$;

CREATE OR REPLACE FUNCTION caseorg_sync_origin() RETURNS uuid
LANGUAGE plpgsql STABLE AS $$
BEGIN
    -- The replica a change comes from: this one, unless the hub is applying a desktop's push (S4).
    RETURN coalesce(nullif(current_setting('caseorg.sync_origin', true), '')::uuid, caseorg_replica_uuid());
END $$;

CREATE OR REPLACE FUNCTION caseorg_sync_identity_ins() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    forced uuid := nullif(current_setting('caseorg.sync_uuid', true), '')::uuid;
BEGIN
    EXECUTE format(
        'INSERT INTO sync_identity (table_name, row_pk, uuid, origin_replica, created_at) '
        'SELECT %L, (n.%I)::text, COALESCE($1, caseorg_uuid_v7()), caseorg_sync_origin(), now() '
        'FROM new_rows n '
        'ON CONFLICT (table_name, row_pk) WHERE deleted_at IS NULL DO NOTHING',
        TG_TABLE_NAME, TG_ARGV[0]
    ) USING forced;
    IF caseorg_sync_capturing() THEN
        {capture_I}
    END IF;
    RETURN NULL;
END $$;

CREATE OR REPLACE FUNCTION caseorg_sync_identity_upd() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF caseorg_sync_capturing() THEN
        {capture_U}
    END IF;
    RETURN NULL;
END $$;

CREATE OR REPLACE FUNCTION caseorg_sync_identity_del() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    -- Capture first, while the identity is still live, so the deleted row's uuid is always found.
    IF caseorg_sync_capturing() THEN
        {capture_D}
    END IF;
    EXECUTE format(
        'UPDATE sync_identity s SET deleted_at = now() FROM old_rows o '
        'WHERE s.table_name = %L AND s.row_pk = (o.%I)::text AND s.deleted_at IS NULL',
        TG_TABLE_NAME, TG_ARGV[0]
    );
    RETURN NULL;
END $$;
"""


def _capture_sql(op: str, rows: str) -> str:
    """plpgsql statement appending one outbox row per changed row, with the row's live sync uuid.

    Inlined in each trigger function because transition tables (new_rows/old_rows) are visible only there.
    """
    return (
        "EXECUTE format(\n"
        "            'INSERT INTO sync_syncchange (table_name, row_pk, row_uuid, op, origin_replica, changed_at) '\n"
        f"            'SELECT %L, s.row_pk, s.uuid, ''{op}'', caseorg_sync_origin(), now() '\n"
        f"            'FROM {rows} r JOIN sync_identity s ON s.table_name = %L AND s.row_pk = (r.%I)::text '\n"
        "            'AND s.deleted_at IS NULL ORDER BY s.row_pk',\n"
        "            TG_TABLE_NAME, TG_TABLE_NAME, TG_ARGV[0]\n"
        "        );"
    )


FUNCTIONS_SQL = (
    _FUNCTIONS_TEMPLATE.replace("{capture_I}", _capture_sql("I", "new_rows"))
    .replace("{capture_U}", _capture_sql("U", "new_rows"))
    .replace("{capture_D}", _capture_sql("D", "old_rows"))
)


def _replica_function_sql(replica_uuid) -> str:
    return (
        "CREATE OR REPLACE FUNCTION caseorg_replica_uuid() RETURNS uuid LANGUAGE sql IMMUTABLE "
        f"AS $$ SELECT '{uuid_mod.UUID(str(replica_uuid))}'::uuid $$"
    )


def current_replica(using: str = "default"):
    """This installation's Replica row, created (as a hub) on first use."""
    from .models import Replica

    # Newer code runs on the older schema during an upgrade: read only the columns every schema has.
    rows = Replica.objects.using(using).defer("instance_fingerprint")
    replica = rows.filter(pk=1).first()
    if replica is None:
        with connections[using].cursor() as cur:
            cur.execute("SELECT caseorg_uuid_v7()")
            new_uuid = cur.fetchone()[0]
            cur.execute("INSERT INTO sync_replica (id, uuid, name, role, created_at) "
                        "VALUES (1, %s, %s, %s, now()) ON CONFLICT (id) DO NOTHING",
                        [new_uuid, Replica._meta.get_field("name").default, Replica.Role.HUB])
        replica = rows.get(pk=1)
    return replica


def _existing_tables(cur) -> set[str]:
    cur.execute("SELECT tablename FROM pg_tables WHERE schemaname = current_schema()")
    return {r[0] for r in cur.fetchall()}


def _triggered_tables(cur) -> dict[str, set[str]]:
    cur.execute(
        "SELECT c.relname, t.tgname FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid "
        "JOIN pg_namespace n ON n.oid = c.relnamespace "
        "WHERE n.nspname = current_schema() AND t.tgname IN (%s, %s, %s)",
        list(TRIGGERS),
    )
    out: dict[str, set[str]] = {}
    for table, trigger in cur.fetchall():
        out.setdefault(table, set()).add(trigger)
    return out


def _targets(cur) -> list[tuple[str, str]]:
    """(table, pk column) for every identity model whose table exists."""
    existing = _existing_tables(cur)
    return [
        (m._meta.db_table, m._meta.pk.column)
        for m in registry.identity_models()
        if m._meta.db_table in existing
    ]


def _backfill(cur, table: str, pk: str) -> int:
    cur.execute(
        f'INSERT INTO sync_identity (table_name, row_pk, uuid, origin_replica, created_at) '
        f'SELECT %s, (t."{pk}")::text, caseorg_uuid_v7(), caseorg_replica_uuid(), now() FROM "{table}" t '
        f"WHERE NOT EXISTS (SELECT 1 FROM sync_identity s WHERE s.table_name = %s "
        f'AND s.row_pk = (t."{pk}")::text AND s.deleted_at IS NULL)',
        [table, table],
    )
    return cur.rowcount


def install_identity(using: str = "default", *, backfill_all: bool = False) -> dict:
    """Idempotently install functions + triggers and backfill newly covered tables."""
    conn = connections[using]
    report = {"triggers_added": [], "backfilled": {}}
    with transaction.atomic(using=using):
        with conn.cursor() as cur:
            if "sync_identity" not in _existing_tables(cur):
                return report  # sync's own migration hasn't run yet
            cur.execute(FUNCTIONS_SQL)
            replica = current_replica(using)
            cur.execute(_replica_function_sql(replica.uuid))
            triggered = _triggered_tables(cur)
            for table, pk in _targets(cur):
                have = triggered.get(table, set())
                new_table = INSERT_TRIGGER not in have
                if INSERT_TRIGGER not in have:
                    cur.execute(
                        f'CREATE TRIGGER {INSERT_TRIGGER} AFTER INSERT ON "{table}" '
                        f"REFERENCING NEW TABLE AS new_rows FOR EACH STATEMENT "
                        f"EXECUTE FUNCTION caseorg_sync_identity_ins('{pk}')"
                    )
                if DELETE_TRIGGER not in have:
                    cur.execute(
                        f'CREATE TRIGGER {DELETE_TRIGGER} AFTER DELETE ON "{table}" '
                        f"REFERENCING OLD TABLE AS old_rows FOR EACH STATEMENT "
                        f"EXECUTE FUNCTION caseorg_sync_identity_del('{pk}')"
                    )
                if UPDATE_TRIGGER not in have:
                    cur.execute(
                        f'CREATE TRIGGER {UPDATE_TRIGGER} AFTER UPDATE ON "{table}" '
                        f"REFERENCING NEW TABLE AS new_rows FOR EACH STATEMENT "
                        f"EXECUTE FUNCTION caseorg_sync_identity_upd('{pk}')"
                    )
                if set(TRIGGERS) - have:
                    report["triggers_added"].append(table)
                if new_table or backfill_all:
                    n = _backfill(cur, table, pk)
                    if n:
                        report["backfilled"][table] = n
    return report


SEED_OUTBOX_SQL = (
    "INSERT INTO sync_syncchange (table_name, row_pk, row_uuid, op, origin_replica, changed_at) "
    "SELECT s.table_name, s.row_pk, s.uuid, 'U', %s, now() FROM sync_identity s "
    "WHERE s.deleted_at IS NULL AND s.origin_replica = %s "
    "AND NOT EXISTS (SELECT 1 FROM sync_syncchange c WHERE c.table_name = s.table_name AND c.row_uuid = s.uuid) "
    "ORDER BY s.created_at, s.id"
)


def seed_outbox(replica_uuid, using: str = "default") -> int:
    """Queue every row made on this copy that never had a change recorded (it predates change capture, or came
    back from a raw restore), so a desktop that already holds cases sends all of them when it pairs. Rows pulled
    from a server are not this copy's (another origin) and are never queued. Idempotent; returns rows queued."""
    with connections[using].cursor() as cur:
        cur.execute(SEED_OUTBOX_SQL, [str(replica_uuid), str(replica_uuid)])
        return cur.rowcount


def check_identity(using: str = "default") -> dict:
    """Tables missing triggers and rows missing a live identity. Read-only."""
    conn = connections[using]
    missing_triggers, missing_rows = [], {}
    with conn.cursor() as cur:
        triggered = _triggered_tables(cur)
        for table, pk in _targets(cur):
            if triggered.get(table, set()) != set(TRIGGERS):
                missing_triggers.append(table)
            cur.execute(
                f'SELECT count(*) FROM "{table}" t WHERE NOT EXISTS (SELECT 1 FROM sync_identity s '
                f'WHERE s.table_name = %s AND s.row_pk = (t."{pk}")::text AND s.deleted_at IS NULL)',
                [table],
            )
            n = cur.fetchone()[0]
            if n:
                missing_rows[table] = n
    return {"missing_triggers": missing_triggers, "missing_rows": missing_rows,
            "ok": not missing_triggers and not missing_rows}


@contextmanager
def suppress_change_capture(using: str = "default"):
    """Apply changes from another replica without capturing them into the outbox.

    Runs the block in a transaction with ``caseorg.sync_applying = '1'``: identity triggers still
    run (and honour ``caseorg.sync_uuid``), but no ``sync_syncchange`` row is written. The setting
    is cleared on exit; on an error the rollback discards it.
    """
    conn = connections[using]
    with transaction.atomic(using=using):
        with conn.cursor() as cur:
            cur.execute("SELECT set_config('caseorg.sync_applying', '1', true)")
        yield
        with conn.cursor() as cur:
            cur.execute("SELECT set_config('caseorg.sync_applying', '', true)")


@contextmanager
def insert_with_uuid(row_uuid, using: str = "default"):
    """Give one local insert a shared identity, keeping normal outbox capture."""
    conn = connections[using]
    with transaction.atomic(using=using):
        with conn.cursor() as cur:
            cur.execute("SELECT current_setting('caseorg.sync_uuid', true)")
            previous = cur.fetchone()[0] or ""
            cur.execute("SELECT set_config('caseorg.sync_uuid', %s, true)", [str(uuid_mod.UUID(str(row_uuid)))])
        yield
        with conn.cursor() as cur:
            cur.execute("SELECT set_config('caseorg.sync_uuid', %s, true)", [previous])


@contextmanager
def tag_change_origin(replica_uuid, using: str = "default"):
    """Capture changes made in the block as coming from ``replica_uuid`` (a pushing desktop).

    Runs the block in a transaction with ``caseorg.sync_origin`` set; cleared on exit.
    """
    conn = connections[using]
    with transaction.atomic(using=using):
        with conn.cursor() as cur:
            cur.execute("SELECT set_config('caseorg.sync_origin', %s, true)", [str(uuid_mod.UUID(str(replica_uuid)))])
        yield
        with conn.cursor() as cur:
            cur.execute("SELECT set_config('caseorg.sync_origin', '', true)")


# --------------------------------------------------------------------------- lookups


def _identities(model):
    from .models import SyncIdentity

    db = router.db_for_read(model)
    return SyncIdentity.objects.using(db).filter(table_name=model._meta.db_table, deleted_at__isnull=True)


def uuid_for(obj) -> uuid_mod.UUID | None:
    """The sync uuid of one saved object, or None if it has none (e.g. a local-only model)."""
    return uuid_for_pk(type(obj), obj.pk)


def uuid_for_pk(model, pk) -> uuid_mod.UUID | None:
    """The sync uuid of the ``model`` row with this primary key, or None."""
    return _identities(model).filter(row_pk=str(pk)).values_list("uuid", flat=True).first()


def pk_for_uuid(model, uuid):
    """The primary key of the live ``model`` row with this sync uuid, or None."""
    row_pk = _identities(model).filter(uuid=uuid).values_list("row_pk", flat=True).first()
    return None if row_pk is None else model._meta.pk.to_python(row_pk)


def pks_for_uuids(model, uuids) -> dict:
    """{uuid: pk} for the live ``model`` rows with these sync uuids, in one query."""
    pk_field = model._meta.pk
    rows = _identities(model).filter(uuid__in=list(uuids)).values_list("uuid", "row_pk")
    return {u: pk_field.to_python(pk) for u, pk in rows}


def uuids_for(queryset) -> dict:
    """{pk: uuid} for every object in a queryset, in one query."""
    model = queryset.model
    pk_field = model._meta.pk
    pks = [str(pk) for pk in queryset.values_list("pk", flat=True)]
    rows = _identities(model).filter(row_pk__in=pks).values_list("row_pk", "uuid")
    return {pk_field.to_python(pk): u for pk, u in rows}


def object_for(model, uuid):
    """The live object of ``model`` with this sync uuid. Raises model.DoesNotExist."""
    pk = pk_for_uuid(model, uuid)
    if pk is None:
        raise model.DoesNotExist(f"No live {model._meta.label} with sync uuid {uuid}")
    return model._default_manager.get(pk=pk)
