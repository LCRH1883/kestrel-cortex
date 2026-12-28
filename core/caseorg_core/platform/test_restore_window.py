"""Restore… in Settings → Backups: what the window is told, the key for the desktop app, and its command. Made-up data."""

from __future__ import annotations

import json
import subprocess
import sys
import time
import uuid
from types import SimpleNamespace

import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import Client

from caseorg_core.documents.models import EvidenceItem
from caseorg_core.platform import (
    backups, restore_api, restore_databases as databases, restore_plan, restore_vault, restore_work, version,
)
from caseorg_core.platform.models import BackupRecord
from caseorg_core.platform.restore_testing import (  # noqa: F401 - fixtures
    add_item, assert_as_before, compared, damage, desk, everything, files_in, go, hold, later,
)
from caseorg_core.review.models import Restriction
from caseorg_core.sync.models import SyncDevice
from caseorg_core.tasks.models import Task

STATUS = "/api/settings/restore"


@pytest.fixture
def window(later, settings):  # noqa: F811
    settings.CASEORG_RESTORE_WINDOW = True
    return later


def as_owner() -> Client:
    client = Client()
    client.force_login(get_user_model().objects.get(username="owner"))
    return client


def post(client, path, **body):
    answer = client.post(f"/api/settings/{path}", json.dumps(body), content_type="application/json")
    return answer.status_code, answer.json()


def compare(client, desk):  # noqa: F811
    return post(client, f"backups/{desk.backup.pk}/restore/compare")


class Desktop:
    """The desktop program's side of the talk: answers each question by stopping or starting the made-up app."""

    def __init__(self, app, first, refuse=(), gone_at=""):
        self.app, self.answers, self.said, self.refuse, self.gone_at = app, [first], [], list(refuse), gone_at
        self.gone = False

    def write(self, text):
        self.said.append(json.loads(text))
        what = self.said[-1]["restore"]
        self.gone = self.gone or what == self.gone_at
        if self.gone:
            return
        if what in ("stop", "start"):
            if what in self.refuse:
                self.refuse.remove(what)
                self.answers.append({"ok": False, "message": f"It would not {what}."})
            else:
                getattr(self.app, what)()
                self.answers.append({"ok": True})

    def flush(self):
        pass

    def readline(self):
        return json.dumps(self.answers.pop(0)) + "\n" if self.answers else ""


def carry_out(desk, plan, key, word="RESTORE", **kw):  # noqa: F811
    other = Desktop(desk.app, {"plan": plan, "word": word, "key": key}, **kw)
    call_command("restore_backup", source=other, out=other)
    return other.said[-1]


# --------------------------------------------------------------------------- who, and where


def test_only_the_owner_of_a_desktop_that_syncs_with_nobody_is_offered_it(window, monkeypatch, settings):
    desk, owner = window, as_owner()  # noqa: F811
    assert owner.get(STATUS).json()["offered"] is True
    staff = Client()
    staff.force_login(get_user_model().objects.create_user("staff", is_staff=True))
    assert staff.get(STATUS).json() == {"offered": False, "comparing": None, "undone_at": None, "last": None}
    assert Client().get(STATUS).status_code == 403

    def refused():
        return owner.get(STATUS).json()["offered"] is False and compare(owner, desk)[0] == 403

    assert compare(staff, desk)[0] == 403 and post(staff, "restore/confirm")[0] == 403
    assert staff.get(f"{STATUS}/marks").status_code == 403
    with monkeypatch.context() as m:
        m.setattr(version, "EDITION", "server")
        assert refused()
    settings.CASEORG_RESTORE_WINDOW = False
    assert refused()
    settings.CASEORG_RESTORE_WINDOW = True
    SyncDevice.objects.create(name="Another desk", token_hash="x", token_prefix="x", user=desk.owner, replica_uuid=uuid.uuid4())
    assert refused()


# --------------------------------------------------------------------------- the whole way


