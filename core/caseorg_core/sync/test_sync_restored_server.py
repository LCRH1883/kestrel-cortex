"""A desktop notices that its server was put back from an older backup (restored.py). Synthetic data only.

Real separate databases (``s5_testing``): ``hub`` is the server, ``backup`` a byte-for-byte copy of it taken earlier.
"Restoring" points the desktop's network at that copy, which has the server's identity and older data.
"""

from __future__ import annotations

import uuid

import pytest
from django.contrib.auth import get_user_model

from caseorg_core.cases.models import Proceeding
from caseorg_core.platform import upgrade, version
from caseorg_core.tasks.models import Task

from . import client, labels, restored, serializer
from .identity import uuid_for
from .models import (
    LabelBlock, SyncCasePolicy, SyncChange, SyncConflict, SyncDevice, SyncPairingCode, SyncPeer,
)
from .s5_testing import HUB_URL, Copies, CopyTransport

RESTORED = "server_restored"


@pytest.fixture
def copies(transactional_db):
    made = Copies(f"rs{uuid.uuid4().hex[:6]}")
    assert made.template.startswith("test_")
    try:
        yield made
    finally:
        made.drop()


class Office:
    """A server with one case, a paired desktop in step with it, and the desktop's network."""

    def __init__(self, copies):
        self.copies = copies
        self.hub, self.desk = copies.create("hub"), copies.create("a")
        for copy in (self.hub, self.desk):
            with copies.on(copy):
                copy.user = get_user_model().objects.create_superuser("rs-owner", password="a-long-test-password")
        with copies.on(self.hub):
            Proceeding.objects.create(code="RS", court_file_number="F-RS", court="Test court", title="Restore")
        self.task(self.hub, "Before the backup")
        self.net = CopyTransport(copies, self.hub)
        self.pair()
        assert self.sync()["status"] == "synced"

    def task(self, copy, title):
        with self.copies.on(copy):
            return Task.objects.create(proceeding=Proceeding.objects.get(code="RS"), title=title,
                                       created_by=copy.user).pk

    def titles(self, copy):
        with self.copies.on(copy):
            return set(Task.objects.values_list("title", flat=True))

    def pair(self):
        with self.copies.on(self.net.hub):
            _, code = SyncPairingCode.issue(self.net.hub.user, "Desk")
        with self.copies.on(self.desk):
            client.pair_with_hub(HUB_URL, code, "Desk", self.desk.user, transport=self.net)

    def sync(self):
        with self.copies.on(self.desk):
            for _ in range(5):
                result = client.sync_once(user=self.desk.user, transport=self.net)
                if not result.get("has_more"):
                    break
            return result

    def backup(self, name="backup"):
        return self.copies.copy_of(self.net.hub, name)

    def rejoin(self):
        with self.copies.on(self.desk):
            client.rejoin_hub(self.desk.user, transport=self.net)

    def disconnect(self):
        with self.copies.on(self.desk):
            client.disconnect_from_hub(self.desk.user)

    def restore(self, old, *, note=True):
        """The server is put back to ``old``. ``note``: with one of the app's own restore commands."""
        if note:
            with self.copies.on(old):
                restored.mark_restored()
        self.net.hub = old

    def peer(self):
        with self.copies.on(self.desk):
            return SyncPeer.objects.get()


@pytest.fixture
def office(copies):
    return Office(copies)


class OlderServer(CopyTransport):
    """A server from before restores were noted; ``cursor=False``: from before it told its position."""

    cursor = True

    def request_json(self, method, url, *, token=None, body=None):
        status, answer = super().request_json(method, url, token=token, body=body)
        if url.endswith("/hello"):
            answer.pop("restores", None)
            if not self.cursor:
                answer.pop("latest_cursor", None)
        return status, answer


# --------------------------------------------------------------------------- noticing it


def test_a_server_behind_this_desktop_stops_the_sync_before_anything_moves(office):
    old = office.backup()
    office.task(office.hub, "Lost with the server")
    assert office.sync()["status"] == "synced"  # the desktop is now ahead of the backup
    office.restore(old, note=False)
    office.task(office.desk, "Made on the desktop")
    result = office.sync()
    assert result["status"] == RESTORED, result
    assert "restored from an older backup" in office.peer().status_detail
    assert "Made on the desktop" not in office.titles(old)  # nothing was sent
    assert office.sync()["status"] == RESTORED  # and it stays stopped until a person chooses


def test_a_restored_server_that_has_passed_the_desktop_again_is_noticed(office):
    old = office.backup()
    office.task(office.hub, "Lost with the server")
    assert office.sync()["status"] == "synced"
    office.restore(old)
    for n in range(8):  # more changes than were lost: its position alone looks normal
        office.task(old, f"New on the restored server {n}")
    with office.copies.on(old):
        assert SyncChange.objects.order_by("-seq").first().seq > office.peer().last_cursor
    assert office.sync()["status"] == RESTORED


