"""The safe restore: what it does, and each step made to fail in turn. Made-up data."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
from django.contrib.auth import get_user_model
from django.contrib.sessions.backends.db import SessionStore
from django.contrib.sessions.models import Session
from django.utils import timezone

from caseorg_core.ai.models import McpToken
from caseorg_core.audit import actions
from caseorg_core.audit.models import AuditEvent
from caseorg_core.cases import trash as case_trash
from caseorg_core.cases.models import Proceeding
from caseorg_core.documents.models import Blob, EvidenceItem
from caseorg_core.platform import (
    backups, restore_after, restore_compare, restore_databases as databases, restore_plan, restore_vault,
    restore_work, upgrade, version,
)
from caseorg_core.platform.models import BackupRecord, BackupRestore, BackupSchedule
from caseorg_core.platform.restore_testing import (  # noqa: F401 - fixtures
    add_item, assert_as_before, compared, desk, erase, everything, files_in, go, hold, later,
)
from caseorg_core.review.models import PrivilegeAssessment, Restriction
from caseorg_core.sync.identity import uuid_for
from caseorg_core.sync.models import Replica, SyncPeer
from caseorg_core.tasks.models import Task

# --------------------------------------------------------------------------- it works


def test_a_restore_brings_the_backup_back_and_keeps_the_vault(later):
    desk, vault_before = later, files_in(later.vault)
    BackupSchedule.objects.update_or_create(pk=1, defaults={"retention_count": 2})
    McpToken.mint(name="agent", created_by=desk.owner)
    desk.backup = backups.create_backup()  # with a live session and an agent token inside it
    SessionStore().create()
    Task.objects.filter(pk=desk.task.pk).update(title="Even newer")
    newer = backups.create_backup()
    old_identity = Replica.objects.get(pk=1).uuid

    done = go(desk, compared(desk))

    assert desk.app.log == ["stop", "start"] and done["files"]["added"] == 0
    assert Task.objects.get(pk=desk.task.pk).title == "New wording"
    assert Replica.objects.get(pk=1).uuid != old_identity
    peer = SyncPeer.objects.get(pk=1)
    assert peer.device_token == "" and peer.token_prefix == "" and peer.last_cursor == 7
    assert not Session.objects.exists() and McpToken.objects.get().revoked_at is not None
    assert {desk.backup.stamp, newer.stamp, done["safety_backup"]} <= set(BackupRecord.objects.values_list("stamp", flat=True))
    safety = BackupRecord.objects.get(stamp=done["safety_backup"])
    assert safety.trigger == "before_restore" and safety.created_by == desk.owner and backups.check_backup(safety)["ok"]
    assert BackupRecord.objects.get(stamp=newer.stamp).created_at == newer.created_at
    assert AuditEvent.objects.filter(action=actions.BACKUP_RESTORED).count() == 1
    assert files_in(desk.vault) == vault_before
    assert set(databases.oids()) == {databases.names()[0]} and restore_work.load() is None


def test_an_erased_file_comes_back_is_named_first_and_the_safety_backup_undoes_it(later):
    desk, before = later, files_in(later.vault)
    plan = compared(desk)
    assert plan.comparison["erased"] == {"cases": 0, "items": 1, "named": [
        {"model": "documents.EvidenceItem", "uuid": plan.comparison["erased"]["named"][0]["uuid"],
         "name": "EV-0002 Letter EV-0002"}]}
    kinds = {k["model"]: k for k in plan.comparison["kinds"]}
    assert kinds["tasks.Task"] == {"model": "tasks.Task", "kind": "tasks", "only_now": 0, "changed": 1, "only_in_backup": 0}
    assert (kinds["documents.EvidenceItem"]["only_now"], kinds["documents.EvidenceItem"]["only_in_backup"]) == (1, 1)

    done = go(desk, plan)

    assert done["files"] == {"added": 1, "kept": 1, "away": 0, "different": 0}
    after = files_in(desk.vault)
    assert {p: after[p] for p in before} == before and len(after) == len(before) + 1
    back = Blob.objects.get(sha256=hashlib.sha256(b"erased later").hexdigest())
    assert back.path.read_bytes() == b"erased later" and back.path.stat().st_mode & 0o222 == 0
    assert set(EvidenceItem.objects.values_list("label", flat=True)) == {"EV-0001", "EV-0002"}
    note = BackupRestore.objects.get()
    assert note.marks_lost == [{"kind": "not_for_court", "uuid": str(uuid_for(desk.kept))}]
    assert [e["uuid"] for e in note.erased_back] == [str(uuid_for(EvidenceItem.objects.get(label="EV-0002")))]
    assert "Letter" not in str([note.marks_lost, note.erased_back, note.counts])

    desk.backup = BackupRecord.objects.get(stamp=done["safety_backup"])
    go(desk, compared(desk))
    assert Task.objects.get(pk=desk.task.pk).title == "New wording"
    assert set(EvidenceItem.objects.values_list("label", flat=True)) == {"EV-0001", "EV-0003"}
    assert PrivilegeAssessment.objects.filter(state="asserted").count() == 1


def test_the_comparison_names_every_kind_of_lost_mark_and_no_sealed_title(desk):
    items = [add_item(desk, f"EV-000{n}", f"item {n}".encode()) for n in range(1, 6)]
    first = hold(desk, items[0], "potential")
    Restriction.objects.create(item=items[4], category="sealed", created_by=desk.owner)
    desk.backup = backups.create_backup()
    hold(desk, items[0], "asserted", supersedes=first)  # held then and now: not lost
    hold(desk, items[1])
    Restriction.objects.create(acquisition=items[2].acquisitions.get(), category="sealed", created_by=desk.owner)
    Restriction.objects.create(item=items[3], category="private", created_by=desk.owner, active=False)
    hold(desk, add_item(desk, "EV-0009", b"newer"))  # goes with its item: counted there
    erase(desk, items[4])  # erased for good while sealed

    found = compared(desk).comparison

    assert found["marks_lost"] == [{"kind": "not_for_court", "uuid": str(uuid_for(items[1]))},
                                   {"kind": "sealed", "uuid": str(uuid_for(items[2]))}]
    assert found["erased"]["items"] == 1 and found["erased"]["named"][0]["name"] is None


def test_a_case_erased_for_good_is_named(desk):
    other = Proceeding.objects.create(code="C2", label="Second made-up case", is_synthetic=True)
    desk.backup = backups.create_backup()
    case_trash.erase(case_trash.trash(other, user=desk.owner), confirm="C2", user=desk.owner)
    found = compared(desk).comparison["erased"]
    assert found["cases"] == 1 and found["named"][0]["name"] == "Second made-up case"


# --------------------------------------------------------------------------- it fails, step by step


def test_nothing_happens_without_the_word_the_owner_or_a_fitting_plan(later):
    desk, plan, vault_before = later, compared(later), files_in(later.vault)
    for typed in ("", "restore", " RESTORE"):
        with pytest.raises(backups.BackupError, match="Type RESTORE"):
            go(desk, plan, typed)
    staff = get_user_model().objects.create_user("staff", is_staff=True)
    with pytest.raises(backups.BackupError, match="Only the owner"):
        restore_plan.run(plan.id, "RESTORE", user=staff, services=desk.app)
    staff.delete()
    with pytest.raises(restore_plan.PlanExpired):
        restore_plan.run("another", "RESTORE", user=desk.owner, services=desk.app)
    assert desk.app.log == [] and files_in(desk.vault) == vault_before
    assert Task.objects.get(pk=desk.task.pk).title == "New wording"


@pytest.mark.parametrize("change", ["added", "edited", "deleted", "app", "backup"])
def test_a_plan_expires_when_anything_changes(later, monkeypatch, change):
    desk, plan = later, compared(later)
    get_user_model().objects.filter(pk=desk.owner.pk).update(last_login=timezone.now())  # signing in is not a change
    backups.check_backup(desk.backup, user=desk.owner)
    restore_plan._still_fits(plan)
    if change == "added":
        Task.objects.create(proceeding=desk.case, title="Another", created_by=desk.owner)
    elif change == "edited":
        Task.objects.filter(pk=desk.task.pk).update(title="Edited again")
    elif change == "deleted":
        Task.objects.filter(pk=desk.task.pk).delete()
    elif change == "app":
        monkeypatch.setattr(version, "APP_VERSION", "99.0.0")
    else:
        backups.resolve_archive_path(desk.backup).write_bytes(b"another file")
    with pytest.raises(restore_plan.PlanExpired):
        go(desk, plan)
    assert desk.app.log == [] and not BackupRecord.objects.filter(trigger="before_restore").exists()


def test_a_backup_that_is_newer_or_damaged_is_refused(later, monkeypatch):
    desk, before = later, everything()
    path = backups.resolve_archive_path(desk.backup)
    with monkeypatch.context() as m:
        m.setattr(version, "APP_VERSION", "0.0.1")
        with pytest.raises(backups.BackupError, match="newer version"):
            compared(desk)
    path.write_bytes(path.read_bytes()[:-300])
    with pytest.raises(backups.BackupError, match="damaged"):
        compared(desk)
    assert everything() == before and restore_work.load() is None and databases.names()[1] not in databases.oids()


def _fail(monkeypatch, where, name, after=False):
    real = getattr(where, name)

    def broken(*args, **kwargs):
        if after:
            real(*args, **kwargs)
        raise backups.BackupError(f"synthetic: {name}")

    monkeypatch.setattr(where, name, broken)


STEPS = {
    "unpacking": (databases, "make_copy", False),
    "comparing": (restore_compare, "compare", False),
}


@pytest.mark.parametrize("step", STEPS)
def test_a_failure_before_the_word_leaves_nothing_behind(later, monkeypatch, step):
    desk, before, vault_before = later, everything(), files_in(later.vault)
    _fail(monkeypatch, *STEPS[step])
    with pytest.raises(backups.BackupError, match="synthetic"):
        compared(desk)
    assert everything() == before and files_in(desk.vault) == vault_before
    assert restore_work.load() is None and set(databases.oids()) == {databases.names()[0]}


@pytest.mark.parametrize("step", ["making", "checking", "swapping", "swapped", "files", "half the files", "upgrade",
                                  "identity", "log", "start"])
def test_a_failure_after_the_word_leaves_the_old_copy_working(later, monkeypatch, step):
    desk = later
    plan, before, vault_before = compared(desk), everything(), files_in(desk.vault)
    if step == "making":
        _fail(monkeypatch, backups, "_dump_database")
    elif step == "checking":
        monkeypatch.setattr(backups, "check_backup", lambda record, user=None: {"ok": False, "detail": "synthetic"})
    elif step in ("swapping", "swapped"):
        _fail(monkeypatch, databases, "swap", after=step == "swapped")
    elif step in ("files", "half the files"):
        _fail(monkeypatch, restore_vault, "add_missing", after=step != "files")
    elif step == "upgrade":
        monkeypatch.setattr(upgrade, "run_upgrade", lambda: upgrade.Result(code=6, status="failed", message="synthetic"))
    elif step == "identity":
        _fail(monkeypatch, restore_after, "_own_identity")
    elif step == "log":
        monkeypatch.setattr(BackupRestore.objects, "create", lambda **kw: 1 / 0)
    else:
        desk.app.fail_starts = 1

    with pytest.raises(backups.BackupError):
        go(desk, plan)

    monkeypatch.undo()
    monkeypatch.setattr(version, "EDITION", "desktop")
    assert_as_before(desk, before, vault_before)
    safety = BackupRecord.objects.filter(trigger="before_restore", status="ok")
    assert safety.exists() == (step != "making")
    if step not in ("making", "checking"):
        assert backups.check_backup(safety.get())["ok"]
        go(desk, compared(desk))  # and a second try works
        assert Task.objects.get(pk=desk.task.pk).title == "Old wording"


def test_another_program_using_the_database_stops_the_restore(later):
    desk, plan = later, compared(later)
    before, vault_before = everything(), files_in(desk.vault)
    with upgrade._raw_connect() as other:
        with pytest.raises(backups.BackupError, match="still using"):
            restore_plan.run(plan.id, "RESTORE", user=desk.owner, services=desk.app)
        assert other.execute("SELECT 1").fetchone() == (1,)  # it was not thrown out
    assert_as_before(desk, before, vault_before)


@pytest.mark.parametrize("moment", ["before the swap", "after the swap", "after the start"])
def test_a_crash_is_put_right_at_the_next_start(later, monkeypatch, moment):
    desk, plan = later, compared(later)
    before, vault_before = everything(), files_in(desk.vault)
    plan.safety_stamp = restore_plan._safety_backup(desk.owner)
    saved = restore_after.saved_backups()
    plan.state = restore_work.SWAPPING
    restore_work.save(plan)
    if moment != "before the swap":
        databases.swap()
        files = restore_vault.add_missing(Path(plan.source))
    if moment == "after the start":
        restore_after.finish(plan, saved, files, username="owner")
        plan.state = restore_work.FINISHED
        restore_work.save(plan)
        assert restore_plan.recover() == "tidied"
        assert Task.objects.get(pk=desk.task.pk).title == "Old wording"
        assert set(databases.oids()) == {databases.names()[0]}
        return
    with pytest.raises(backups.BackupError, match="did not finish"):
        compared(desk)
    assert restore_plan.recover() == "put_back"
    desk.app.start()
    assert_as_before(desk, before, vault_before)
    assert restore_plan.recover() == "nothing"