def test_from_the_comparison_to_the_result(window):
    desk, owner = window, as_owner()  # noqa: F811
    sealed = add_item(desk, "EV-0009", b"sealed since")
    code, plan = compare(owner, desk)
    assert code == 200 and plan["marks"]["counts"] == {"not_for_court": 1} and plan["unsent"]["count"] > 0
    assert plan["marks"]["named"] == [
        {"kind": "not_for_court", "label": "EV-0001", "title": "Letter EV-0001", "case": "C1", "url": "/c/C1/evidence/EV-0001"}]
    assert plan["erased"]["items"] == 1 and "EV-0002" in plan["erased"]["named"][0]["name"]
    assert "uuid" not in json.dumps(plan)

    code, wrong = post(owner, "restore/confirm", plan=plan["id"], word="restore")
    assert code == 409 and "Type RESTORE" in wrong["detail"]
    code, key = post(owner, "restore/confirm", plan=plan["id"], word="RESTORE")
    assert code == 200
    done = carry_out(desk, plan["id"], key["key"])
    assert done["restore"] == "done" and desk.app.log == ["stop", "start"]
    assert Task.objects.get(pk=desk.task.pk).title == "Old wording"
    assert not EvidenceItem.objects.filter(pk=sealed.pk, label="EV-0009").exists()

    owner = as_owner()  # everyone was signed out
    last = owner.get(STATUS).json()["last"]
    safety = BackupRecord.objects.get(trigger="before_restore")
    assert last["undo_id"] == safety.pk and last["safety_name"] == safety.filename
    assert last["pair_again"] is True and last["marks_lost"] == 1 and last["files_added"] == 1 and last["seen"] is False
    lost = owner.get(f"{STATUS}/marks").json()
    assert [n["label"] for n in lost["named"]] == ["EV-0001"] and lost["hidden"] == lost["again"] == 0
    hold(desk, EvidenceItem.objects.get(label="EV-0001"))
    lost = owner.get(f"{STATUS}/marks").json()
    assert lost["named"] == [] and lost["again"] == 1
    assert post(owner, "restore/seen")[0] == 200 and owner.get(STATUS).json()["last"]["seen"] is True

    desk.backup = safety  # Undo this restore
    code, plan = compare(owner, desk)
    assert code == 200, plan
    _, key = post(owner, "restore/confirm", plan=plan["id"], word="RESTORE")
    assert carry_out(desk, plan["id"], key["key"])["restore"] == "done"
    assert Task.objects.get(pk=desk.task.pk).title == "New wording"
    last = as_owner().get(STATUS).json()["last"]
    assert last["seen"] is False and last["undo_id"] != safety.pk  # a result of its own, with its own way back


def test_a_restore_that_works_ends_the_word_about_one_that_did_not(window):
    desk = window  # noqa: F811
    for refuse in (["start"], []):
        owner = as_owner()
        _, plan = compare(owner, desk)
        _, key = post(owner, "restore/confirm", plan=plan["id"], word="RESTORE")
        carry_out(desk, plan["id"], key["key"], refuse=refuse)
        said = as_owner().get(STATUS).json()
        assert bool(said["undone_at"]) is bool(refuse) and (said["last"] is None) is bool(refuse)


def test_a_sealed_item_is_counted_and_not_named(window):
    desk = window  # noqa: F811
    Restriction.objects.create(item=desk.kept, category="sealed", active=True, created_by=desk.owner)
    _, plan = compare(as_owner(), desk)
    assert plan["marks"]["counts"] == {"not_for_court": 1, "sealed": 1}
    assert plan["marks"]["named"] == [] and plan["marks"]["hidden"] == 2
    assert "Letter EV-0001" not in json.dumps(plan)


# --------------------------------------------------------------------------- the key


def test_the_key_is_needed_works_once_and_runs_out(window, monkeypatch):
    desk, owner = window, as_owner()  # noqa: F811
    before = everything()
    _, plan = compare(owner, desk)
    assert carry_out(desk, plan["id"], "made up")["message"].startswith("The restore was not confirmed in time")
    _, key = post(owner, "restore/confirm", plan=plan["id"], word="RESTORE")
    with monkeypatch.context() as m:
        m.setattr(restore_plan.time, "time", lambda now=time.time(): now + restore_plan.GO_SECONDS + 5)
        assert carry_out(desk, plan["id"], key["key"])["restore"] == "failed"
    wrong = carry_out(desk, plan["id"], key["key"], word="restore")
    assert "Type RESTORE" in wrong["message"] and wrong["running"] is True
    assert carry_out(desk, plan["id"], key["key"])["message"].startswith("The restore was not confirmed")  # used
    assert desk.app.log == [] and everything() == before


