"""Saved evidence views in sync: personal, deleted stays deleted, the same view never doubles. Synthetic data only.

One test database plays the hub (the real push and export endpoints) and, through ``applier.apply_batch``, the
desktop's receiving side, as in ``test_sync_s4.py``.
"""

import uuid

import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone
from rest_framework.test import APIClient

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import saved_views
from caseorg_core.documents.models import SavedEvidenceView
from caseorg_core.sync import applier, conflicts, hooks, push, rows, serializer
from caseorg_core.sync.identity import current_replica, suppress_change_capture, uuid_for
from caseorg_core.sync.models import SyncCasePolicy, SyncChange, SyncConflict, SyncDevice, SyncIdentity
from caseorg_core.sync.s3_testing import HubTransport

pytestmark = pytest.mark.django_db

HUB_URL = "https://hub.example"
V1 = "/api/sync/v1"
TABLE = SavedEvidenceView._meta.db_table


@pytest.fixture
def staff():
    user = get_user_model().objects.create_superuser("sync-owner", password="a-long-test-password")
    api = APIClient()
    api.force_authenticate(user)
    api.user = user
    return api


@pytest.fixture
def token(staff):
    code = staff.post("/api/settings/sync/pairing-codes", {"device_name": "Laptop"}, format="json").json()["code"]
    status, body = HubTransport().request_json("POST", f"{HUB_URL}{V1}/pair", body={
        "pairing_code": code, "replica_uuid": str(uuid.uuid4()), "device_name": "Laptop"})
    assert status == 201, body
    return body["device_token"]


@pytest.fixture
def case():
    return Proceeding.objects.create(code="SV1", court_file_number="F-SV1", court="Test court", title="Views")


def _device():
    return SyncDevice.objects.get()


def _view(user, case, name="Letters", **definition):
    view, _ = saved_views.create_view(user, case, name=name, definition={"side": "all", **definition})
    return view


def _change(obj, op="U", **fields) -> dict:
    model = type(obj)
    out = {"seq": 1, "op": op, "table": model._meta.db_table, "model": model._meta.label, "uuid": str(uuid_for(obj))}
    if op != "D":
        out["fields"] = {**rows.encode_row(obj, rows.UuidCache()), **fields}
        key = rows.natural_key(obj, rows.UuidCache())
        if key:
            out["natural_key"] = key
    return out


def _push(token, changes, cursor=None):
    cursor = serializer.latest_cursor() if cursor is None else cursor
    status, body = HubTransport().request_json("POST", f"{HUB_URL}{V1}/push", token=token,
                                               body={"last_pulled_cursor": cursor, "changes": changes})
    assert status == 200, body
    return body


def _pulled(device, since=0) -> list[dict]:
    return [c for c in serializer.export_changes(device, since=since, limit=500)["changes"] if c["table"] == TABLE]


def test_only_the_owner_s_devices_receive_a_view(staff, token, case):
    mine = _view(staff.user, case, "Mine", q="letter")
    colleague = get_user_model().objects.create_user("colleague", password="a-long-test-password")
    theirs = _view(colleague, case, "Theirs", q="invoice")
    sent = {c["uuid"] for c in _pulled(_device())}
    assert str(uuid_for(mine)) in sent and str(uuid_for(theirs)) not in sent
    # A desktop's own push sends every view it holds; the hub decides whose they are.
    local = serializer.export_local_changes(staff.user, since=0, limit=500)["changes"]
    assert {str(uuid_for(mine)), str(uuid_for(theirs))} <= {c["uuid"] for c in local}


def test_a_pushed_view_belongs_to_the_paired_user(staff, token, case):
    other = get_user_model().objects.create_user("desktop-admin", password="a-long-test-password")
    view = _view(other, case, "From the desktop", kind="pdf")
    change = _change(view)
    view_uuid = change["uuid"]
    with suppress_change_capture():
        SavedEvidenceView.objects.all().delete()  # the hub has never seen it
    SyncChange.objects.filter(table_name=TABLE).delete()
    SyncIdentity.objects.filter(table_name=TABLE).delete()
    body = _push(token, [change])
    assert body["applied"] == 1, body
    row = SavedEvidenceView.objects.get()
    assert row.owner == staff.user and str(uuid_for(row)) == view_uuid
    # Another person's view on the hub cannot be changed from the desktop.
    colleague = get_user_model().objects.create_user("colleague", password="a-long-test-password")
    theirs = _view(colleague, case, "Theirs", q="x")
    body = _push(token, [_change(theirs, name="Taken over")])
    assert body["applied"] == 0 and body["errors"], body
    theirs.refresh_from_db()
    assert theirs.name == "Theirs" and theirs.owner == colleague


