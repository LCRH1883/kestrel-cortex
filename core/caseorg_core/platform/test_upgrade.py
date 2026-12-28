"""manage.py upgrade, /api/meta, schema state and verify_vault --quick. Synthetic data only.

Tests that take a restore point need committed data (pg_dump runs in another process), so they use
transactional tests. The failure test really drops and restores the *test* database's public schema;
core.upgrade.restore refuses to do that to a database whose name doesn't start with "test_".
"""

from __future__ import annotations

import json
import os
import re
import uuid
from collections import namedtuple

import pytest
from django.contrib.auth import get_user_model
from django.core.management import CommandError, call_command
from django.db import connection
from django.db.migrations.recorder import MigrationRecorder
from rest_framework.test import APIClient

from caseorg_core.platform import upgrade, version
from caseorg_core.platform.models import AppUpgrade
from caseorg_core.documents import vault


def _make_blob(tmp_path, data: bytes = b"synthetic evidence bytes"):
    src = tmp_path / "src.bin"
    src.write_bytes(data)
    blob, _ = vault.commit(vault.receive_path(src), "application/octet-stream")
    return blob


REAL_SCHEMA_STATE = version.schema_state


def _pretend_upgrade_needed(monkeypatch):
    real = REAL_SCHEMA_STATE

    def fake(conn=None):
        state = real(conn)
        return {**state, "status": version.NEEDS_UPGRADE, "unapplied": ["core.9999_synthetic"]}

    monkeypatch.setattr(version, "schema_state", fake)


def _exit_code(*args) -> int:
    try:
        call_command(*args)
    except SystemExit as exc:
        return exc.code
    return 0


# ----------------------------------------------------------------- version and /api/meta


@pytest.mark.django_db
def test_schema_state_up_to_date():
    state = version.schema_state()
    assert state["status"] == version.UP_TO_DATE
    assert state["unapplied"] == [] and state["unknown"] == []
    assert re.fullmatch(r"s-\d+-[0-9a-f]{6}", state["fingerprint"])
    assert state["applied_count"] == MigrationRecorder.Migration.objects.count()


@pytest.mark.django_db
def test_meta_is_anonymous_and_has_no_secrets(settings):
    resp = APIClient().get("/api/meta")
    assert resp.status_code == 200
    body = resp.json()
    assert body["version"] == version.APP_VERSION and re.fullmatch(r"\d+\.\d+\.\d+.*", body["version"])
    assert body["api_version"] == 1 and body["sync_protocol"] == version.SYNC_PROTOCOL
    assert body["schema"]["status"] == "up_to_date"
    text = json.dumps(body).lower()
    assert settings.SECRET_KEY.lower() not in text
    for word in ("password", "secret", "token", connection.settings_dict["NAME"].lower()):
        assert word not in text


# ----------------------------------------------------------------- guard and no-op paths


@pytest.mark.django_db
def test_newer_database_is_refused(settings, tmp_path):
    settings.RESTORE_POINT_DIR = tmp_path / "rp"
    MigrationRecorder.Migration.objects.create(app="core", name="9999_from_a_newer_version")
    assert version.schema_state()["status"] == version.NEWER_DATABASE
    assert _exit_code("upgrade") == upgrade.NEWER_DATABASE
    assert _exit_code("upgrade", "--check") == upgrade.NEWER_DATABASE
    assert not (tmp_path / "rp").exists()


@pytest.mark.django_db
def test_up_to_date_takes_no_restore_point(settings, tmp_path):
    settings.RESTORE_POINT_DIR = tmp_path / "rp"
    result = upgrade.run_upgrade()
    assert result.code == upgrade.OK and result.status == "skipped"
    assert "up to date" in result.message
    assert not (tmp_path / "rp").exists()
    assert _exit_code("upgrade", "--check") == 0
    # The first run of a new version records it once; a second run records nothing more.
    n = AppUpgrade.objects.count()
    upgrade.run_upgrade()
    assert AppUpgrade.objects.count() == n


