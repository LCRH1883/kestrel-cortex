"""A paired desktop after a safe restore (``platform.restore_plan``): it pairs again and catches up. Made-up data.

Changes that were unsent when the backup was made were sent afterwards. The restored copy still has them as unsent, so
they go up a second time. What the server has as it was sent changes nothing; what was edited there since becomes a
question for a person, never a silent overwrite.
"""

from __future__ import annotations

import uuid

import pytest
from django.contrib.auth import get_user_model

from caseorg_core.cases.models import Proceeding
from caseorg_core.platform import backups, restore_databases, restore_plan, version
from caseorg_core.platform.management.commands.restore_safely import NothingRunning
from caseorg_core.tasks.models import Task

from . import client
from .models import Replica, SyncConflict, SyncDevice, SyncPairingCode, SyncPeer
from .s5_testing import HUB_URL, Copies, CopyTransport


@pytest.fixture
def copies(transactional_db, settings, tmp_path):
    settings.VAULT_DIR, settings.BACKUP_DIR = tmp_path / "vault", tmp_path / "backups"
    settings.RESTORE_POINT_DIR = tmp_path / "points"
    settings.VAULT_DIR.mkdir(exist_ok=True)
    made = Copies(f"sr{uuid.uuid4().hex[:6]}")
    try:
        yield made
    finally:
        made._switch(None)
        made.conn.close()
        with made._admin() as admin:
            for copy in made.copies:
                for suffix in (restore_databases.COPY, restore_databases.ASIDE):
                    admin.execute(f'DROP DATABASE IF EXISTS "{copy.database}{suffix}" WITH (FORCE)')
        made.drop()


def _pair(copies, hub, desk, net):
    with copies.on(hub):
        _, code = SyncPairingCode.issue(hub.user, "Desk")
    with copies.on(desk):
        client.pair_with_hub(HUB_URL, code, "Desk", desk.user, transport=net)


def test_work_sent_after_the_backup_goes_up_again_without_overwriting_anything(copies, monkeypatch):
    hub, desk = copies.create("hub"), copies.create("a")
    for copy in (hub, desk):
        with copies.on(copy):
            copy.user = get_user_model().objects.create_superuser("sr-owner", password="a-long-test-password")
    with copies.on(hub):
        case = Proceeding.objects.create(code="SR", court_file_number="F-SR", court="Test court", title="Restore")
        for title in ("one", "two", "three"):
            Task.objects.create(proceeding=case, title=title, created_by=hub.user)
    net = CopyTransport(copies, hub)
    _pair(copies, hub, desk, net)

    def sync():
        with copies.on(desk):
            return client.sync_once(user=desk.user, transport=net)

    assert sync()["status"] == "synced"
    with copies.on(desk):
        monkeypatch.setattr(version, "EDITION", "desktop")
        for title in ("one", "two"):
            Task.objects.filter(title=title).update(title=f"{title}, edited here")  # unsent when the backup is made
        backup = backups.create_backup(user=desk.user)
        old = Replica.objects.get(pk=1).uuid
    assert sync()["status"] == "synced"  # sent now
    with copies.on(hub):
        assert Task.objects.filter(title__endswith="edited here").count() == 2
        Task.objects.filter(title="two, edited here").update(title="two, edited on the server since")
        Task.objects.filter(title="three").update(title="three, edited on the server since")
    with copies.on(desk):
        Task.objects.create(proceeding=Proceeding.objects.get(code="SR"), title="made here since", created_by=desk.user)
    assert sync()["status"] == "synced"

    with copies.on(desk):
        plan = restore_plan.prepare(backup, user=desk.user)
        assert plan.comparison["unsent"]["count"] == 0
        restore_plan.run(plan.id, "RESTORE", user=desk.user, services=NothingRunning())
        assert Replica.objects.get(pk=1).uuid != old and SyncPeer.objects.get(pk=1).device_token == ""
        assert not Task.objects.filter(title="made here since").exists()
    assert sync()["status"] == "error"  # no token: nothing reaches the server before it is paired again
    _pair(copies, hub, desk, net)
    result = sync()
    assert result["status"] == "synced", result

    with copies.on(hub):
        titles = set(Task.objects.values_list("title", flat=True))
        assert titles == {"one, edited here", "two, edited on the server since", "three, edited on the server since",
                          "made here since"}
        assert SyncDevice.objects.count() == 2
        questions = [c.desktop_fields.get("title") for c in SyncConflict.objects.filter(status="pending")]
        assert questions == ["two, edited here"]
    with copies.on(desk):  # a restore does not undo what reached the server
        assert {"made here since", "three, edited on the server since"} <= set(Task.objects.values_list("title", flat=True))