def test_a_deletion_wins_over_a_concurrent_edit_without_a_conflict(staff, token, case):
    view = _view(staff.user, case)
    cursor = serializer.latest_cursor()
    saved_views.update_view(staff.user, case, view.pk, revision=1, name="Renamed on the server")
    deleted = _change(view, deleted_at=timezone.now().isoformat(), revision=2)
    body = _push(token, [deleted], cursor)
    assert body["applied"] == 1 and body["conflicts"] == [], body
    view.refresh_from_db()
    assert view.deleted_at is not None
    assert not SyncConflict.objects.exists()


def test_an_edit_of_a_deleted_view_never_brings_it_back(staff, token, case):
    view = _view(staff.user, case)
    edit = _change(view, name="Edited offline", revision=2)
    cursor = serializer.latest_cursor()
    saved_views.delete_view(staff.user, case, view.pk)
    body = _push(token, [edit], cursor)
    assert body["applied"] == 0 and body["conflicts"] == [] and body["errors"] == [], body
    view.refresh_from_db()
    assert view.deleted_at is not None and view.name == "Letters"
    assert saved_views.payloads(staff.user, case) == []
    # The desktop that edited it receives the deletion.
    assert [c["fields"]["deleted_at"] is not None for c in _pulled(_device(), cursor)] == [True]


def test_two_edits_of_one_view_become_a_conflict_that_keeps_the_owner(staff, token, case):
    view = _view(staff.user, case)
    cursor = serializer.latest_cursor()
    saved_views.update_view(staff.user, case, view.pk, revision=1, name="Server name")
    body = _push(token, [_change(view, name="Desktop name", revision=2)], cursor)
    assert len(body["conflicts"]) == 1, body
    view.refresh_from_db()
    assert view.name == "Server name"
    conflict = SyncConflict.objects.get()
    conflicts.resolve(conflict.pk, SyncConflict.Status.APPLY_DESKTOP, staff.user)
    view.refresh_from_db()
    assert view.name == "Desktop name" and view.owner == staff.user and view.deleted_at is None


def test_using_the_desktop_version_never_clears_a_deletion(staff, token, case):
    view = _view(staff.user, case)
    cursor = serializer.latest_cursor()
    saved_views.update_view(staff.user, case, view.pk, revision=1, name="Server name")
    _push(token, [_change(view, name="Desktop name", revision=2)], cursor)
    saved_views.delete_view(staff.user, case, view.pk)
    conflict = SyncConflict.objects.get()
    with pytest.raises(conflicts.Changed):  # the person has not seen the deletion yet
        conflicts.resolve(conflict.pk, SyncConflict.Status.APPLY_DESKTOP, staff.user)
    shown = conflicts.describe(conflict, staff.user)["shown_token"]
    conflicts.resolve(conflict.pk, SyncConflict.Status.APPLY_DESKTOP, staff.user, shown_token=shown)
    view.refresh_from_db()
    assert view.deleted_at is not None


def test_a_pulled_edit_never_restores_a_view_deleted_on_the_desktop(staff, case):
    view = _view(staff.user, case)
    stale = _change(view, name="Renamed on the server", revision=2)
    saved_views.delete_view(staff.user, case, view.pk)  # deleted here; the deletion is waiting to be pushed
    summary = applier.apply_batch([stale], default_user=staff.user)
    assert summary["errors"] == [] and summary["integrity_alarms"] == []
    view.refresh_from_db()
    assert view.deleted_at is not None
    assert saved_views.payloads(staff.user, case) == []


def _twin(hub_view, **fields) -> dict:
    """The same view as a desktop saved it on its own: its own sync id, creation time and local account name."""
    twin = {**_change(hub_view, **fields), "uuid": str(uuid.uuid4())}
    twin["fields"] = {**twin["fields"], "owner": {"username": "desktop-admin"}, "created_at": "2026-01-02T03:04:05+00:00"}
    twin["natural_key"] = {**twin["natural_key"], "owner_user": "desktop-admin"}
    return twin


def test_the_same_view_saved_on_two_copies_becomes_one(staff, token, case):
    cursor = serializer.latest_cursor()  # the desktop's last pull, before the hub saved its copy
    hub_view = _view(staff.user, case, "Invoices", q="invoice")
    hub_uuid = str(uuid_for(hub_view))
    body = _push(token, [_twin(hub_view)], cursor)
    assert body["applied"] == 1 and body["errors"] == [] and body["conflicts"] == [], body
    assert SavedEvidenceView.objects.count() == 1
    assert str(uuid_for(hub_view)) == hub_uuid  # the hub never takes a desktop's id: other desktops may hold its own
    # The desktop receives the hub's row on this sync's pull and adopts its own copy there (next test).
    assert [c["uuid"] for c in _pulled(_device(), cursor)] == [hub_uuid]


