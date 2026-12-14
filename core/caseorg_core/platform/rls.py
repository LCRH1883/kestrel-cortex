"""PostgreSQL non-superuser role provisioning and Row-Level Security (RLS) helpers.

Defence in depth for sensitive tables:
- ``review_privilegeassessment``
- ``review_restriction``
- ``documents_usegrant``
- ``ai_mcptoken``
- ``correspondence_mailaccount``

Tables use ``ENABLE ROW LEVEL SECURITY`` (not ``FORCE``) so the table-owner role
used for Django migrations and backups is not locked out, while the runtime
application role (``NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS``) is
subject to RLS and must set ``caseorg.actor_id`` (or ``caseorg.rls_bypass=on``
for trusted service tasks) via ``set_rls_context``.
"""

from __future__ import annotations

from contextlib import contextmanager
from typing import Any

from django.db import DatabaseError, connection as django_connection
from psycopg import sql

SENSITIVE_TABLES: tuple[str, ...] = (
    "review_privilegeassessment",
    "review_restriction",
    "documents_usegrant",
    "ai_mcptoken",
    "correspondence_mailaccount",
)

POLICY_NAME = "caseorg_actor_context_policy"
DEFAULT_APP_ROLE = "caseorg_app"

_POLICY_EXPR = (
    "current_setting('caseorg.rls_bypass', true) = 'on' "
    "OR COALESCE(current_setting('caseorg.actor_id', true), '') ~ '^[0-9]+$'"
)


def set_rls_context(
    cursor: Any,
    *,
    actor_id: int | str | None = None,
    destination: str | None = None,
    bypass: bool = False,
    local: bool = True,
) -> None:
    """Set PostgreSQL session/transaction-local RLS context variables.

    With ``local=True`` (the default), settings are scoped to the current
    transaction (equivalent to ``SET LOCAL``) and automatically clear on
    commit or rollback.
    """
    actor_val = "" if actor_id is None else str(int(actor_id))
    cursor.execute("SELECT set_config(%s, %s, %s)", ["caseorg.actor_id", actor_val, local])
    if destination is not None:
        cursor.execute("SELECT set_config(%s, %s, %s)", ["caseorg.destination", str(destination), local])
    cursor.execute(
        "SELECT set_config(%s, %s, %s)",
        ["caseorg.rls_bypass", "on" if bypass else "off", local],
    )


def clear_rls_context(cursor: Any, *, local: bool = True) -> None:
    """Clear RLS context variables on the given cursor."""
    cursor.execute("SELECT set_config(%s, %s, %s)", ["caseorg.actor_id", "", local])
    cursor.execute("SELECT set_config(%s, %s, %s)", ["caseorg.destination", "", local])
    cursor.execute("SELECT set_config(%s, %s, %s)", ["caseorg.rls_bypass", "off", local])


def _restore_rls_context(
    db_conn: Any,
    prev_actor: str | None,
    prev_dest: str | None,
    prev_bypass: str | None,
) -> None:
    """Restore previous session RLS GUCs without masking an active exception or broken transaction."""
    if db_conn.connection is None:
        return
    if getattr(db_conn, "needs_rollback", False):
        if not getattr(db_conn, "in_atomic_block", False):
            db_conn.close()
        return
    try:
        with db_conn.cursor() as cur:
            cur.execute("SELECT set_config(%s, %s, false)", ["caseorg.actor_id", prev_actor or ""])
            cur.execute("SELECT set_config(%s, %s, false)", ["caseorg.destination", prev_dest or ""])
            cur.execute(
                "SELECT set_config(%s, %s, false)",
                ["caseorg.rls_bypass", "on" if prev_bypass == "on" else "off"],
            )
    except DatabaseError:
        if not getattr(db_conn, "in_atomic_block", False):
            try:
                db_conn.close()
            except Exception:
                pass


@contextmanager
def rls_context(
    *,
    actor_id: int | str | None = None,
    destination: str | None = None,
    bypass: bool = False,
    conn: Any = None,
):
    """Scope PostgreSQL RLS context variables across autocommit and atomic blocks."""
    db_conn = conn or django_connection
    if db_conn.vendor != "postgresql":
        yield
        return
    with db_conn.cursor() as cur:
        cur.execute(
            "SELECT current_setting('caseorg.actor_id', true), "
            "current_setting('caseorg.destination', true), "
            "current_setting('caseorg.rls_bypass', true)"
        )
        prev_actor, prev_dest, prev_bypass = cur.fetchone() or (None, None, None)
        set_rls_context(
            cur,
            actor_id=actor_id,
            destination=destination,
            bypass=bypass,
            local=False,
        )
    try:
        yield
    finally:
        _restore_rls_context(db_conn, prev_actor, prev_dest, prev_bypass)


