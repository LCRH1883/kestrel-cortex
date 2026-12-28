"""Interrupted and failed multi-migration upgrades recover without manual SQL. Synthetic data only.

Each test rolls the real ``sync``, ``analysis`` and ``arguments`` apps back by one migration, so the upgrade
has several real migrations to apply, and seeds a paired desktop: replica, peer cursors, an unsent outbox
row and a vault file. ``manage.py upgrade`` then runs in a child process with a throwaway app whose
migration sits in the middle of the plan (after the sync migration, before the arguments one) and blocks;
the test SIGKILLs the child there. Afterwards the next run must find the unfinished upgrade, keep the
original restore point and either finish or restore. Every table that existed before must be unchanged
(evidence links included), apart from the upgrade log and its audit/outbox rows.

These tests drop and restore the *test* database's public schema; upgrade.restore refuses to do that to a
database whose name doesn't start with "test_".
"""

from __future__ import annotations

import hashlib
import os
import signal
import subprocess
import sys
import textwrap
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

import pytest
from django.conf import settings as django_settings
from django.db import DatabaseError, connection
from django.db.migrations.executor import MigrationExecutor
from psycopg import sql

from caseorg_core.audit.actions import UPGRADE
from caseorg_core.platform import upgrade, version
from caseorg_core.platform.test_upgrade import REAL_SCHEMA_STATE, _exit_code, _make_blob
from caseorg_core.review.upload_backfill import MIGRATION_WRITES

ROLLED_BACK_APPS = ("sync", "analysis", "arguments")
UPGRADE_ROWS = {"core_appupgrade"}  # the upgrade log itself; its audit/outbox rows are filtered below
EVIDENCE_LINK_TABLES = ("analysis_linkbasis", "arguments_evidenceuse")
STRAY_TABLE = "w2kill_stray"
# Data migrations change rows, not only the schema. A completed upgrade may change what they write, declared next to
# each one; the sync identity and outbox rows of the tables they write are checked apart from all other such rows.
SYNC_BOOKKEEPING = ("sync_identity", "sync_syncchange")
DATA_MIGRATION_TABLES = tuple(t for t in MIGRATION_WRITES if t not in SYNC_BOOKKEEPING)
DATA_MIGRATION_ROWS = tuple(f"{t} (rows of data-migration tables)" for t in SYNC_BOOKKEEPING if t in MIGRATION_WRITES)
assert not set(DATA_MIGRATION_TABLES) & set(EVIDENCE_LINK_TABLES)


def _leaf(app: str):
    graph = MigrationExecutor(connection).loader.graph
    leaf, = graph.leaf_nodes(app)
    return leaf


def _old_targets() -> list[tuple[str, str]]:
    graph = MigrationExecutor(connection).loader.graph
    targets = []
    for app in ROLLED_BACK_APPS:
        leaf = _leaf(app)
        parent, = [p.key for p in graph.node_map[leaf].parents if p.key[0] == app]
        targets.append(parent)
    return targets


def _models_of_this_schema():
    """The models as they were when the migrations applied now were written. Today's models name columns the old
    schema does not have yet."""
    loader = MigrationExecutor(connection).loader
    return loader.project_state([key for key in loader.applied_migrations if key in loader.graph.nodes]).apps


class Snapshot(dict):
    """{table: (row count, checksum)}, plus the columns each checksum covers (``columns``)."""

    columns: dict[str, list[str]]


def _columns(cur, name: str) -> list[str]:
    cur.execute("SELECT column_name FROM information_schema.columns WHERE table_schema = 'public' "
                "AND table_name = %s ORDER BY ordinal_position", [name])
    return [r[0] for r in cur.fetchall()]


