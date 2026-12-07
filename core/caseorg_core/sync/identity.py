"""Replica-independent row identities (UUIDv7) kept in ``sync_identity`` by PostgreSQL triggers.

- ``install_identity()`` creates the SQL functions, adds statement-level triggers to every table whose
  model is classified immutable/mutable/safety/derived_kept (sync/registry.py), and backfills rows of
  newly covered tables. It runs after every ``migrate`` (post_migrate), as the database owner role.
- Insert trigger: one identity per new row. ``SET LOCAL caseorg.sync_uuid = '<uuid>'`` before a
  single-row insert keeps a given uuid (for the future sync applier).
- Delete trigger: marks the identity ``deleted_at`` (the tombstone). A re-used pk gets a new identity.
"""

from __future__ import annotations

import uuid as uuid_mod

from django.db import connections, router, transaction

from . import registry

INSERT_TRIGGER = "caseorg_sync_ins"
DELETE_TRIGGER = "caseorg_sync_del"

FUNCTIONS_SQL = r"""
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

CREATE OR REPLACE FUNCTION caseorg_sync_identity_ins() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    forced uuid := nullif(current_setting('caseorg.sync_uuid', true), '')::uuid;
BEGIN
    EXECUTE format(
        'INSERT INTO sync_identity (table_name, row_pk, uuid, origin_replica, created_at) '
        'SELECT %L, (n.%I)::text, COALESCE($1, caseorg_uuid_v7()), caseorg_replica_uuid(), now() '
        'FROM new_rows n '
        'ON CONFLICT (table_name, row_pk) WHERE deleted_at IS NULL DO NOTHING',
        TG_TABLE_NAME, TG_ARGV[0]
    ) USING forced;
    RETURN NULL;
END $$;

CREATE OR REPLACE FUNCTION caseorg_sync_identity_del() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    EXECUTE format(
        'UPDATE sync_identity s SET deleted_at = now() FROM old_rows o '
        'WHERE s.table_name = %L AND s.row_pk = (o.%I)::text AND s.deleted_at IS NULL',
        TG_TABLE_NAME, TG_ARGV[0]
    );
    RETURN NULL;
END $$;
"""


def _replica_function_sql(replica_uuid) -> str:
    return (
        "CREATE OR REPLACE FUNCTION caseorg_replica_uuid() RETURNS uuid LANGUAGE sql IMMUTABLE "
        f"AS $$ SELECT '{uuid_mod.UUID(str(replica_uuid))}'::uuid $$"
    )


def current_replica(using: str = "default"):
    """This installation's Replica row, created (as a hub) on first use."""
    from .models import Replica

    replica = Replica.objects.using(using).filter(pk=1).first()
    if replica is None:
        with connections[using].cursor() as cur:
            cur.execute("SELECT caseorg_uuid_v7()")
            new_uuid = cur.fetchone()[0]
        replica, _ = Replica.objects.using(using).get_or_create(pk=1, defaults={"uuid": new_uuid})
    return replica


def _existing_tables(cur) -> set[str]:
    cur.execute("SELECT tablename FROM pg_tables WHERE schemaname = current_schema()")
    return {r[0] for r in cur.fetchall()}


def _triggered_tables(cur) -> dict[str, set[str]]:
    cur.execute(
        "SELECT c.relname, t.tgname FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid "
        "JOIN pg_namespace n ON n.oid = c.relnamespace "
        "WHERE n.nspname = current_schema() AND t.tgname IN (%s, %s)",
        [INSERT_TRIGGER, DELETE_TRIGGER],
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
                if new_table:
                    report["triggers_added"].append(table)
                if new_table or backfill_all:
                    n = _backfill(cur, table, pk)
                    if n:
                        report["backfilled"][table] = n
    return report


def check_identity(using: str = "default") -> dict:
    """Tables missing triggers and rows missing a live identity. Read-only."""
    conn = connections[using]
    missing_triggers, missing_rows = [], {}
    with conn.cursor() as cur:
        triggered = _triggered_tables(cur)
        for table, pk in _targets(cur):
            if triggered.get(table, set()) != {INSERT_TRIGGER, DELETE_TRIGGER}:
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


# --------------------------------------------------------------------------- lookups


def _identities(model):
    from .models import SyncIdentity

    db = router.db_for_read(model)
    return SyncIdentity.objects.using(db).filter(table_name=model._meta.db_table, deleted_at__isnull=True)


def uuid_for(obj) -> uuid_mod.UUID | None:
    """The sync uuid of one saved object, or None if it has none (e.g. a local-only model)."""
    return _identities(type(obj)).filter(row_pk=str(obj.pk)).values_list("uuid", flat=True).first()


def uuids_for(queryset) -> dict:
    """{pk: uuid} for every object in a queryset, in one query."""
    model = queryset.model
    pk_field = model._meta.pk
    pks = [str(pk) for pk in queryset.values_list("pk", flat=True)]
    rows = _identities(model).filter(row_pk__in=pks).values_list("row_pk", "uuid")
    return {pk_field.to_python(pk): u for pk, u in rows}


def object_for(model, uuid):
    """The live object of ``model`` with this sync uuid. Raises model.DoesNotExist."""
    row_pk = _identities(model).filter(uuid=uuid).values_list("row_pk", flat=True).first()
    if row_pk is None:
        raise model.DoesNotExist(f"No live {model._meta.label} with sync uuid {uuid}")
    return model._default_manager.get(pk=model._meta.pk.to_python(row_pk))