def test_work_sent_but_not_yet_followed_by_a_pull_counts_as_seen(office):
    old = office.backup()
    office.task(office.desk, "Sent, then lost")
    with office.copies.on(office.desk):
        assert client.push_once(user=office.desk.user, transport=office.net)["pushed"] >= 1
    office.restore(old, note=False)
    assert office.sync()["status"] == RESTORED


# --------------------------------------------------------------------------- no false alarm


def test_an_upgrade_and_its_restore_point_are_not_a_restore(office):
    with office.copies.on(office.hub):
        point = upgrade.make_restore_point(version.APP_VERSION, version.schema_state())
        upgrade.restore(point)  # a failed upgrade put back: the server is stopped meanwhile, nothing was lost
        assert restored.restores() == []
    assert office.sync()["status"] == "synced"
    office.task(office.hub, "After the upgrade")
    assert office.sync()["status"] == "synced" and "After the upgrade" in office.titles(office.desk)


def test_a_restore_that_lost_nothing_this_desktop_had_seen_goes_on(office):
    office.restore(office.backup())
    office.task(office.net.hub, "New on the restored server")
    assert office.sync()["status"] == "synced"
    assert "New on the restored server" in office.titles(office.desk)
    with office.copies.on(office.net.hub):
        assert office.peer().hub_restore_id == restored.restores()[-1]["id"]


def test_pairing_again_and_first_pairing_after_a_restore_are_quiet(office):
    office.pair()  # a new code for the same desktop
    assert office.sync()["status"] == "synced"
    office.disconnect()
    office.pair()
    assert office.sync()["status"] == "synced"
    office.restore(office.backup())
    second = office.copies.create("b")
    with office.copies.on(second):
        second.user = get_user_model().objects.create_superuser("rs-owner", password="a-long-test-password")
    office.desk = second
    office.pair()
    assert office.sync()["status"] == "synced" and "Before the backup" in office.titles(second)


@pytest.mark.parametrize("tells_position", [True, False])
def test_an_older_server_gives_no_false_alarm_and_is_still_noticed_when_behind(office, tells_position):
    office.net = OlderServer(office.copies, office.hub)
    office.net.cursor = tells_position
    old = office.backup()
    office.task(office.hub, "Later")
    assert office.sync()["status"] == "synced"
    assert office.peer().hub_restore_id in (None, "")
    office.net = CopyTransport(office.copies, office.hub)  # the server is updated
    assert office.sync()["status"] == "synced"
    office.net = OlderServer(office.copies, old)
    office.net.cursor = tells_position
    assert office.sync()["status"] == (RESTORED if tells_position else "synced")


def test_a_desktop_updated_after_the_restore_still_notices_it(office):
    old = office.backup()
    office.task(office.hub, "Lost with the server")
    assert office.sync()["status"] == "synced"
    with office.copies.on(office.desk):  # as an older version left it
        SyncPeer.objects.update(hub_restore_id=None, hub_position=0)
    office.restore(old)
    for n in range(8):
        office.task(old, f"New {n}")
    assert office.sync()["status"] == RESTORED


# --------------------------------------------------------------------------- the way out


def _lose_work(office):
    """After the backup: a case and a task made on the server, own work on them, an edit and a deletion each."""
    kept, gone = office.task(office.hub, "Edited later"), office.task(office.desk, "Deleted later")
    assert office.sync()["status"] == "synced"
    old = office.backup()
    with office.copies.on(office.hub):
        lost = Proceeding.objects.create(code="LOST", court_file_number="F-L", court="Test court", title="Lost case")
        Task.objects.create(proceeding=lost, title="Server task on the lost case", created_by=office.hub.user)
        Task.objects.filter(pk=kept).update(title="Edited after the backup")
    assert office.sync()["status"] == "synced"
    with office.copies.on(office.desk):
        Task.objects.create(proceeding=Proceeding.objects.get(code="LOST"), title="Desktop task on the lost case",
                            created_by=office.desk.user)
        Task.objects.get(pk=gone).delete()
    assert office.sync()["status"] == "synced"
    return old


@pytest.mark.parametrize("note", [True, False])
@pytest.mark.parametrize("paired_again", [True, False])
def test_compare_and_continue_brings_both_sides_in_step(office, note, paired_again):
    old = _lose_work(office)
    office.restore(old, note=note)
    office.task(old, "New on the restored server")
    if paired_again:  # what a person might try first: it must not hide the restore
        office.disconnect()
        office.pair()
    assert office.sync()["status"] == RESTORED
    office.rejoin()
    result = office.sync()
    assert result["status"] == "synced", result
    server, desk = office.titles(old), office.titles(office.desk)
    assert {"Server task on the lost case", "Desktop task on the lost case", "New on the restored server"} <= server
    assert "Deleted later" in server  # a deletion sent before the restore is not repeated
    assert server == desk
    with office.copies.on(old):
        pending = SyncConflict.objects.filter(status="pending", table_name="tasks_task").count()
        assert Task.objects.filter(title="Edited after the backup").exists() or pending == 1  # back, or asked about
        if note and not paired_again:
            assert SyncConflict.objects.count() == 0  # known where the histories part: nothing to ask
    peer = office.peer()
    assert peer.rejoin_base is None and peer.last_cursor > 0
    office.task(old, "Ordinary again")
    assert office.sync()["status"] == "synced" and "Ordinary again" in office.titles(office.desk)