class RlsContextMiddleware:
    """Bind PostgreSQL RLS context (``caseorg.actor_id``) to the authenticated user per request."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, "user", None)
        if user is None or not getattr(user, "is_authenticated", False) or user.pk is None:
            return self.get_response(request)
        with rls_context(actor_id=user.pk):
            return self.get_response(request)


def _ensure_app_role(cursor: Any, app_role: str, app_password: str | None) -> None:
    cursor.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", [app_role])
    exists = cursor.fetchone() is not None
    role_ident = sql.Identifier(app_role)

    if not exists:
        if app_password:
            cursor.execute(
                sql.SQL(
                    "CREATE ROLE {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS PASSWORD {}"
                ).format(role_ident, sql.Literal(app_password))
            )
        else:
            cursor.execute(
                sql.SQL("CREATE ROLE {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS").format(
                    role_ident
                )
            )
    else:
        cursor.execute(
            sql.SQL("ALTER ROLE {} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOBYPASSRLS").format(
                role_ident
            )
        )
        if app_password:
            cursor.execute(
                sql.SQL("ALTER ROLE {} PASSWORD {}").format(role_ident, sql.Literal(app_password))
            )

    cursor.execute("SELECT current_database()")
    db_name = cursor.fetchone()[0]
    db_ident = sql.Identifier(db_name)

    cursor.execute(sql.SQL("GRANT CONNECT ON DATABASE {} TO {}").format(db_ident, role_ident))
    cursor.execute(sql.SQL("GRANT USAGE ON SCHEMA public TO {}").format(role_ident))
    cursor.execute(
        sql.SQL("GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {}").format(
            role_ident
        )
    )
    cursor.execute(
        sql.SQL("GRANT USAGE, SELECT, UPDATE ON ALL SEQUENCES IN SCHEMA public TO {}").format(role_ident)
    )
    cursor.execute(
        sql.SQL(
            "ALTER DEFAULT PRIVILEGES IN SCHEMA public "
            "GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO {}"
        ).format(role_ident)
    )
    cursor.execute(
        sql.SQL(
            "ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT USAGE, SELECT, UPDATE ON SEQUENCES TO {}"
        ).format(role_ident)
    )


def apply_rls(
    connection: Any,
    *,
    app_role: str | None = None,
    app_password: str | None = None,
) -> dict[str, Any]:
    """Idempotently provision the non-superuser role (if given) and enable RLS policies.

    Returns the post-apply ``rls_status(connection)`` report.
    """
    with connection.cursor() as cur:
        if app_role:
            _ensure_app_role(cur, app_role, app_password)

        cur.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public' AND tablename = ANY(%s)",
            [list(SENSITIVE_TABLES)],
        )
        existing = {row[0] for row in cur.fetchall()}

        policy_ident = sql.Identifier(POLICY_NAME)
        for table in SENSITIVE_TABLES:
            if table not in existing:
                continue
            tbl_ident = sql.Identifier("public", table)
            cur.execute(sql.SQL("ALTER TABLE {} ENABLE ROW LEVEL SECURITY").format(tbl_ident))
            cur.execute(sql.SQL("DROP POLICY IF EXISTS {} ON {}").format(policy_ident, tbl_ident))
            cur.execute(
                sql.SQL(
                    "CREATE POLICY {} ON {} FOR ALL USING (" + _POLICY_EXPR + ") WITH CHECK (" + _POLICY_EXPR + ")"
                ).format(policy_ident, tbl_ident)
            )

    return rls_status(connection)


def rls_status(connection: Any) -> dict[str, Any]:
    """Inspect current PostgreSQL role privileges and RLS status on sensitive tables."""
    with connection.cursor() as cur:
        cur.execute(
            """
            SELECT current_user, r.rolsuper, r.rolbypassrls, r.rolcreatedb, r.rolcreaterole
            FROM pg_roles r
            WHERE r.rolname = current_user
            """
        )
        row = cur.fetchone()
        current_user, rolsuper, rolbypassrls, rolcreatedb, rolcreaterole = (
            row if row is not None else ("unknown", True, True, True, True)
        )

        cur.execute(
            """
            SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity
            FROM pg_class c
            JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE n.nspname = 'public' AND c.relname = ANY(%s)
            """,
            [list(SENSITIVE_TABLES)],
        )
        rel_info = {r[0]: (bool(r[1]), bool(r[2])) for r in cur.fetchall()}

        cur.execute(
            """
            SELECT tablename, policyname
            FROM pg_policies
            WHERE schemaname = 'public' AND tablename = ANY(%s)
            ORDER BY tablename, policyname
            """,
            [list(SENSITIVE_TABLES)],
        )
        policies_by_table: dict[str, list[str]] = {t: [] for t in SENSITIVE_TABLES}
        for tablename, policyname in cur.fetchall():
            policies_by_table.setdefault(tablename, []).append(policyname)

    tables: dict[str, dict[str, Any]] = {}
    enabled_count = 0
    for table in SENSITIVE_TABLES:
        exists = table in rel_info
        rls_enabled, rls_forced = rel_info.get(table, (False, False))
        policies = policies_by_table.get(table, [])
        if exists and rls_enabled and policies:
            enabled_count += 1
        tables[table] = {
            "exists": exists,
            "rls_enabled": rls_enabled,
            "rls_forced": rls_forced,
            "policies": policies,
        }

    is_non_superuser = (not rolsuper) and (not rolbypassrls)
    all_rls_enabled = enabled_count == len(SENSITIVE_TABLES)

    return {
        "current_user": current_user,
        "rolsuper": bool(rolsuper),
        "rolbypassrls": bool(rolbypassrls),
        "rolcreatedb": bool(rolcreatedb),
        "rolcreaterole": bool(rolcreaterole),
        "is_non_superuser": is_non_superuser,
        "tables": tables,
        "rls_enabled_count": enabled_count,
        "rls_total_count": len(SENSITIVE_TABLES),
        "all_rls_enabled": all_rls_enabled,
        "hardened": is_non_superuser and all_rls_enabled,
    }