@pytest.mark.django_db
def test_check_reports_needed_upgrade(monkeypatch):
    _pretend_upgrade_needed(monkeypatch)
    assert _exit_code("upgrade", "--check") == upgrade.NEEDS_UPGRADE


@pytest.mark.django_db
def test_no_restore_point_is_development_only(settings):
    settings.DEBUG = False
    with pytest.raises(CommandError):
        call_command("upgrade", "--no-restore-point")


@pytest.mark.django_db
def test_low_disk_space_changes_nothing(monkeypatch, settings, tmp_path):
    settings.RESTORE_POINT_DIR = tmp_path / "rp"
    _pretend_upgrade_needed(monkeypatch)
    Usage = namedtuple("Usage", "total used free")
    monkeypatch.setattr(upgrade.shutil, "disk_usage", lambda p: Usage(1, 1, 0))
    called = []
    monkeypatch.setattr(upgrade, "run_migrate", lambda: called.append(1))
    result = upgrade.run_upgrade()
    assert result.code == upgrade.NOT_CHANGED and "disk space" in result.message
    assert called == []


# ----------------------------------------------------------------- restore point (real pg_dump)


@pytest.mark.django_db(transaction=True)
def test_restore_point_manifest_and_success(monkeypatch, settings, tmp_path):
    settings.RESTORE_POINT_DIR = tmp_path / "rp"
    get_user_model().objects.create_user("upgrade-owner", password="a-long-test-password")
    blob = _make_blob(tmp_path)
    _pretend_upgrade_needed(monkeypatch)
    monkeypatch.setattr(upgrade, "run_migrate", lambda: "synthetic migrate")

    result = upgrade.run_upgrade()

    assert result.code == upgrade.OK, result.message
    assert [s["step"] for s in result.steps] == [
        "restore_point", "disk_space", "migrate", "createcachetable", "hardening", "verify",
    ]
    folder = tmp_path / "rp" / os.path.basename(result.restore_point)
    assert (folder / "db.dump").stat().st_size > 0
    manifest = json.loads((folder / "manifest.json").read_text())
    assert manifest["to_version"] == version.APP_VERSION
    assert manifest["row_counts"]["auth_user"] == 1
    assert manifest["blobs"] == [{"sha256": blob.sha256, "size": blob.size}]
    assert manifest["public_schema"]["owner"]
    assert json.loads((folder / "result.json").read_text())["status"] == "ok"
    assert AppUpgrade.objects.filter(status="ok", restore_point=result.restore_point).exists()


@pytest.mark.django_db(transaction=True)
def test_failed_upgrade_stops_without_writing_or_restoring(monkeypatch, settings, tmp_path):
    settings.RESTORE_POINT_DIR = tmp_path / "rp"
    _pretend_upgrade_needed(monkeypatch)

    def broken_migrate():
        raise RuntimeError("synthetic migration failure")

    monkeypatch.setattr(upgrade, "run_migrate", broken_migrate)
    monkeypatch.setattr(upgrade, "restore", lambda *_: pytest.fail("unexpected restore"))
    monkeypatch.setattr(upgrade, "_record", lambda *_: pytest.fail("unexpected database write"))

    assert _exit_code("upgrade") == upgrade.UPGRADE_FAILED == 6
    folder, = settings.RESTORE_POINT_DIR.iterdir()
    assert (folder / "db.dump").stat().st_size > 0
    assert (folder / "manifest.json").is_file()
    result = json.loads((folder / "result.json").read_text())
    assert result["code"] == 6 and result["status"] == "failed"
    assert result["steps"][-1]["step"] == "migrate" and not result["steps"][-1]["ok"]