def snapshot(like: Snapshot | None = None) -> Snapshot:
    """Row count and checksum of every public table, ignoring the upgrade's own log rows.

    ``like``: checksum only the columns an earlier snapshot had, so a column a migration added is not a change.
    """
    tables = Snapshot()
    tables.columns = {}
    with connection.cursor() as cur:
        for name in upgrade.table_names(cur):
            if name in UPGRADE_ROWS or name.startswith(upgrade.VOLATILE_PREFIXES) or name == STRAY_TABLE:
                continue
            columns = _columns(cur, name)
            if like is not None and name in getattr(like, "columns", {}):
                columns = [c for c in like.columns[name] if c in columns]
            tables.columns[name] = columns
            row = sql.SQL("ROW({})::text").format(sql.SQL(", ").join(sql.Identifier("t", c) for c in columns))
            q = sql.SQL("SELECT count(*), md5(coalesce(string_agg({row}, E'\\n' ORDER BY {row}), '')) FROM {} t")
            q = q.format(sql.Identifier("public", name), row=row)
            if name == "audit_auditevent":
                cur.execute(q + sql.SQL(" WHERE t.action <> %s"), [UPGRADE])
            elif name in SYNC_BOOKKEEPING:
                where = sql.SQL("""
                    WHERE t.table_name <> 'core_appupgrade' AND NOT EXISTS (
                        SELECT 1 FROM public.audit_auditevent a
                        WHERE a.action = %s AND t.table_name = 'audit_auditevent' AND t.row_pk = a.id::text
                    )""")
                data = list(DATA_MIGRATION_TABLES)
                cur.execute(q + where + sql.SQL(" AND NOT (t.table_name = ANY(%s))"), [UPGRADE, data])
                tables[name] = cur.fetchone()
                if name in MIGRATION_WRITES:
                    cur.execute(q + sql.SQL(" WHERE t.table_name = ANY(%s)"), [data])
                    tables[f"{name} (rows of data-migration tables)"] = cur.fetchone()
                continue
            else:
                cur.execute(q)
            tables[name] = cur.fetchone()
    return tables


def _same_tables(before: dict, after: dict, *, new_tables_allowed: bool) -> None:
    """After a completed upgrade the migration log, new tables and what a data migration writes
    (``DATA_MIGRATION_TABLES``, ``DATA_MIGRATION_ROWS``) may differ; after a restore nothing may."""
    skip = {"django_migrations", *DATA_MIGRATION_TABLES, *DATA_MIGRATION_ROWS} if new_tables_allowed else set()
    if new_tables_allowed and getattr(before, "columns", None):
        after = snapshot(like=before)  # a column added by a migration is not a change to the rows
    changed = sorted(t for t in before if t not in skip and after.get(t) != before[t])
    assert changed == [], f"tables changed by the recovery: {changed}"
    if not new_tables_allowed:
        assert sorted(set(after) - set(before)) == []


@contextmanager
def _paired_desktop(settings, tmp_path, targets=None):
    """An older schema with a paired desktop, an unsent edit and a vault file."""
    from caseorg_core.cases.models import Proceeding
    from caseorg_core.sync.identity import current_replica
    from caseorg_core.sync.models import Replica

    assert connection.settings_dict["NAME"].startswith("test_")
    settings.RESTORE_POINT_DIR = tmp_path / "rp"
    MigrationExecutor(connection).migrate(targets or _old_targets())
    try:
        old = _models_of_this_schema()
        SyncChange, SyncPeer = old.get_model("sync", "SyncChange"), old.get_model("sync", "SyncPeer")
        replica = current_replica()
        old.get_model("sync", "Replica").objects.filter(pk=replica.pk).update(role=Replica.Role.SPOKE)
        proceeding = Proceeding.objects.create(code="INT", title="Synthetic interrupted case")
        proceeding.title = "Edited offline before the update"
        proceeding.save(update_fields=["title"])
        outbox = list(SyncChange.objects.filter(table_name=Proceeding._meta.db_table).values())
        SyncPeer.objects.create(
            pk=1, server_url="https://hub.example", hub_replica_uuid=uuid.uuid4(),
            device_token="cxs_synthetic-interrupted", last_cursor=42, last_pushed_cursor=outbox[0]["seq"],
        )
        blob = _make_blob(tmp_path, b"synthetic interrupted evidence")
        state = {
            "replica_uuid": replica.uuid,
            "peer": SyncPeer.objects.values().get(pk=1),
            "outbox": outbox,
            "blob": (blob.path, blob.sha256),
            "schema": REAL_SCHEMA_STATE(),
            "tables": snapshot(),
        }
        assert state["schema"]["status"] == version.NEEDS_UPGRADE
        assert set(EVIDENCE_LINK_TABLES) <= set(state["tables"])
        yield state
    finally:
        with connection.cursor() as cur:
            cur.execute(sql.SQL("DROP TABLE IF EXISTS {}").format(sql.Identifier(STRAY_TABLE)))
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())


