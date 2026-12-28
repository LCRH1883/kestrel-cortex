"""Saved chronology views: survive a restart and sync, stay out of the evidence list. Synthetic data only.

One test database plays the hub (the real push and export endpoints) and, through ``applier.apply_batch``, the
desktop's receiving side, as in ``sync/test_sync_saved_views.py``.
"""

import uuid

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents.models import SavedEvidenceView
from caseorg_core.sync import applier, hooks, rows, serializer
from caseorg_core.sync.identity import suppress_change_capture, uuid_for
from caseorg_core.sync.models import SyncDevice
from caseorg_core.sync.s3_testing import HubTransport

from .apps import GRID_CAPABILITY, needs_grid

pytestmark = pytest.mark.django_db

HUB_URL = "https://hub.example"
V1 = "/api/sync/v1"
TABLE = SavedEvidenceView._meta.db_table
VIEWS = "/api/proceedings/SV2/views/events"
DEFINITION = {
    "filters": [{"field": "issue", "op": "any", "values": ["A2"]}, {"field": "tag", "op": "none", "values": ["old"]}],
    "columns": ["date", "event", "people", "tags"], "widths": {"event": 420}, "pinned": ["date"],
    "sort": "-date", "density": "compact", "starred": True,
}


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
    return Proceeding.objects.create(code="SV2", court_file_number="F-SV2", court="Test court", title="Views")


def _change(obj) -> dict:
    out = {"seq": 1, "op": "U", "table": TABLE, "model": SavedEvidenceView._meta.label, "uuid": str(uuid_for(obj)),
           "fields": rows.encode_row(obj, rows.UuidCache())}
    key = rows.natural_key(obj, rows.UuidCache())
    if key:
        out["natural_key"] = key
    return out


def _save(staff, name="Late delivery", definition=DEFINITION):
    resp = staff.post(VIEWS, {"name": name, "definition": definition, "client_key": "late-delivery-1"}, format="json")
    assert resp.status_code in (200, 201), resp.content
    return resp.json()


def test_a_view_survives_a_restart(staff, case):
    made = _save(staff)
    assert made["definition"]["surface"] == "events" and made["starred"] is True
    # A restart: a new session reads the view back from the database, exactly as saved.
    fresh = APIClient()
    fresh.force_authenticate(staff.user)
    listed = fresh.get(VIEWS).json()
    assert [v["name"] for v in listed] == ["Late delivery"]
    assert listed[0]["definition"] == {"surface": "events", **DEFINITION}
    # A retry of the same save returns the same view; the evidence list never shows it.
    assert _save(staff)["id"] == made["id"]
    assert fresh.get("/api/proceedings/SV2/evidence-views").json() == []


def test_save_view_changes_save_as_new_and_one_starred_view(staff, case):
    first = _save(staff)
    second = staff.post(VIEWS, {"name": "All events", "definition": {"starred": True}}, format="json").json()
    listed = {v["name"]: v for v in staff.get(VIEWS).json()}
    assert listed["All events"]["starred"] and not listed["Late delivery"]["starred"]
    changed = staff.patch(f"{VIEWS}/{first['id']}", {"revision": listed["Late delivery"]["revision"],
                                                     "definition": {**DEFINITION, "starred": False,
                                                                    "density": "comfortable"}}, format="json")
    assert changed.status_code == 200, changed.content
    assert "density" not in changed.json()["definition"]
    stale = staff.patch(f"{VIEWS}/{first['id']}", {"revision": 1, "name": "Renamed"}, format="json")
    assert stale.status_code == 409
    same = staff.post(VIEWS, {"name": "Copy", "definition": {"starred": False}}, format="json")
    assert same.status_code == 409  # the same settings as "All events"
    assert staff.delete(f"{VIEWS}/{second['id']}").status_code == 204
    assert [v["name"] for v in staff.get(VIEWS).json()] == ["Late delivery"]
    bad = staff.post(VIEWS, {"name": "Bad", "definition": {"columns": ["secret"]}}, format="json")
    assert bad.status_code == 400
    assert staff.get("/api/proceedings/SV2/views/nothing").status_code == 404


def test_a_view_syncs_to_the_owner_s_desktop_and_back(staff, token, case):
    made = _save(staff)
    row = SavedEvidenceView.objects.get(pk=made["id"])
    device = SyncDevice.objects.get()
    pulled = [c for c in serializer.export_changes(device, since=0, limit=500)["changes"] if c["table"] == TABLE]
    assert [c["uuid"] for c in pulled] == [str(uuid_for(row))]
    assert pulled[0]["fields"]["definition"]["surface"] == "events"
    # An older desktop without surfaced views is not sent them; an updated one is.
    assert not hooks.supports_batch(pulled, {"evidence-views-v1"})
    assert hooks.supports_batch(pulled, {"evidence-views-v1", "saved-views-surface-v1"})

    # The desktop receives it: the row arrives with its settings and reads back as the same view.
    change = pulled[0]
    with suppress_change_capture():
        SavedEvidenceView.objects.all().delete()
    summary = applier.apply_batch([change], default_user=staff.user)
    assert summary["applied"] == 1, summary
    listed = staff.get(VIEWS).json()
    assert [(v["name"], v["definition"]) for v in listed] == [("Late delivery", {"surface": "events", **DEFINITION})]

    # An edit made on the desktop is pushed back to the hub.
    view = SavedEvidenceView.objects.get()
    view.name, view.revision = "Late delivery (desktop)", view.revision + 1
    status, body = HubTransport().request_json("POST", f"{HUB_URL}{V1}/push", token=token, body={
        "last_pulled_cursor": serializer.latest_cursor(), "changes": [_change(view)]})
    assert status == 200 and body["applied"] == 1, body
    assert [v["name"] for v in staff.get(VIEWS).json()] == ["Late delivery (desktop)"]


def test_grid_changes_need_an_updated_receiver(staff, case):
    assert needs_grid({"model": "chronology.EventTag", "fields": {}})
    assert needs_grid({"model": "chronology.Event", "fields": {"archived_at": "2026-12-20T10:00:00+00:00"}})
    assert needs_grid({"model": "chronology.Event", "fields": {"date_qualifier": "about"}})
    assert not needs_grid({"model": "chronology.Event", "fields": {"date_qualifier": "on", "notes": ""}})
    change = {"model": "chronology.EventTag", "fields": {}}
    assert not hooks.supports_batch([change], set()) and hooks.supports_batch([change], {GRID_CAPABILITY})