def test_a_change_after_the_comparison_is_said_before_anything_stops(window):
    desk, owner = window, as_owner()  # noqa: F811
    _, plan = compare(owner, desk)
    _, key = post(owner, "restore/confirm", plan=plan["id"], word="RESTORE")
    Task.objects.create(proceeding=desk.case, title="Written meanwhile", created_by=desk.owner)
    code, said = post(owner, "restore/confirm", plan=plan["id"], word="RESTORE")
    assert code == 409 and said["code"] == "expired" and "Compare again" in said["detail"]
    assert "Compare again" in carry_out(desk, plan["id"], key["key"])["message"]
    assert desk.app.log == []


def test_the_command_does_nothing_while_the_window_is_off(window, settings):
    _, plan = compare(as_owner(), window)
    settings.CASEORG_RESTORE_WINDOW = False
    assert "not turned on" in carry_out(window, plan["id"], "x")["message"] and window.app.log == []


# --------------------------------------------------------------------------- services that do not stop or start


@pytest.mark.parametrize("refuse, running", [(["stop"], True), (["start"], True), (["start", "start"], False)])
def test_a_service_that_will_not_stop_or_start_leaves_the_old_copy(window, refuse, running):
    desk, owner = window, as_owner()  # noqa: F811
    before, vault_before = everything(), files_in(desk.vault)
    _, plan = compare(owner, desk)
    _, key = post(owner, "restore/confirm", plan=plan["id"], word="RESTORE")
    said = carry_out(desk, plan["id"], key["key"], refuse=refuse)
    assert said["restore"] == "failed" and said["running"] is running
    assert f"It would not {refuse[0]}." in said["message"]
    if not running:
        desk.app.start()  # what the desktop program then does itself
    assert_as_before(desk, before, vault_before)
    assert as_owner().get(STATUS).json()["undone_at"] is not None or refuse == ["stop"]


@pytest.mark.parametrize("moment", ["stop", "start"])
def test_the_desktop_program_goes_away_in_the_middle(window, moment):
    desk, owner = window, as_owner()  # noqa: F811
    before, vault_before = everything(), files_in(desk.vault)
    _, plan = compare(owner, desk)
    _, key = post(owner, "restore/confirm", plan=plan["id"], word="RESTORE")
    said = carry_out(desk, plan["id"], key["key"], gone_at=moment)
    assert said["restore"] == "failed" and said["running"] is False
    assert restore_plan.at_start() == "nothing"  # already put back
    desk.app.start()
    assert_as_before(desk, before, vault_before)


# --------------------------------------------------------------------------- before every start


def upgrade_command(env):
    return subprocess.run([sys.executable, "manage.py", "upgrade"], capture_output=True, text=True, env=env, cwd=env["CWD"])


@pytest.fixture
def starting(window, settings):
    """The first thing the desktop app runs, as its own program."""
    import os
    from pathlib import Path

    import config
    from django.db import connection

    env = {**os.environ, "CWD": str(Path(config.__file__).resolve().parents[1]), "CASEORG_EDITION": "desktop",
           "POSTGRES_DB": connection.settings_dict["NAME"], "RESTORE_POINT_DIR": str(settings.RESTORE_POINT_DIR),
           "VAULT_DIR": str(settings.VAULT_DIR), "BACKUP_DIR": str(settings.BACKUP_DIR)}

    def start(**more):
        connection.close()
        return upgrade_command({**env, **more})

    return SimpleNamespace(desk=window, start=start)


def test_the_app_puts_an_unfinished_restore_right_before_it_starts(starting):
    desk, plan = starting.desk, compared(starting.desk)  # noqa: F811
    before, vault_before = everything(), files_in(desk.vault)
    plan.state = restore_work.SWAPPING
    restore_work.save(plan)
    databases.swap()
    assert Task.objects.get(pk=desk.task.pk).title == "Old wording"
    done = starting.start()
    assert done.returncode == 0 and "put_back" in done.stdout, done.stdout + done.stderr
    desk.app.start()
    assert_as_before(desk, before, vault_before)
    assert as_owner().get(STATUS).json()["undone_at"]


