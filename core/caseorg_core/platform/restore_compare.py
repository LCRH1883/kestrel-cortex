"""What a restore would change: the unpacked backup beside the present database. Reads both, changes neither.

Records are matched by their sync identity (``sync_identity``), never by number alone, and compared over the columns
both databases have, so a backup from an older version can be compared too.

- ``kinds``: per kind of record, how many exist only now (they would go), differ (they would go back), or exist only in
  the backup (they would come back).
- ``erased``: evidence and cases erased for good since the backup that would come back. A sealed one is counted without
  its name.
- ``marks_lost``: "not for court" marks and seals that hold now and would not hold after the restore, on evidence the
  backup also has. Kept after the restore, as identities without names, so the marks can be set again.
- ``unsent``: changes this computer has not sent to the office server. No other copy has them.
"""

from __future__ import annotations

import hashlib

import psycopg
from psycopg import sql

from caseorg_core.audit.models import AuditEvent
from caseorg_core.cases.models import Proceeding
from caseorg_core.chats.models import ChatPrivilegeMark, ChatSource
from caseorg_core.documents.models import Acquisition, EvidenceItem
from caseorg_core.review.models import PrivilegeAssessment, Restriction
from caseorg_core.sync import registry

from . import backup_check, upgrade

TOO_OLD = "This backup is too old to compare with your data, so it cannot be restored here. Nothing was changed."

# What changes by itself, or by looking, checking and backing up: a plan does not expire because of these.
NOT_WORK = {"audit_auditevent", "core_backuprecord", "core_backupschedule", "core_listpreference",
            "ai_mcptoken", "documents_storagevolume", "sync_syncpeer"}


def connect(database: str):
    conn = upgrade._raw_connect(dbname=database)
    conn.execute("SET TimeZone = 'UTC'")
    conn.execute("SET default_transaction_read_only = on")
    conn.execute("SELECT set_config('caseorg.rls_bypass', 'on', false)")
    return conn


def _columns(conn) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for table, column in conn.execute(
            "SELECT table_name, column_name FROM information_schema.columns WHERE table_schema = 'public' "
            "ORDER BY table_name, ordinal_position"):
        found.setdefault(table, []).append(column)
    return found


def _count(conn, table: str) -> int:
    return conn.execute(sql.SQL("SELECT count(*) FROM {}").format(sql.Identifier("public", table))).fetchone()[0]


def counts(database: str) -> dict[str, int]:
    with connect(database) as conn:
        return {table: _count(conn, table) for table in upgrade.table_names(conn.cursor())}


# --------------------------------------------------------------------------- has anything changed since?


def marker(database: str) -> str:
    """A fingerprint of the work in a database. Any record added, changed or deleted gives another one: PostgreSQL
    stamps every row with the transaction that wrote it."""
    digest = hashlib.sha256()
    with connect(database) as conn:
        columns = _columns(conn)
        for table in upgrade.table_names(conn.cursor()):
            if table in NOT_WORK or table.startswith(upgrade.VOLATILE_PREFIXES):
                continue
            stamp = sql.SQL("coalesce(sum(xmin::text::bigint), 0)::text")
            if table == "auth_user":  # signing in writes the time into the account
                kept = sql.SQL(", ").join(sql.Identifier(c) for c in columns[table] if c != "last_login")
                stamp = sql.SQL("coalesce(string_agg(md5(ROW({})::text), '' ORDER BY id), '')").format(kept)
            query = sql.SQL("SELECT count(*), {} FROM {}").format(stamp, sql.Identifier("public", table))
            args = []
            if table in ("sync_identity", "sync_syncchange"):
                query += sql.SQL(" WHERE NOT table_name = ANY(%s)")
                args = [sorted(NOT_WORK)]
            digest.update(repr((table, *conn.execute(query, args).fetchone())).encode())
        if "sync_syncpeer" in columns:
            digest.update(repr(conn.execute("SELECT last_pushed_cursor FROM sync_syncpeer ORDER BY id").fetchall()).encode())
    return digest.hexdigest()


# --------------------------------------------------------------------------- records


def _rows(conn, model, columns: list[str]) -> dict:
    """{identity: fingerprint of the record}."""
    table = model._meta.db_table
    row = sql.SQL(", ").join(sql.Identifier("t", c) for c in columns)
    return dict(conn.execute(sql.SQL(
        "SELECT i.uuid, md5(ROW({})::text) FROM public.sync_identity i JOIN {} t ON t.{}::text = i.row_pk "
        "WHERE i.table_name = %s AND i.deleted_at IS NULL").format(
            row, sql.Identifier("public", table), sql.Identifier(model._meta.pk.column)), [table]))


def _kinds(now, then) -> tuple[list[dict], int, dict]:
    """(the kinds that differ, records both have, {table: identities only in the backup})."""
    here, there = _columns(now), _columns(then)
    kinds, shared, back = [], 0, {}
    for model in registry.identity_models():
        table = model._meta.db_table
        if model is AuditEvent or table not in here:
            continue
        columns = [c for c in here[table] if c in set(there.get(table, ()))]
        mine = _rows(now, model, columns or here[table])
        theirs = _rows(then, model, columns) if columns else {}
        both = mine.keys() & theirs.keys()
        shared += len(both)
        back[table] = theirs.keys() - mine.keys()
        row = {"model": model._meta.label, "kind": str(model._meta.verbose_name_plural), "only_now": len(mine) - len(both),
               "changed": sum(mine[u] != theirs[u] for u in both), "only_in_backup": len(back[table])}
        if row["only_now"] or row["changed"] or row["only_in_backup"]:
            kinds.append(row)
    return kinds, shared, back


