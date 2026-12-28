"""Test helpers for the safe restore: a paired desktop on real databases of its own (``s5_testing``). Made-up data only."""

from __future__ import annotations

import os
import subprocess
import sys
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest
from django.contrib.auth import get_user_model
from django.contrib.sessions.models import Session
from django.db import connection
from django.test import Client
from django.utils import timezone

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import trash, vault
from caseorg_core.documents.models import Acquisition, DocumentVersion, EvidenceItem, UseGrant
from caseorg_core.platform import (
    backups, restore_compare, restore_databases as databases, restore_plan, restore_work, version,
)
from caseorg_core.review.models import PrivilegeAssessment
from caseorg_core.sync.models import Replica, SyncPeer
from caseorg_core.sync.s5_testing import Copies
from caseorg_core.tasks.models import Task


class App:
    """Stands in for the app's services. ``start`` proves the copy in use works: another program opens it, checks the
    schema, and a signed-in person reads a case."""

    def __init__(self):
        self.running, self.log, self.fail_starts = True, [], 0

    def stop(self):
        self.running = False
        self.log.append("stop")

    def start(self):
        if self.fail_starts:
            self.fail_starts -= 1
            self.log.append("start failed")
            raise RuntimeError("synthetic: the app does not start")
        self.log.append("start")
        works()
        self.running = True


def works() -> None:
    connection.close()
    import config

    done = subprocess.run([sys.executable, "manage.py", "upgrade", "--check"], capture_output=True, text=True,
                          cwd=Path(config.__file__).resolve().parents[1],
                          env={**os.environ, "POSTGRES_DB": connection.settings_dict["NAME"]})
    assert done.returncode == 0, done.stdout + done.stderr
    client = Client()
    client.force_login(get_user_model().objects.get(username="owner"))
    assert client.get("/api/proceedings").status_code == 200
    Session.objects.all().delete()
    connection.close()


def files_in(folder: Path) -> dict[str, tuple]:
    """{path: (content, inode, time)}: a rewritten file shows even with the same bytes."""
    return {str(p.relative_to(folder)): (p.read_bytes(), p.stat().st_ino, p.stat().st_mtime_ns)
            for p in folder.rglob("*") if p.is_file() and "restore-points" not in p.parts}


@pytest.fixture
def desk(transactional_db, settings, tmp_path, monkeypatch):
    settings.VAULT_DIR, settings.BACKUP_DIR = tmp_path / "vault", tmp_path / "backups"
    settings.RESTORE_POINT_DIR = tmp_path / "points"
    settings.VAULT_DIR.mkdir(exist_ok=True)
    monkeypatch.setattr(version, "EDITION", "desktop")
    copies = Copies(f"rp{uuid.uuid4().hex[:6]}")
    here = copies.create("d")
    try:
        with copies.on(here):
            owner = get_user_model().objects.create_superuser("owner", password="a-long-test-password")
            case = Proceeding.objects.create(code="C1", label="Made up", court_file_number="F-1", is_synthetic=True)
            Replica.objects.filter(pk=1).update(role=Replica.Role.SPOKE)
            SyncPeer.objects.create(pk=1, server_url="https://hub.example", hub_replica_uuid=uuid.uuid4(),
                                    device_token="cxs_made-up", token_prefix="cxs_made-up", last_cursor=7)
            yield SimpleNamespace(owner=owner, case=case, vault=settings.VAULT_DIR, app=App(), copies=copies, here=here)
    finally:
        copies._switch(None)
        copies.conn.close()
        with copies._admin() as admin:
            for suffix in (databases.COPY, databases.ASIDE):
                admin.execute(f'DROP DATABASE IF EXISTS "{here.database}{suffix}" WITH (FORCE)')
        copies.drop()


def add_item(desk, label: str, content: bytes) -> EvidenceItem:
    source = desk.vault / "source.bin"
    source.write_bytes(content)
    blob, _ = vault.commit(vault.receive_path(source, proceeding=desk.case), "text/plain", proceeding=desk.case)
    source.unlink()
    item = EvidenceItem.objects.create(proceeding=desk.case, label=label, title=f"Letter {label}", created_by=desk.owner,
                                       is_synthetic=True)
    acquisition = Acquisition.objects.create(evidence_item=item, blob=blob, original_filename=f"{label}.txt",
                                             request_id=uuid.uuid4().hex, created_by=desk.owner)
    DocumentVersion.objects.create(evidence_item=item, number=1, blob=blob, original_name=f"{label}.txt", kind="other",
                                   created_by=desk.owner)
    UseGrant.objects.create(proceeding=desk.case, acquisition=acquisition, status=UseGrant.Status.APPROVED)
    return item


def damage(item) -> None:
    path = item.versions.get().blob.path
    path.chmod(0o644)
    path.write_bytes(b"damaged on this disk")
    path.chmod(0o444)


def hold(desk, item, state="asserted", supersedes=None):
    return PrivilegeAssessment.objects.create(item=item, state=state, reviewer=desk.owner, reviewed_at=timezone.now(),
                                              supersedes=supersedes)


def erase(desk, item) -> None:
    trash.trash(desk.case, item, reason="", user=desk.owner)
    trash.erase(desk.case, EvidenceItem.objects.get(pk=item.pk), confirm=item.label, user=desk.owner)


@pytest.fixture
def later(desk):
    """A backup of two items; since then one was erased, one was added, and work went on."""
    desk.kept, desk.gone = add_item(desk, "EV-0001", b"kept"), add_item(desk, "EV-0002", b"erased later")
    desk.task = Task.objects.create(proceeding=desk.case, title="Old wording", created_by=desk.owner)
    desk.backup = backups.create_backup(user=desk.owner)
    erase(desk, desk.gone)
    desk.new = add_item(desk, "EV-0003", b"added later")
    Task.objects.filter(pk=desk.task.pk).update(title="New wording")
    hold(desk, desk.kept)
    return desk


def compared(desk) -> restore_work.Plan:
    return restore_plan.prepare(desk.backup, user=desk.owner)


def go(desk, plan, typed="RESTORE"):
    return restore_plan.run(plan.id, typed, user=desk.owner, services=desk.app)


def everything() -> str:
    return restore_compare.marker(connection.settings_dict["NAME"])


def assert_as_before(desk, before: str, vault_before: dict) -> None:
    """The old copy is in use and unchanged, the app runs on it, and nothing in the vault was lost or rewritten."""
    assert desk.app.running and desk.app.log[-1] == "start"
    assert everything() == before
    assert Task.objects.get(pk=desk.task.pk).title == "New wording"
    assert SyncPeer.objects.get(pk=1).device_token == "cxs_made-up"
    now = files_in(desk.vault)
    assert {path: now.get(path) for path in vault_before} == vault_before
    assert databases.names()[2] not in databases.oids()
    Task.objects.create(proceeding=desk.case, title="Work goes on", created_by=desk.owner)
