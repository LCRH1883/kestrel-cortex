"""The safe restore: the vault, pruning, older versions, refusals and the command. Made-up data."""

from __future__ import annotations

import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents.models import Blob
from caseorg_core.platform import (
    backups, restore_databases as databases, restore_plan, restore_vault, restore_work, upgrade, version,
)
from caseorg_core.platform.models import BackupRecord, BackupRestore, BackupSchedule
from caseorg_core.platform.restore_testing import (
    assert_as_before, compared, damage, desk, everything, files_in, go, later,
)
from caseorg_core.sync.models import SyncDevice
from caseorg_core.tasks.models import Task

# --------------------------------------------------------------------------- the vault


def test_a_file_that_does_not_match_its_fingerprint_is_not_added(later, monkeypatch):
    desk, plan = later, compared(later)
    before, vault_before = everything(), files_in(desk.vault)
    real = restore_vault._missing

    def spoiled(inner, tally):
        for member, root, final in real(inner, tally):
            yield member, root, final.with_name("0" * 64)

    monkeypatch.setattr(restore_vault, "_missing", spoiled)
    with pytest.raises(backups.BackupError, match="does not match its fingerprint"):
        go(desk, plan)
    assert_as_before(desk, before, vault_before)
    assert files_in(desk.vault) == vault_before


def test_a_file_already_there_is_never_rewritten_even_when_it_differs(later):
    """A damaged file on this computer also spoils the safety backup, so the whole restore stops there."""
    desk, plan = later, compared(later)
    damage(desk.kept)
    before, vault_before = everything(), files_in(desk.vault)
    with pytest.raises(restore_plan.DamagedEvidence, match="1 evidence file on this computer does not match its fingerprint"):
        go(desk, plan)
    assert_as_before(desk, before, vault_before)
    with pytest.raises(restore_plan.DamagedEvidence):  # and the next comparison says so before anything is unpacked
        compared(desk)
    assert restore_vault.add_missing(Path(plan.source)) == {"added": 1, "kept": 1, "away": 0, "different": 1}
    after = files_in(desk.vault)
    assert {p: after[p] for p in vault_before} == vault_before


def test_a_file_of_a_drive_goes_to_the_drive_or_is_counted_while_it_is_away(later, tmp_path):
    from caseorg_core.documents import volumes

    desk = later
    (tmp_path / "drive").mkdir()
    drive = volumes.add_volume("Evidence-01", str(tmp_path / "drive"), user=desk.owner)
    blob = desk.kept.versions.get().blob
    blob.path.chmod(0o644)
    blob.path.unlink()  # made up: the file was moved to the drive, and the drive lost it
    Blob.objects.filter(pk=blob.pk).update(volume=drive)
    source = backups.resolve_archive_path(desk.backup)
    assert restore_vault.add_missing(source)["added"] == 2  # this one and the erased one
    drive.refresh_from_db()
    on_drive = Path(drive.mount_path) / blob.relative_path
    assert on_drive.read_bytes() == b"kept" and not (desk.vault / blob.relative_path).exists()
    Path(drive.mount_path).rename(tmp_path / "unplugged")
    assert restore_vault.add_missing(source) == {"added": 0, "kept": 1, "away": 1, "different": 0}


# --------------------------------------------------------------------------- pruning, refusals, the command


def test_pruning_never_takes_the_safety_backup_or_the_one_being_restored(later):
    desk = later
    BackupSchedule.objects.update_or_create(pk=1, defaults={"retention_count": 1})
    first = desk.backup
    backups.create_backup(trigger=BackupRecord.Trigger.BEFORE_RESTORE)
    plan = compared(desk)
    ordinary = backups.create_backup()  # would have pruned the oldest
    assert BackupRecord.objects.filter(stamp=first.stamp).exists() and Path(plan.source).is_file()
    done = go(desk, plan)
    for _ in range(2):
        latest = backups.create_backup()
    left = set(BackupRecord.objects.filter(status="ok").exclude(trigger="before_restore").values_list("stamp", flat=True))
    assert left == {latest.stamp} and ordinary.stamp not in left  # once done, it is an ordinary backup again
    kept = BackupRecord.objects.filter(trigger="before_restore")
    assert kept.count() == 2 and all(backups.resolve_archive_path(r) for r in kept)
    assert kept.filter(stamp=done["safety_backup"]).exists()


def test_the_choices_for_backups_stay_as_they_are_now(later):
    desk = later
    BackupSchedule.objects.update_or_create(pk=1, defaults={"enabled": True, "frequency": "weekly", "retention_count": 30})
    go(desk, compared(desk))
    now = backups.serialize_schedule(BackupSchedule.load())
    assert (now["enabled"], now["frequency"], now["retention_count"]) == (True, "weekly", 2) and now["next_run"]


