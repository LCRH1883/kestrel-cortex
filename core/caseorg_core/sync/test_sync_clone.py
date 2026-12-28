"""A copied database gets its own sync identity (clone.py). Synthetic data only.

The first tests use real separate databases (``s5_testing``): a paired desktop's database is copied, as a backup
restored on a second computer would be, and both copies keep working. The others check the rules on one database:
a server keeps its identity, a standalone desktop can still number evidence, and restoring into the same database
(an in-app backup restore, an upgrade's restore point) never changes the fingerprint.
"""

from __future__ import annotations

import subprocess
import uuid
from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.db import connection

from caseorg_core.audit import actions
from caseorg_core.audit.models import AuditEvent
from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import numbering
from caseorg_core.platform import restore, upgrade, version
from caseorg_core.tasks.models import Task

from . import clone, client, labels, serializer
from .identity import current_replica, uuid_for
from .models import LabelBlock, Replica, SyncChange, SyncConflict, SyncDevice, SyncIdentity, SyncPairingCode, SyncPeer
from .s5_testing import HUB_URL, Copies, CopyTransport

OTHER_COMPUTER = "0" * 64


@pytest.fixture
def copies(transactional_db):
    made = Copies(f"cl{uuid.uuid4().hex[:6]}")
    assert made.template.startswith("test_")
    try:
        yield made
    finally:
        made.drop()


def _pair(copies, hub, desk, transport):
    with copies.on(hub):
        _, code = SyncPairingCode.issue(hub.user, desk.name)
    with copies.on(desk):
        client.pair_with_hub(HUB_URL, code, f"Desk {desk.name}", desk.user, transport=transport)


def _sync(copies, desk, transport):
    with copies.on(desk):
        return client.sync_once(user=desk.user, transport=transport)


def test_a_copied_desktop_gets_a_new_identity_and_both_copies_keep_syncing(copies):
    hub, desk = copies.create("hub"), copies.create("a")
    for copy in (hub, desk):
        with copies.on(copy):
            copy.user = get_user_model().objects.create_superuser("clone-owner", password="a-long-test-password")
    with copies.on(hub):
        case = Proceeding.objects.create(code="CL", court_file_number="F-CL", court="Test court", title="Clone")
        Task.objects.create(proceeding=case, title="Shared", created_by=hub.user)
    transport = CopyTransport(copies, hub)
    _pair(copies, hub, desk, transport)
    assert _sync(copies, desk, transport)["status"] == SyncPeer.Status.SYNCED
    with copies.on(desk):
        assert numbering.next_label().startswith("EV-")  # numbered from a block the server reserved for it
        original_blocks = set(LabelBlock.objects.values_list("pk", "replica"))

    second = copies.copy_of(desk, "a2")  # the backup restored on a second computer
    with copies.on(second):
        old_uuid = current_replica().uuid
        assert old_uuid == desk.replica
        made_on_copy = Task.objects.create(proceeding=Proceeding.objects.get(code="CL"), title="Made on the copy",
                                           created_by=second.user)
        Task.objects.filter(title="Shared").update(title="Edited on the copy")
    with copies.on(desk):
        Task.objects.filter(title="Shared").update(title="Edited on the original")
    assert _sync(copies, desk, transport)["status"] == SyncPeer.Status.SYNCED

    # The copy must not reach the server with the original's token.
    with patch.object(CopyTransport, "request_json", side_effect=AssertionError("sent with the original's token")):
        result = _sync(copies, second, transport)
    assert result == {"status": SyncPeer.Status.ERROR, "detail": clone.COPIED_DETAIL}
    with copies.on(second):
        replica = Replica.objects.get(pk=1)
        peer = SyncPeer.objects.get()
        assert replica.uuid != old_uuid and replica.role == Replica.Role.SPOKE
        assert peer.device_token == "" and peer.status_detail == clone.COPIED_DETAIL
        # Nothing waiting to be sent was lost: the copy's own changes are still after its push cursor, as its own.
        pending = SyncChange.objects.filter(seq__gt=peer.last_pushed_cursor)
        assert pending.filter(row_uuid=uuid_for(made_on_copy)).exists()
        assert not SyncChange.objects.filter(origin_replica=old_uuid).exists()
        assert not SyncIdentity.objects.filter(origin_replica=old_uuid).exists()
        # The original's reserved numbers stay the original's: the copy numbers provisionally until it is paired.
        assert set(LabelBlock.objects.values_list("pk", "replica")) == original_blocks
        label = numbering.next_label()
        assert label.startswith(f"EV-{replica.uuid.hex[-6:].upper()}-"), label
        assert AuditEvent.objects.filter(action=actions.SYNC_DISCONNECTED,
                                         detail__reason="copied_database").count() == 1
        assert clone.check_copied_database() == "same"  # decided once

    _pair(copies, hub, second, transport)
    result = _sync(copies, second, transport)
    assert result["status"] == SyncPeer.Status.SYNCED and len(result["conflicts"]) == 1, result
    with copies.on(hub):
        assert SyncDevice.objects.count() == 2
        assert Task.objects.filter(title="Made on the copy").exists()
        assert Task.objects.get(title="Edited on the original")  # the first to arrive stays
        conflict = SyncConflict.objects.get(status="pending")  # the copy's edit is kept for review, not dropped
        assert conflict.device.replica_uuid != old_uuid and conflict.desktop_fields["title"] == "Edited on the copy"
    # The original keeps its identity and now receives what the copy made.
    assert _sync(copies, desk, transport)["status"] == SyncPeer.Status.SYNCED
    with copies.on(desk):
        assert current_replica().uuid == old_uuid
        assert Task.objects.filter(title="Made on the copy").exists()