@pytest.mark.django_db(transaction=True)
def test_failed_upgrade_restores_database(monkeypatch, settings, tmp_path):
    assert connection.settings_dict["NAME"].startswith("test_")
    settings.UPGRADE_RESTORE_ON_FAILURE = True
    settings.RESTORE_POINT_DIR = tmp_path / "rp"
    User = get_user_model()
    User.objects.create_user("before-upgrade", password="a-long-test-password")
    _make_blob(tmp_path)
    _pretend_upgrade_needed(monkeypatch)

    def broken_migrate():
        with connection.cursor() as cur:
            cur.execute("CREATE TABLE core_halfdone (id int)")
        User.objects.create_user("written-mid-upgrade", password="a-long-test-password")
        raise RuntimeError("synthetic migration failure")

    monkeypatch.setattr(upgrade, "run_migrate", broken_migrate)

    result = upgrade.run_upgrade()

    assert result.code == upgrade.RESTORED, result.message
    assert "Nothing was lost" in result.message
    assert list(User.objects.values_list("username", flat=True)) == ["before-upgrade"]
    with connection.cursor() as cur:
        cur.execute("SELECT to_regclass('public.core_halfdone')")
        assert cur.fetchone()[0] is None
    assert REAL_SCHEMA_STATE()["status"] == version.UP_TO_DATE
    folder = tmp_path / "rp" / os.path.basename(result.restore_point)
    assert json.loads((folder / "result.json").read_text())["status"] == "restored"
    assert AppUpgrade.objects.filter(status="restored").count() == 1


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("fail_after_migration", [False, True], ids=["upgrade", "restore"])
def test_upgrade_preserves_paired_desktop(monkeypatch, settings, tmp_path, fail_after_migration):
    from django.db.migrations.executor import MigrationExecutor

    from caseorg_core.cases.models import Proceeding
    from caseorg_core.sync.identity import current_replica
    from caseorg_core.sync.models import Replica, SyncChange, SyncIdentity, SyncIdentityAlias

    assert connection.settings_dict["NAME"].startswith("test_")
    settings.UPGRADE_RESTORE_ON_FAILURE = True
    settings.RESTORE_POINT_DIR = tmp_path / "rp"
    old_target = [("sync", "0005_seed_outbox_for_older_rows")]
    alias_table = SyncIdentityAlias._meta.db_table
    executor = MigrationExecutor(connection)
    executor.migrate(old_target)
    # The pairing as the older version wrote it: later migrations add columns to this table.
    SyncPeer = executor.loader.project_state(old_target).apps.get_model("sync", "SyncPeer")
    try:
        assert alias_table not in connection.introspection.table_names()
        replica = current_replica()
        replica.role = Replica.Role.SPOKE
        replica.save(update_fields=["role"])
        proceeding = Proceeding.objects.create(code="UPG", title="Synthetic offline case")
        proceeding.title = "Edited offline"
        proceeding.save(update_fields=["title"])
        changes = SyncChange.objects.filter(table_name=Proceeding._meta.db_table, row_pk=str(proceeding.pk))
        before_changes = list(changes.values())
        assert [change["op"] for change in before_changes] == ["I", "U"]
        identity = SyncIdentity.objects.get(table_name=Proceeding._meta.db_table, row_pk=str(proceeding.pk))
        peer = SyncPeer.objects.create(
            pk=1,
            server_url="https://hub.example",
            hub_replica_uuid=uuid.uuid4(),
            device_token="cxs_synthetic-upgrade",
            last_cursor=42,
            last_pushed_cursor=before_changes[0]["seq"],
        )
        before_peer = SyncPeer.objects.values().get(pk=peer.pk)
        before_identity = SyncIdentity.objects.values().get(pk=identity.pk)
        blob = _make_blob(tmp_path)
        assert _exit_code("upgrade", "--check") == upgrade.NEEDS_UPGRADE

        if fail_after_migration:
            real_migrate = upgrade.run_migrate

            def migrate_then_fail():
                real_migrate()
                assert alias_table in connection.introspection.table_names()
                raise RuntimeError("synthetic failure after the alias migration")

            monkeypatch.setattr(upgrade, "run_migrate", migrate_then_fail)

        result = upgrade.run_upgrade()

        if fail_after_migration:
            assert result.code == upgrade.RESTORED, result.message
            assert result.status == "restored"
            assert "synthetic failure after the alias migration" in next(
                step["detail"] for step in result.steps if step["step"] == "migrate"
            )
            assert alias_table not in connection.introspection.table_names()
            assert _exit_code("upgrade", "--check") == upgrade.NEEDS_UPGRADE
        else:
            assert result.code == upgrade.OK, result.message
            assert _exit_code("upgrade", "--check") == upgrade.OK
            assert not SyncIdentityAlias.objects.exists()
            alias = SyncIdentityAlias.objects.create(
                replica_uuid=peer.hub_replica_uuid, remote_uuid=uuid.uuid4(), identity=identity,
            )
            assert SyncIdentityAlias.objects.get(
                replica_uuid=peer.hub_replica_uuid, remote_uuid=alias.remote_uuid,
            ).identity.uuid == identity.uuid
        assert SyncPeer.objects.values().get(pk=peer.pk) == before_peer
        assert current_replica().uuid == replica.uuid
        assert current_replica().role == Replica.Role.SPOKE
        assert Proceeding.objects.get(pk=proceeding.pk).title == "Edited offline"
        assert SyncIdentity.objects.values().get(pk=identity.pk) == before_identity
        assert list(changes.values()) == before_changes
        assert blob.path.read_bytes() == b"synthetic evidence bytes"
        assert _exit_code("verify_vault", "--quiet") == 0
    finally:
        # Subsequent tests need the current schema even after a failed assertion or a successful restore.
        executor = MigrationExecutor(connection)
        executor.migrate(executor.loader.graph.leaf_nodes())