@pytest.fixture
def paired_desktop(settings, tmp_path):
    with _paired_desktop(settings, tmp_path) as state:
        assert len(state["schema"]["unapplied"]) >= len(ROLLED_BACK_APPS)
        yield state


def assert_desktop_preserved(state: dict) -> None:
    """Only the columns that existed before are read, so this works on the old schema and on the new one."""
    from caseorg_core.sync.identity import current_replica
    from caseorg_core.sync.models import SyncChange, SyncPeer

    assert current_replica().uuid == state["replica_uuid"]
    assert SyncPeer.objects.values(*state["peer"]).get(pk=1) == state["peer"]
    ids = [row["seq"] for row in state["outbox"]]
    assert list(SyncChange.objects.filter(seq__in=ids).order_by("seq").values(*state["outbox"][0])) == state["outbox"]
    path, sha = state["blob"]
    assert hashlib.sha256(Path(path).read_bytes()).hexdigest() == sha
    assert _exit_code("verify_vault", "--quiet") == 0


@pytest.mark.django_db(transaction=True)
def test_the_upgrade_reads_no_column_before_it_exists(settings, tmp_path, monkeypatch):
    """A paired desktop from before SyncPeer got ``hub_position`` and ``paused_at``: no step before the migration may
    read a table through today's models. A failed read counts even when the step carries on without it."""
    failed = []

    def watch(execute, query, params, many, context):
        try:
            return execute(query, params, many, context)
        except DatabaseError as exc:
            failed.append(str(exc).splitlines()[0])
            raise

    with _paired_desktop(settings, tmp_path, [("sync", "0007_replica_instance_fingerprint")]) as state:
        assert not {"hub_position", "paused_at"} & set(state["peer"])
        with connection.execute_wrapper(watch):
            assert upgrade.check_only().code == upgrade.NEEDS_UPGRADE
            assert upgrade.pending_restore_point() is None
            migrated = []
            real_migrate = upgrade.run_migrate
            monkeypatch.setattr(upgrade, "run_migrate", lambda: migrated.append(list(failed)) or real_migrate())
            result = upgrade.run_upgrade()
        assert result.code == upgrade.OK, result.message
        assert [s["step"] for s in result.steps][:3] == ["restore_point", "disk_space", "migrate"]
        assert migrated == [[]] and failed == []
        _same_tables(state["tables"], snapshot(), new_tables_allowed=True)
        assert_desktop_preserved(state)


# ----------------------------------------------------------------- SIGKILL of a child `manage.py upgrade`


def _throwaway_app(root: Path, *, atomic: bool) -> None:
    """A migration that runs after the sync migration and before the arguments one, then blocks."""
    sync_leaf, args_leaf = _leaf("sync"), _leaf("arguments")
    pkg = root / "w2killapp"
    (pkg / "migrations").mkdir(parents=True)
    (pkg / "__init__.py").write_text("")
    (pkg / "migrations" / "__init__.py").write_text("")
    (pkg / "migrations" / "0001_block.py").write_text(textwrap.dedent(f"""
        import os, time
        from django.db import migrations

        def block(apps, schema_editor):
            schema_editor.execute("CREATE TABLE {STRAY_TABLE} (id int)")
            open(os.environ["W2_KILL_MARKER"], "w").close()
            time.sleep(120)

        class Migration(migrations.Migration):
            atomic = {atomic}
            dependencies = [{sync_leaf!r}]
            run_before = [{args_leaf!r}]
            operations = [migrations.RunPython(block, migrations.RunPython.noop)]
    """))
    (root / "w2_kill_settings.py").write_text(textwrap.dedent(f"""
        from pathlib import Path
        from config.settings import *  # noqa: F401,F403
        INSTALLED_APPS = [*INSTALLED_APPS, "w2killapp"]
        VAULT_DIR = Path({str(django_settings.VAULT_DIR)!r})
        RESTORE_POINT_DIR = Path({str(django_settings.RESTORE_POINT_DIR)!r})
    """))