def test_the_app_does_not_start_when_that_is_impossible(starting):
    desk, plan = starting.desk, compared(starting.desk)  # noqa: F811
    plan.state = restore_work.SWAPPING
    restore_work.save(plan)
    databases.swap()
    with databases.admin() as admin:  # made up: the old database is gone
        aside = databases.names()[2]
        admin.execute(f'ALTER DATABASE "{aside}" RENAME TO "{aside}x"')
        try:
            here = databases.oids()
            done = starting.start()
            assert done.returncode == 7 and "could not be put right" in done.stderr
            assert databases.oids() == here and restore_work.load().state == restore_work.SWAPPING
        finally:
            admin.execute(f'ALTER DATABASE "{aside}x" RENAME TO "{aside}"')
    assert starting.start().returncode == 0  # and once it is there again, it is put back
    assert Task.objects.get(pk=desk.task.pk).title == "New wording"


def test_a_comparison_nobody_looks_at_any_more_is_dropped_at_the_start(starting):
    compared(starting.desk)
    assert starting.start(CASEORG_EDITION="server").returncode == 0 and restore_work.exists()
    assert starting.start().returncode == 0
    assert not restore_work.exists() and databases.names()[1] not in databases.oids()
    restore_work.folder().mkdir()
    (restore_work.folder() / "plan.json").write_text("{ half")
    assert starting.start().returncode == 0 and not restore_work.folder().exists()


# --------------------------------------------------------------------------- damaged evidence, cancel


def test_damaged_evidence_is_counted_and_listed_in_diagnostics(window):
    desk, owner = window, as_owner()  # noqa: F811
    assert owner.get("/api/settings/diagnostics/damaged").json()["total"] == 0
    damage(desk.kept)
    code, said = compare(owner, desk)
    assert code == 409 and said["code"] == "damaged_evidence"
    assert "1 evidence file on this computer does not match its fingerprint" in said["detail"]
    assert databases.names()[1] not in databases.oids() and desk.app.log == []
    found = owner.get("/api/settings/diagnostics/damaged").json()
    assert [f["label"] for f in found["files"]] == ["EV-0001"] and found["hidden"] == 0
    assert found["files"][0]["where"][0]["url"] == "/c/C1/evidence/EV-0001"
    Restriction.objects.create(item=desk.kept, category="sealed", active=True, created_by=desk.owner)
    found = owner.get("/api/settings/diagnostics/damaged").json()
    assert found["files"] == [] and found["total"] == found["hidden"] == 1


@pytest.mark.parametrize("at", ["evidence", "compare", "done", "after"])
def test_cancel_stops_at_the_next_step_and_leaves_nothing(window, monkeypatch, at):
    desk, owner = window, as_owner()  # noqa: F811
    real = restore_api.COMPARING.reached

    def pressed(step):
        if step == at:
            assert owner.get(STATUS).json()["comparing"] == {"backup_id": desk.backup.pk, "step": {
                "evidence": "backup", "compare": "unpack", "done": "compare"}[at]}
            assert compare(owner, desk)[1]["code"] == "refused"  # one at a time
            assert post(owner, "restore/cancel")[0] == 200
        real(step)

    monkeypatch.setattr(restore_api.COMPARING, "reached", pressed)
    code, said = compare(owner, desk)
    if at == "after":
        assert code == 200 and post(owner, "restore/cancel")[0] == 200
    else:
        assert code == 409 and said["code"] == "cancelled"
    assert not restore_work.exists() and databases.names()[1] not in databases.oids()
    assert owner.get(STATUS).json()["comparing"] is None


def test_a_crash_while_files_are_added_is_put_right(starting, monkeypatch):
    desk, plan = starting.desk, compared(starting.desk)  # noqa: F811
    before, vault_before = everything(), files_in(desk.vault)

    class Killed(BaseException):
        pass

    def killed(*args, **kwargs):
        raise Killed

    monkeypatch.setattr(restore_vault, "add_missing", killed)
    monkeypatch.setattr(restore_plan, "_put_back", killed)  # a killed program tidies nothing
    with pytest.raises(Killed):
        go(desk, plan)
    monkeypatch.undo()
    monkeypatch.setattr(version, "EDITION", "desktop")
    assert restore_work.load().state == restore_work.SWAPPING
    done = starting.start()
    assert done.returncode == 0 and "put_back" in done.stdout, done.stdout + done.stderr
    desk.app.start()
    assert_as_before(desk, before, vault_before)
    assert backups.check_backup(BackupRecord.objects.get(trigger="before_restore"))["ok"]