def test_restoring_into_the_same_database_keeps_the_identity_and_elsewhere_gets_a_new_one(copies, tmp_path):
    """The in-app restore and an upgrade's restore point write into the same database; another computer does not."""
    desk = copies.create("d")
    with copies.on(desk):
        Replica.objects.filter(pk=1).update(role=Replica.Role.SPOKE)
        assert clone.check_copied_database() == "same"  # its fingerprint was recorded when it was made
        own = current_replica().uuid
        dump = tmp_path / "db.dump"
        subprocess.run(["pg_dump", "-Fc", "--no-password", *upgrade._pg_args(), "-d", desk.database, "-f", str(dump)],
                       check=True, env=upgrade._pg_env(), capture_output=True)
        restore._restore_database(dump, wipe_schema=True)  # Settings → Backups → Restore, same computer
        assert clone.check_copied_database() == "same" and current_replica().uuid == own
        point = upgrade.make_restore_point(version.APP_VERSION, version.schema_state())  # before an upgrade
        upgrade.restore(point)  # exit 6 / upgrade --restore-pending
        assert clone.check_copied_database() == "same" and current_replica().uuid == own

    elsewhere = copies.empty("e")
    with copies.on(elsewhere):
        restore._restore_database(dump, wipe_schema=False)  # the same backup on a second computer
        assert current_replica().uuid == own
        assert clone.check_copied_database() == "new_identity" and current_replica().uuid != own


# --------------------------------------------------------------------------- one database


@pytest.mark.django_db
def test_the_same_database_is_recorded_once_then_left_alone():
    Replica.objects.filter(pk=1).update(instance_fingerprint="")
    assert clone.check_copied_database() == "recorded"
    assert clone.check_copied_database() == "same"
    assert Replica.objects.get(pk=1).instance_fingerprint == clone.database_fingerprint()


@pytest.mark.django_db
def test_a_moved_server_keeps_its_identity_because_desktops_check_it():
    user = get_user_model().objects.create_superuser("server-owner", password="a-long-test-password")
    SyncDevice.mint("Laptop", uuid.uuid4(), user)
    before = current_replica().uuid
    for edition in ("server", "desktop"):
        with patch.object(version, "EDITION", edition):
            Replica.objects.filter(pk=1).update(instance_fingerprint=OTHER_COMPUTER)
            assert clone.check_copied_database() == "trusted"
    assert current_replica().uuid == before


@pytest.mark.django_db
def test_a_copied_standalone_desktop_gets_a_new_identity_and_still_numbers_evidence():
    user = get_user_model().objects.create_superuser("desk-owner", password="a-long-test-password")
    case = Proceeding.objects.create(code="SA", court_file_number="F-SA", court="Test court", title="Standalone")
    task = Task.objects.create(proceeding=case, title="Made here", created_by=user)
    old = current_replica().uuid
    block = LabelBlock.objects.create(series=labels.EVIDENCE, start=900, end=949, next_value=900, replica=old)
    Replica.objects.filter(pk=1).update(instance_fingerprint=OTHER_COMPUTER)
    with patch.object(version, "EDITION", "server"):
        assert clone.check_copied_database() == "trusted"  # a server never changes its identity
    Replica.objects.filter(pk=1).update(instance_fingerprint=OTHER_COMPUTER)
    with patch.object(version, "EDITION", "desktop"):
        assert clone.check_copied_database() == "new_identity"
    new = current_replica().uuid
    assert new != old and SyncIdentity.objects.get(uuid=uuid_for(task)).origin_replica == new
    assert numbering.next_label().startswith("EV-")  # a standalone copy numbers from its own counter
    block.refresh_from_db()
    assert block.replica == old and block.next_value == 900  # the original's block is untouched
    with connection.cursor() as cur:
        cur.execute("SELECT caseorg_replica_uuid()")
        assert cur.fetchone()[0] == new
    later = Task.objects.create(proceeding=case, title="Made after", created_by=user)
    assert SyncChange.objects.filter(row_uuid=uuid_for(later)).get().origin_replica == new
    assert serializer.latest_cursor() > 0