# --------------------------------------------------------------------------- not for court, sealed

# Each gives (kind, the evidence item's identity, what the mark covers). A newer decision that still holds the same item
# back is the same mark, so an assessment is known by what it covers and not by its own row.
_UUID = "(SELECT uuid::text FROM sync_identity WHERE table_name = '{table}' AND row_pk = {key}::text AND deleted_at IS NULL)"


def _uuid(model, key: str) -> str:
    return _UUID.format(table=model._meta.db_table, key=key)


def _marks_sql() -> str:
    return f"""
        SELECT 'not_for_court', {_uuid(EvidenceItem, 'a.item_id')},
               concat_ws(':', a.version_id, '/', a.acquisition_id, '/', a.proceeding_id)
          FROM {PrivilegeAssessment._meta.db_table} a
         WHERE a.state = ANY(%(holding)s)
           AND NOT EXISTS (SELECT 1 FROM {PrivilegeAssessment._meta.db_table} n WHERE n.supersedes_id = a.id)
        UNION ALL
        SELECT CASE r.category WHEN 'sealed' THEN 'sealed' ELSE 'restricted' END,
               {_uuid(EvidenceItem, 'coalesce(r.item_id, q.evidence_item_id)')}, {_uuid(Restriction, 'r.id')}
          FROM {Restriction._meta.db_table} r LEFT JOIN {Acquisition._meta.db_table} q ON q.id = r.acquisition_id
         WHERE r.active"""


def _chat_marks_sql() -> str:
    return f"""
        SELECT 'messages_not_for_court', {_uuid(ChatSource, 'm.source_id')}, {_uuid(ChatPrivilegeMark, 'm.id')}
          FROM {ChatPrivilegeMark._meta.db_table} m WHERE m.removed_at IS NULL"""


def _marks(conn) -> set[tuple]:
    tables = _columns(conn)
    found = set(conn.execute(_marks_sql(), {"holding": [str(s) for s in PrivilegeAssessment.HOLDING]}).fetchall())
    if ChatPrivilegeMark._meta.db_table in tables:
        found |= set(conn.execute(_chat_marks_sql()).fetchall())
    return {tuple(row) for row in found if row[1]}


def _live(conn, *models) -> set[str]:
    return {row[0] for row in conn.execute(
        "SELECT uuid::text FROM sync_identity WHERE table_name = ANY(%s) AND deleted_at IS NULL",
        [[m._meta.db_table for m in models]])}


def marks_now() -> set[tuple[str, str]]:
    """{(kind, identity)} that hold in the present database."""
    with connect(upgrade.db_params()["dbname"]) as conn:
        return {(kind, uuid) for kind, uuid, _ in _marks(conn)}


def _marks_lost(now, then) -> list[dict]:
    lost, kept = _marks(now) - _marks(then), _live(then, EvidenceItem, ChatSource)
    return [{"kind": kind, "uuid": uuid} for kind, uuid, _ in sorted(lost) if uuid in kept]


# --------------------------------------------------------------------------- erased for good


def _erased(then, back: dict) -> dict:
    """Evidence and cases leave a database only by being erased for good (the Trash keeps them)."""
    items, cases = back.get(EvidenceItem._meta.db_table, set()), back.get(Proceeding._meta.db_table, set())
    sealed = {uuid for kind, uuid, _ in _marks(then) if kind != "not_for_court"}
    found = []
    for model, uuids, name in ((Proceeding, cases, "coalesce(nullif(t.label, ''), nullif(t.title, ''), t.code)"),
                               (EvidenceItem, items, "t.label || ' ' || t.title")):
        rows = then.execute(
            f"SELECT i.uuid::text, {name} FROM sync_identity i JOIN {model._meta.db_table} t ON t.id::text = i.row_pk "
            "WHERE i.table_name = %s AND i.uuid = ANY(%s) ORDER BY 2", [model._meta.db_table, list(uuids)]).fetchall()
        found += [{"model": model._meta.label, "uuid": uuid, "name": None if uuid in sealed else text}
                  for uuid, text in rows]
    return {"cases": len(cases), "items": len(items), "named": found}


# --------------------------------------------------------------------------- the whole comparison


def _sign_in_differs(now, then, user) -> bool:
    query = "SELECT username, password FROM auth_user WHERE id = %s"
    return now.execute(query, [user.pk]).fetchone() != then.execute(query, [user.pk]).fetchone()


def compare(present: str, copy: str, *, user) -> dict:
    try:
        return _compare(present, copy, user)
    except (psycopg.errors.UndefinedColumn, psycopg.errors.UndefinedTable) as exc:
        raise backup_check.NotGood("too_old", TOO_OLD) from exc


def _compare(present: str, copy: str, user) -> dict:
    from caseorg_core.sync import pause
    from caseorg_core.sync.models import SyncPeer

    with connect(present) as now, connect(copy) as then:
        kinds, shared, back = _kinds(now, then)
        peer = SyncPeer.objects.filter(pk=1).first()
        return {
            "kinds": kinds,
            "shared": shared,  # 0: the backup was made from other data than this computer's
            "activity_only_now": _count(now, "audit_auditevent") - _count(then, "audit_auditevent"),
            "marks_lost": _marks_lost(now, then),
            "erased": _erased(then, back),
            "unsent": pause.waiting(peer, user) if peer else None,  # None: not paired with an office server
            "sign_in_differs": _sign_in_differs(now, then, user),
        }


def syncs_others(database: str) -> bool:
    """Other computers sync with this copy, so it must keep its identity: no restore from inside the app."""
    with connect(database) as conn:
        return "sync_syncdevice" in _columns(conn) and _count(conn, "sync_syncdevice") > 0