def test_a_view_deleted_on_the_desktop_before_its_first_sync_stays_deleted(staff, token, case):
    cursor = serializer.latest_cursor()
    hub_view = _view(staff.user, case, "Receipts", q="receipt")
    hub_uuid = str(uuid_for(hub_view))
    body = _push(token, [_twin(hub_view, deleted_at=timezone.now().isoformat())], cursor)
    assert body["applied"] == 1 and body["errors"] == [] and body["conflicts"] == [], body
    hub_view.refresh_from_db()
    assert hub_view.deleted_at is not None and str(uuid_for(hub_view)) == hub_uuid
    assert saved_views.payloads(staff.user, case) == []


def test_a_view_changed_on_the_desktop_before_its_first_sync_is_a_conflict(staff, token, case):
    cursor = serializer.latest_cursor()
    hub_view = _view(staff.user, case, "Letters", q="letter")
    hub_uuid = str(uuid_for(hub_view))
    body = _push(token, [_twin(hub_view, name="Letters (Mac)", revision=2)], cursor)
    assert body["applied"] == 0 and [c["uuid"] for c in body["conflicts"]] == [hub_uuid], body
    hub_view.refresh_from_db()
    assert hub_view.name == "Letters"
    conflicts.resolve(SyncConflict.objects.get().pk, SyncConflict.Status.APPLY_DESKTOP, staff.user)
    hub_view.refresh_from_db()
    assert hub_view.name == "Letters (Mac)" and hub_view.owner == staff.user and str(uuid_for(hub_view)) == hub_uuid


def test_a_changed_twin_of_a_view_the_device_has_passed_is_a_conflict_not_an_overwrite(staff, token, case):
    hub_view = _view(staff.user, case, "Photos", kind="image")
    cursor = serializer.latest_cursor()  # past the view: it was held back from this device until a policy changed
    body = _push(token, [_twin(hub_view, name="Photos (Mac)", revision=2)], cursor)
    assert body["applied"] == 0 and [c["uuid"] for c in body["conflicts"]] == [str(uuid_for(hub_view))], body
    hub_view.refresh_from_db()
    assert hub_view.name == "Photos"


def test_a_twin_of_a_held_back_view_gets_the_same_answer_as_any_held_back_row(staff, token, case):
    hub_view = _view(staff.user, case, "Local only", q="local")
    SyncCasePolicy.objects.create(proceeding_uuid=uuid_for(case), keep_local_only=True)
    cursor = serializer.latest_cursor()
    body = _push(token, [_twin(hub_view, deleted_at=timezone.now().isoformat())], cursor)
    assert body["applied"] == 0 and [e["detail"] for e in body["errors"]] == [push.HELD_BACK], body
    hub_view.refresh_from_db()
    assert hub_view.deleted_at is None
    assert not SyncChange.objects.filter(table_name=TABLE, seq__gt=cursor).exists()  # nothing sent anywhere


def test_a_desktop_adopts_its_own_copy_of_a_pulled_view(staff, case):
    local = _view(staff.user, case, "Invoices", q="invoice")
    hub_uuid = str(uuid.uuid4())
    incoming = {**_change(local), "uuid": hub_uuid}
    incoming["fields"] = {**incoming["fields"], "owner": {"username": "hub-person"}}
    incoming["natural_key"] = {**incoming["natural_key"], "owner_user": "hub-person"}
    summary = applier.apply_batch([incoming], default_user=staff.user)
    assert summary["applied"] == 1, summary
    assert SavedEvidenceView.objects.count() == 1
    local.refresh_from_db()
    assert str(uuid_for(local)) == hub_uuid and local.owner == staff.user


def test_a_pushed_view_is_not_echoed_back(staff, token, case):
    view = _view(staff.user, case)
    change = _change(view, name="Pushed name", revision=2)
    before = serializer.latest_cursor()
    _push(token, [change], before)
    assert _pulled(_device(), before) == []
    other = SyncDevice.mint("Second desktop", uuid.uuid4(), staff.user)[0]
    assert [c["fields"]["name"] for c in _pulled(other, before)] == ["Pushed name"]


def test_receivers_without_saved_views_must_update_first(staff, case):
    view = _view(staff.user, case)
    change = _change(view)
    assert not hooks.supports_batch([change], set())
    assert hooks.supports_batch([change], {"evidence-views-v1"})
    assert current_replica() is not None