def test_an_edit_made_on_the_restored_server_is_asked_about_not_overwritten(office):
    shared = office.task(office.hub, "Original")
    assert office.sync()["status"] == "synced"
    old = office.backup()
    with office.copies.on(office.desk):
        Task.objects.filter(title="Original").update(title="Desktop edit, lost with the server")
    assert office.sync()["status"] == "synced"
    office.restore(old)
    with office.copies.on(old):
        Task.objects.filter(pk=shared).update(title="Edited on the restored server")
    assert office.sync()["status"] == RESTORED
    office.rejoin()
    result = office.sync()
    assert result["status"] == "synced" and len(result["conflicts"]) == 1
    with office.copies.on(old):
        assert Task.objects.get(pk=shared).title == "Edited on the restored server"
        assert SyncConflict.objects.get().desktop_fields["title"] == "Desktop edit, lost with the server"


def test_numbers_reserved_before_the_restore_are_not_used_again(office):
    old = office.backup()
    office.task(office.hub, "Lost")
    assert office.sync()["status"] == "synced"
    with office.copies.on(office.desk):
        before = LabelBlock.objects.get(series=labels.EVIDENCE, exhausted_at=None).pk
    office.restore(old)
    office.sync()
    office.rejoin()
    assert office.sync()["status"] == "synced"
    with office.copies.on(office.desk):
        assert LabelBlock.objects.get(pk=before).exhausted_at is not None
        assert LabelBlock.objects.filter(series=labels.EVIDENCE, exhausted_at=None).exclude(pk=before).exists()


def test_a_case_the_server_now_holds_back_does_not_block_the_way_out(office):
    with office.copies.on(office.hub):
        held = Proceeding.objects.create(code="HELD", court_file_number="F-H", court="Test court", title="Held")
        Task.objects.create(proceeding=held, title="Held back", created_by=office.hub.user)
        held_uuid = uuid_for(held)
    assert office.sync()["status"] == "synced"
    old = office.backup()
    office.task(office.hub, "Lost")
    assert office.sync()["status"] == "synced"
    office.restore(old)
    with office.copies.on(old):
        SyncCasePolicy.objects.create(proceeding_uuid=held_uuid, keep_local_only=True)
    assert office.sync()["status"] == RESTORED
    office.rejoin()
    result = office.sync()
    assert result["status"] == "synced" and result["not_returned"] >= 1, result
    assert office.sync()["status"] == "synced" and "Lost" in office.titles(old)


def test_a_record_that_was_deleted_and_brought_back_is_not_deleted_when_everything_is_read_again(office):
    with office.copies.on(office.hub):
        task = Task.objects.get(title="Before the backup")
        uid = uuid_for(task)
        SyncChange.objects.create(table_name="tasks_task", row_pk=str(task.pk), row_uuid=uid, op="D")  # an old delete
        first = SyncChange.objects.order_by("-seq").first().seq - 1
        batch = serializer.export_changes(SyncDevice.objects.get(), since=first, limit=1)
        assert batch["changes"] == [] and batch["next_cursor"] == first + 1


def test_a_failed_start_changes_nothing(office):
    old = office.backup()
    office.task(office.hub, "Lost")
    assert office.sync()["status"] == "synced"
    office.restore(old)
    assert office.sync()["status"] == RESTORED
    office.net.request_json = lambda *a, **k: (500, {"detail": "Synthetic failure"})
    with pytest.raises(client.SyncError, match="Synthetic failure"):
        office.rejoin()
    assert office.peer().rejoin_base is None and office.peer().last_cursor > 0


# --------------------------------------------------------------------------- the note itself


def test_the_note_survives_damage_and_an_old_backup_without_sync(office):
    from django.db import connection

    with office.copies.on(office.backup()), connection.cursor() as cur:
        cur.execute("COMMENT ON TABLE sync_replica IS 'not json'")
        assert restored.restores() == []
        restored.mark_restored()
        restored.mark_restored()
        notes = restored.restores()
        assert len(notes) == 2 and len({n["id"] for n in notes}) == 2 and notes[0]["position"] > 0
        cur.execute("ALTER TABLE sync_replica RENAME TO sync_replica_gone")
        restored.mark_restored()
        assert restored.restores() == []