def test_a_backup_from_an_older_version_is_brought_up_to_date(desk):
    """The backup was made before this version's own table existed."""
    from django.db.migrations.executor import MigrationExecutor

    Task.objects.create(proceeding=desk.case, title="From the older version", created_by=desk.owner)
    MigrationExecutor(connection).migrate([("core", "0008_date_format_default")])
    archive = backups.resolve_archive_path(backups.create_backup())
    MigrationExecutor(connection).migrate([("core", "0009_safe_restore")])
    Task.objects.all().delete()
    plan = restore_plan.prepare(archive, user=desk.owner)  # a file, not a line of the list
    go(desk, plan)
    assert version.schema_state()["status"] == version.UP_TO_DATE and Task.objects.get().title == "From the older version"
    assert BackupRestore.objects.get().backup_stamp == "" and upgrade.pending_restore_point() is None


def test_an_update_that_fails_on_the_restored_copy_does_not_touch_the_old_one(desk, monkeypatch):
    from django.db.migrations.executor import MigrationExecutor

    desk.task = Task.objects.create(proceeding=desk.case, title="Old wording", created_by=desk.owner)
    MigrationExecutor(connection).migrate([("core", "0008_date_format_default")])
    desk.backup = backups.create_backup()
    MigrationExecutor(connection).migrate([("core", "0009_safe_restore")])
    Task.objects.update(title="New wording")
    plan, before, vault_before = compared(desk), everything(), files_in(desk.vault)
    with monkeypatch.context() as m:
        m.setattr(upgrade, "run_migrate", lambda: 1 / 0)  # after the update's own restore point was made
        with pytest.raises(restore_plan.RestoreFailed, match="brought up to this version"):
            go(desk, plan)
    assert_as_before(desk, before, vault_before)
    assert upgrade.pending_restore_point() is None  # or the next start would "resume" it on the old copy


def test_a_copy_others_sync_with_a_server_and_too_little_space_are_refused(later, monkeypatch):
    desk = later
    monkeypatch.setattr(restore_plan.shutil, "disk_usage", lambda path: SimpleNamespace(total=1, used=1, free=0))
    with pytest.raises(backups.BackupError, match="free space"):
        compared(desk)
    monkeypatch.undo()
    with pytest.raises(backups.BackupError, match="office server"):
        compared(desk)
    monkeypatch.setattr(version, "EDITION", "desktop")
    monkeypatch.setattr(databases, "may_swap", lambda: False)
    with pytest.raises(backups.BackupError, match="may not create"):
        compared(desk)
    monkeypatch.undo()
    monkeypatch.setattr(version, "EDITION", "desktop")
    SyncDevice.mint("Laptop", uuid.uuid4(), desk.owner)
    with pytest.raises(backups.BackupError, match="Other computers sync"):
        compared(desk)


def test_the_command_refuses_anything_but_made_up_data(later, monkeypatch, capsys):
    desk, name = later, connection.settings_dict["NAME"]
    archive = str(backups.resolve_archive_path(desk.backup))
    call_command("restore_safely", "compare", archive, user="owner")  # inside a test
    monkeypatch.delenv("PYTEST_CURRENT_TEST")
    for target in ("", "caseorg_legal"):
        with pytest.raises(CommandError, match="made-up data only"):
            call_command("restore_safely", "compare", archive, user="owner", made_up_target=target)
    call_command("restore_safely", "compare", archive, user="owner", made_up_target=name)
    Proceeding.objects.create(code="REAL", label="Not marked as made up")
    for args in (["compare", archive], ["run", restore_work.load().id], ["recover"]):
        with pytest.raises(CommandError, match="not made up"):
            call_command("restore_safely", *args, user="owner", confirm="RESTORE", made_up_target=name)


def test_the_databases_refuse_a_name_that_is_not_a_test(monkeypatch):
    monkeypatch.setattr(upgrade, "db_params", lambda: {"dbname": "caseorg_legal"})
    with pytest.raises(RuntimeError, match="non-test"):
        databases.names()


def test_the_lock_belongs_to_one_database_and_not_to_the_whole_server(db, monkeypatch):
    def called(name):
        monkeypatch.setattr(databases, "names", lambda: (name, name + databases.COPY, name + databases.ASIDE))

    called("test_lock_one")
    with databases.only_one():
        with pytest.raises(backups.BackupError, match="Another restore is running"), databases.only_one():
            pass
        called("test_lock_two")
        with databases.only_one():
            pass
    called("test_lock_one")
    for _ in range(50):  # given back at once, not when PostgreSQL notices the closed connection
        with databases.only_one():
            pass
