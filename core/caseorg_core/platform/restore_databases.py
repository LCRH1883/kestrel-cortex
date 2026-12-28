"""The databases of a safe restore (``restore_plan``): the backup is unpacked into a database of its own beside the present
one, then the two change names.

Names, for a database called ``cortex``: ``cortex_restore_copy`` is the unpacked backup, ``cortex_before_restore`` the
old one after the swap. A database keeps its number (oid) when it is renamed, so after a crash the numbers tell which
is which. Both renames are in one transaction: there is never a moment without a database under the app's own name.

PostgreSQL renames a database only while nobody is connected to it. Nobody is thrown out of the present database: if
something is still connected, the restore stops. Only the backup's own copy is ever closed by force.
"""

from __future__ import annotations

import os
from contextlib import contextmanager, suppress
from pathlib import Path

import psycopg
from django.db import connection
from psycopg import sql

from . import processes, tools, upgrade
from .backups import BackupError

COPY, ASIDE = "_restore_copy", "_before_restore"
LOCK_KEY = 7_026_120_605  # "only one restore at a time", held in the maintenance database
LONGEST = 3600


def names() -> tuple[str, str, str]:
    """(present, copy, aside)."""
    present = upgrade.db_params()["dbname"]
    if os.environ.get("PYTEST_CURRENT_TEST") and not present.startswith("test_"):
        raise RuntimeError(f"Refusing to restore over non-test database {present!r} during tests")
    if len((present + ASIDE).encode()) > 63:
        raise BackupError("The database's name is too long to restore safely. Nothing was changed.")
    return present, present + COPY, present + ASIDE


def admin() -> psycopg.Connection:
    """A connection beside the app's database, because a database cannot be renamed from inside."""
    return upgrade._raw_connect(dbname="postgres")


@contextmanager
def only_one():
    with admin() as conn:
        # Of this database only: the same PostgreSQL may hold another copy of the app.
        if not conn.execute("SELECT pg_try_advisory_lock(hashtextextended(%s, %s))", [names()[0], LOCK_KEY]).fetchone()[0]:
            raise BackupError("Another restore is running. Nothing was changed.")
        try:
            yield
        finally:  # closing gives it back too, but only once PostgreSQL has noticed
            with suppress(psycopg.Error):
                conn.execute("SELECT pg_advisory_unlock(hashtextextended(%s, %s))", [names()[0], LOCK_KEY])


def oids() -> dict[str, int]:
    """{name: number} of those of the three that exist."""
    with admin() as conn:
        return dict(conn.execute("SELECT datname, oid::bigint FROM pg_database WHERE datname = ANY(%s)",
                                 [list(names())]).fetchall())


def may_swap() -> bool:
    with admin() as conn:
        return conn.execute(
            "SELECT r.rolsuper OR (r.rolcreatedb AND r.rolbypassrls AND d.datdba = r.oid) FROM pg_roles r, pg_database d "
            "WHERE r.rolname = current_user AND d.datname = %s", [names()[0]]).fetchone()[0]


def data_folder() -> Path | None:
    """Where the databases are on this computer; None when they are elsewhere."""
    with admin() as conn:
        folder = Path(conn.execute("SHOW data_directory").fetchone()[0])
    try:
        return folder if folder.is_dir() else None
    except OSError:
        return None


def drop(name: str) -> None:
    present, copy, aside = names()
    if name not in (copy, aside):
        raise RuntimeError(f"Refusing to delete the database {name!r}")
    with admin() as conn:
        conn.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name)))


def make_copy(db_dump: Path) -> int:
    """Unpack the backup's database beside the present one. Returns its number."""
    present, copy, _ = names()
    drop(copy)
    with admin() as conn:
        encoding, collate, ctype = conn.execute(
            "SELECT pg_encoding_to_char(encoding), datcollate, datctype FROM pg_database WHERE datname = %s",
            [present]).fetchone()
        conn.execute(sql.SQL("CREATE DATABASE {} TEMPLATE template0 ENCODING {} LC_COLLATE {} LC_CTYPE {}").format(
            sql.Identifier(copy), sql.Literal(encoding), sql.Literal(collate), sql.Literal(ctype)))
    done = processes.run(
        [tools.require("pg_restore"), "--no-owner", "--no-privileges", "--exit-on-error", "--single-transaction",
         "--no-password", *upgrade._pg_args(), "-d", copy, str(db_dump)],
        env=upgrade._pg_env(), capture_output=True, text=True, timeout=LONGEST)
    if done.returncode != 0:
        tail = (done.stderr or done.stdout or "").strip().splitlines()[-1:] or ["unknown error"]
        raise BackupError(f"The backup's database could not be unpacked ({tail[0]}). Nothing was changed.")
    return oids()[copy]


def others_connected() -> int:
    """How many other programs use the present database. This process's own connection is closed first."""
    connection.close()
    with admin() as conn:
        return conn.execute("SELECT count(*) FROM pg_stat_activity WHERE datname = %s AND backend_type = 'client backend'",
                            [names()[0]]).fetchone()[0]


def _rename(conn, old: str, new: str) -> None:
    conn.execute(sql.SQL("ALTER DATABASE {} RENAME TO {}").format(sql.Identifier(old), sql.Identifier(new)))


def _close_all(conn, name: str) -> None:
    conn.execute("SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = %s", [name])


def swap() -> None:
    """The backup's copy takes the app's name; the present database is kept aside. Both or neither."""
    present, copy, aside = names()
    connection.close()
    with admin() as conn:
        _close_all(conn, copy)
        try:
            with conn.transaction():
                _rename(conn, present, aside)
                _rename(conn, copy, present)
        except psycopg.errors.ObjectInUse as exc:
            raise BackupError("A part of the app is still using the database. Nothing was changed.") from exc


def swap_back() -> None:
    """The old database gets its name back; the backup's copy goes back beside it."""
    present, copy, aside = names()
    connection.close()
    with admin() as conn:
        for attempt in range(5):  # whatever was started on the copy may still be connecting
            _close_all(conn, present)
            try:
                with conn.transaction():
                    _rename(conn, present, copy)
                    _rename(conn, aside, present)
                return
            except psycopg.errors.ObjectInUse:
                if attempt == 4:
                    raise