def test_prune_keeps_newest_two(tmp_path):
    root = tmp_path / "rp"
    root.mkdir()
    for stamp in ("20260101", "20260102", "20260103", "20260104", "20260105"):
        d = root / f"{stamp}T000000Z_0.8.0_to_0.9.0"
        d.mkdir()
        (d / "manifest.json").write_text("{}")
    upgrade.prune_restore_points(root)
    assert sorted(p.name[:8] for p in root.iterdir()) == ["20260104", "20260105"]


# ----------------------------------------------------------------- verify_vault --quick


@pytest.mark.django_db
def test_verify_vault_quick_skips_hashing(tmp_path):
    blob = _make_blob(tmp_path, b"0123456789")
    assert _exit_code("verify_vault", "--quick", "--quiet") == 0
    os.chmod(blob.path, 0o644)
    blob.path.write_bytes(b"9876543210")  # same size, different bytes
    os.chmod(blob.path, 0o444)
    assert _exit_code("verify_vault", "--quick", "--quiet") == 0
    assert _exit_code("verify_vault", "--quiet") == 1
    blob.path.chmod(0o644)
    blob.path.unlink()
    assert _exit_code("verify_vault", "--quick", "--quiet") == 1


@pytest.mark.django_db
def test_updates_status_counts_unapplied_migrations(monkeypatch):
    _pretend_upgrade_needed(monkeypatch)
    user = get_user_model().objects.create_superuser("upd-check", "", "x")
    client = APIClient()
    client.force_authenticate(user)
    resp = client.get("/api/settings/updates")
    assert resp.status_code == 200
    assert resp.json()["schema"]["pending_count"] == 1


@pytest.mark.django_db
def test_upgrade_preflight_checks_vault_before_storage_volumes(tmp_path, monkeypatch):
    blob = _make_blob(tmp_path)
    describe = connection.introspection.get_table_description

    def legacy_description(cursor, table):
        return [field for field in describe(cursor, table) if field.name != "volume_id"]

    monkeypatch.setattr(connection.introspection, "get_table_description", legacy_description)
    upgrade.check_vault_present()
    blob.path.chmod(0o644)
    blob.path.unlink()
    with pytest.raises(upgrade.UpgradeError, match="Vault check failed"):
        upgrade.check_vault_present()