def _run_and_kill(tmp_path: Path, *, atomic: bool) -> None:
    import config

    backend = Path(config.__file__).resolve().parents[1]
    root = tmp_path / "child"
    _throwaway_app(root, atomic=atomic)
    marker = tmp_path / "reached-the-blocking-migration"
    params = connection.settings_dict
    env = {
        **os.environ,
        "DJANGO_SETTINGS_MODULE": "w2_kill_settings",
        "PYTHONPATH": os.pathsep.join([str(root), os.environ.get("PYTHONPATH", ""), *sys.path]),
        "POSTGRES_DB": params["NAME"],
        "W2_KILL_MARKER": str(marker),
    }
    connection.close()  # the child must not wait on this process's connection
    child = subprocess.Popen([sys.executable, "manage.py", "upgrade"], cwd=backend, env=env,
                             stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    try:
        deadline = time.monotonic() + 180
        while not marker.exists():
            if child.poll() is not None:
                pytest.fail(f"upgrade exited {child.returncode} early:\n{child.stdout.read().decode()[-3000:]}")
            if time.monotonic() > deadline:
                pytest.fail("the child never reached the blocking migration")
            time.sleep(0.1)
        os.kill(child.pid, signal.SIGKILL)
        assert child.wait(30) == -signal.SIGKILL
    finally:
        if child.poll() is None:
            child.kill()
            child.wait()
        child.stdout.close()
    # The server notices the dropped connection and rolls back its open transaction.
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        with connection.cursor() as cur:
            cur.execute("SELECT count(*) FROM pg_locks WHERE locktype = 'advisory'")
            if cur.fetchone()[0] == 0:
                return
        time.sleep(0.2)
    pytest.fail("the killed upgrade's advisory lock was never released")


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("atomic", [True, False], ids=["atomic", "non_atomic"])
def test_killed_upgrade_resumes_with_original_restore_point(paired_desktop, settings, tmp_path, atomic):
    sync_leaf, args_leaf = _leaf("sync"), _leaf("arguments")
    _run_and_kill(tmp_path, atomic=atomic)

    # Part-way: the sync migration committed, the arguments one never ran, the marker is still there.
    killed = REAL_SCHEMA_STATE()
    assert killed["status"] == version.NEEDS_UPGRADE
    assert f"{sync_leaf[0]}.{sync_leaf[1]}" not in killed["unapplied"]
    assert f"{args_leaf[0]}.{args_leaf[1]}" in killed["unapplied"]
    assert (STRAY_TABLE in connection.introspection.table_names()) == (not atomic)
    pending = upgrade.pending_restore_point()
    assert pending is not None and (pending / "db.dump").is_file()
    assert _exit_code("upgrade", "--check") == upgrade.NEEDS_UPGRADE

    result = upgrade.run_upgrade()

    assert result.code == upgrade.OK, result.message
    assert [s["step"] for s in result.steps][:2] == ["resume", "migrate"]
    assert result.restore_point == str(pending)
    assert list(settings.RESTORE_POINT_DIR.iterdir()) == [pending]  # no dump of the half-migrated state
    assert upgrade.pending_restore_point() is None
    assert REAL_SCHEMA_STATE()["status"] == version.UP_TO_DATE
    _same_tables(paired_desktop["tables"], snapshot(), new_tables_allowed=True)
    assert_desktop_preserved(paired_desktop)

    again = upgrade.run_upgrade()  # rerunning is a no-op
    assert again.code == upgrade.OK and again.status == "skipped"
    assert list(settings.RESTORE_POINT_DIR.iterdir()) == [pending]


@pytest.mark.django_db(transaction=True)
def test_killed_upgrade_can_be_restored_without_sql(paired_desktop, settings, tmp_path):
    _run_and_kill(tmp_path, atomic=False)
    assert upgrade.pending_restore_point() is not None

    assert _exit_code("upgrade", "--restore-pending") == upgrade.RESTORED

    assert upgrade.pending_restore_point() is None
    state = REAL_SCHEMA_STATE()
    assert state["fingerprint"] == paired_desktop["schema"]["fingerprint"]
    assert STRAY_TABLE not in connection.introspection.table_names()
    _same_tables(paired_desktop["tables"], snapshot(), new_tables_allowed=False)
    assert_desktop_preserved(paired_desktop)
    assert _exit_code("upgrade", "--restore-pending") == upgrade.NOT_CHANGED  # nothing left to restore

    result = upgrade.run_upgrade()  # a later attempt starts over with a fresh restore point
    assert result.code == upgrade.OK, result.message
    assert len(list(settings.RESTORE_POINT_DIR.iterdir())) == 2
    assert_desktop_preserved(paired_desktop)


# ----------------------------------------------------------------- migration error mid-sequence


def _fail_mid_sequence(monkeypatch, *, atomic: bool):
    """Apply the real sync migration, then fail inside the next step (atomic or not)."""
    from django.db import transaction

    def broken_migrate():
        MigrationExecutor(connection).migrate([_leaf("sync")])
        if atomic:
            with transaction.atomic():
                with connection.cursor() as cur:
                    cur.execute(sql.SQL("CREATE TABLE {} (id int)").format(sql.Identifier(STRAY_TABLE)))
                raise RuntimeError("synthetic atomic migration failure")
        with connection.cursor() as cur:
            cur.execute(sql.SQL("CREATE TABLE {} (id int)").format(sql.Identifier(STRAY_TABLE)))
        raise RuntimeError("synthetic non-atomic migration failure")

    monkeypatch.setattr(upgrade, "run_migrate", broken_migrate)


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("atomic", [True, False], ids=["atomic", "non_atomic"])
def test_mid_sequence_failure_restores_verified_backup(paired_desktop, monkeypatch, settings, atomic):
    settings.UPGRADE_RESTORE_ON_FAILURE = True
    _fail_mid_sequence(monkeypatch, atomic=atomic)
    verified = []
    real_verify = upgrade.verify_dump
    monkeypatch.setattr(upgrade, "verify_dump", lambda *a: verified.append(a) or real_verify(*a))

    result = upgrade.run_upgrade()

    assert result.code == upgrade.RESTORED, result.message
    # Verified once before migrating and again, against the recorded checksum, before dropping the schema.
    assert len(verified) == 2 and verified[1][1]
    assert [s["step"] for s in result.steps] == ["restore_point", "disk_space", "migrate", "restore"]
    assert REAL_SCHEMA_STATE()["fingerprint"] == paired_desktop["schema"]["fingerprint"] == result.to_schema
    assert STRAY_TABLE not in connection.introspection.table_names()
    assert upgrade.pending_restore_point() is None
    _same_tables(paired_desktop["tables"], snapshot(), new_tables_allowed=False)
    assert_desktop_preserved(paired_desktop)


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("atomic", [True, False], ids=["atomic", "non_atomic"])
def test_mid_sequence_failure_stops_then_next_start_completes(paired_desktop, monkeypatch, settings, atomic):
    _fail_mid_sequence(monkeypatch, atomic=atomic)
    first = upgrade.run_upgrade()
    assert first.code == upgrade.UPGRADE_FAILED, first.message
    pending = upgrade.pending_restore_point()
    assert pending is not None and str(pending) == first.restore_point

    monkeypatch.undo()  # the next start runs the real migrations
    second = upgrade.run_upgrade()
    assert second.code == upgrade.OK, second.message
    assert second.restore_point == str(pending)
    assert list(pending.parent.iterdir()) == [pending]
    assert upgrade.pending_restore_point() is None
    _same_tables(paired_desktop["tables"], snapshot(), new_tables_allowed=True)
    assert_desktop_preserved(paired_desktop)


@pytest.mark.django_db(transaction=True)
def test_corrupted_pending_restore_point_is_never_restored(paired_desktop, monkeypatch, settings):
    settings.UPGRADE_RESTORE_ON_FAILURE = False
    _fail_mid_sequence(monkeypatch, atomic=False)
    assert upgrade.run_upgrade().code == upgrade.UPGRADE_FAILED
    pending = upgrade.pending_restore_point()
    dump = pending / "db.dump"
    dump.write_bytes(dump.read_bytes()[: dump.stat().st_size // 2])
    half_migrated = REAL_SCHEMA_STATE()["fingerprint"]

    resumed = upgrade.run_upgrade()
    assert resumed.code == upgrade.UPGRADE_FAILED and "cannot be used" in resumed.message
    assert _exit_code("upgrade", "--restore-pending") == upgrade.RESTORE_FAILED
    # Nothing was dropped: the half-migrated database is still there for review.
    assert REAL_SCHEMA_STATE()["fingerprint"] == half_migrated
    assert STRAY_TABLE in connection.introspection.table_names()
    assert upgrade.pending_restore_point() == pending
