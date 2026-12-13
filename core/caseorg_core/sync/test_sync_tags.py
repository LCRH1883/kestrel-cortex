"""The same tag, or the same tag on the same item, made on two copies while apart becomes one row. Synthetic data only.

A desktop adopts the hub's row when it pulls. The hub never takes a desktop's id for these rows: other desktops may
already hold the hub's id, and a tag's name can change, so re-keying could split one tag in two.
"""

import uuid

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents.models import EvidenceItem
from caseorg_core.review.models import ItemTag, Restriction, Tag
from caseorg_core.sync import applier, push, rows, serializer
from caseorg_core.sync.identity import uuid_for
from caseorg_core.sync.models import SyncChange
from caseorg_core.sync.s3_testing import HubTransport

pytestmark = pytest.mark.django_db

HUB_URL = "https://hub.example"
V1 = "/api/sync/v1"


@pytest.fixture
def user():
    return get_user_model().objects.create_superuser("sync-owner", password="a-long-test-password")


@pytest.fixture
def token(user):
    api = APIClient()
    api.force_authenticate(user)
    code = api.post("/api/settings/sync/pairing-codes", {"device_name": "Laptop"}, format="json").json()["code"]
    status, body = HubTransport().request_json("POST", f"{HUB_URL}{V1}/pair", body={
        "pairing_code": code, "replica_uuid": str(uuid.uuid4()), "device_name": "Laptop"})
    assert status == 201, body
    return body["device_token"]


def _push(token, changes) -> dict:
    status, body = HubTransport().request_json("POST", f"{HUB_URL}{V1}/push", token=token, body={
        "last_pulled_cursor": serializer.latest_cursor(), "changes": changes})
    assert status == 200, body
    return body


def _incoming(obj, **key_changes) -> dict:
    """``obj`` as another copy would send it: same values and natural key, that copy's own uuid."""
    change = {"seq": 1, "table": obj._meta.db_table, "model": obj._meta.label, "op": "U", "uuid": str(uuid.uuid4()),
              "fields": rows.encode_row(obj, rows.UuidCache())}
    key = rows.natural_key(obj, rows.UuidCache())
    assert key, f"{obj._meta.label} needs a natural key"
    change["natural_key"] = {**key, **key_changes}
    return change


def test_the_same_tag_made_on_two_copies_becomes_one(user):
    local = Tag.objects.create(name="Invoices")
    incoming = _incoming(local)
    summary = applier.apply_batch([incoming], default_user=user)
    assert summary["applied"] == 1 and not summary.get("errors"), summary
    assert Tag.objects.count() == 1
    assert str(uuid_for(local)) == incoming["uuid"]


def test_the_same_tag_on_the_same_item_made_on_two_copies_becomes_one(user):
    item = EvidenceItem.objects.create(label="EV-0901", title="Synthetic receipt", created_by=user)
    tag = Tag.objects.create(name="Receipts")
    everywhere = ItemTag.objects.create(item=item, tag=tag, proceeding=None, added_by=user)
    case = Proceeding.objects.create(code="TG1", court_file_number="F-TG1", court="Test court", title="Tags")
    in_case = ItemTag.objects.create(item=item, tag=tag, proceeding=case, added_by=user)
    for local in (everywhere, in_case):
        incoming = _incoming(local)
        summary = applier.apply_batch([incoming], default_user=user)
        assert summary["applied"] == 1 and not summary.get("errors"), summary
        assert str(uuid_for(local)) == incoming["uuid"]
    assert ItemTag.objects.count() == 2


def test_a_tag_for_one_case_never_adopts_the_tag_for_everywhere(user):
    item = EvidenceItem.objects.create(label="EV-0902", title="Synthetic note", created_by=user)
    tag = Tag.objects.create(name="Notes")
    everywhere = ItemTag.objects.create(item=item, tag=tag, proceeding=None, added_by=user)
    case = Proceeding.objects.create(code="TG2", court_file_number="F-TG2", court="Test court", title="Tags")
    incoming = _incoming(everywhere, proceeding_uuid=str(uuid_for(case)))
    incoming["fields"] = {**incoming["fields"], "proceeding": str(uuid_for(case))}
    applier.apply_batch([incoming], default_user=user)
    assert ItemTag.objects.filter(proceeding=None).count() == 1
    assert str(uuid_for(everywhere)) != incoming["uuid"]


def test_the_hub_refuses_a_twin_tag_and_keeps_its_own_id(user, token):
    hub_tag = Tag.objects.create(name="Invoices")
    hub_uuid = str(uuid_for(hub_tag))
    body = _push(token, [_incoming(hub_tag)])
    assert body["applied"] == 0 and [e["detail"] for e in body["errors"]] == [
        "The server already has a tag with this name. This computer takes the server's copy when it receives "
        "changes; the next sync finishes."], body
    assert Tag.objects.count() == 1 and str(uuid_for(hub_tag)) == hub_uuid


def test_a_rename_from_another_desktop_still_reaches_the_one_tag(user, token):
    """Another desktop holds the hub's id. After a twin push, its rename must find the same tag, not a new one."""
    hub_tag = Tag.objects.create(name="Invoices")
    _push(token, [_incoming(hub_tag)])
    renamed = {"seq": 2, "table": hub_tag._meta.db_table, "model": hub_tag._meta.label, "op": "U",
               "uuid": str(uuid_for(hub_tag)), "fields": {**rows.encode_row(hub_tag, rows.UuidCache()), "name": "Bills"},
               "natural_key": {"name": "Bills"}}
    body = _push(token, [renamed])
    assert body["applied"] == 1 and body["errors"] == [], body
    assert list(Tag.objects.values_list("name", flat=True)) == ["Bills"]


def test_the_hub_refuses_a_twin_item_tag_and_takes_a_new_one(user, token):
    item = EvidenceItem.objects.create(label="EV-0903", title="Synthetic letter", created_by=user)
    other = EvidenceItem.objects.create(label="EV-0904", title="Synthetic reply", created_by=user)
    tag = Tag.objects.create(name="Letters")
    on_item = ItemTag.objects.create(item=item, tag=tag, proceeding=None, added_by=user)
    hub_uuid = str(uuid_for(on_item))
    twin = _incoming(on_item)
    fresh = _incoming(on_item)
    fresh["fields"] = {**fresh["fields"], "item": str(uuid_for(other))}
    fresh["natural_key"] = {**fresh["natural_key"], "item_uuid": str(uuid_for(other))}
    body = _push(token, [twin, fresh])
    assert body["applied"] == 1 and len(body["errors"]) == 1, body
    assert body["errors"][0]["uuid"] == twin["uuid"] and "this tag on this item" in body["errors"][0]["detail"]
    assert str(uuid_for(on_item)) == hub_uuid
    assert str(uuid_for(ItemTag.objects.get(item=other))) == fresh["uuid"]


def test_a_refused_twin_records_nothing_another_device_could_take_for_an_edit(user, token):
    """A change recorded for the hub's tag would look like an edit to every device that already holds it."""
    hub_tag = Tag.objects.create(name="Exhibits")
    cursor = serializer.latest_cursor()
    body = _push(token, [_incoming(hub_tag)])
    assert body["applied"] == 0 and len(body["errors"]) == 1, body
    assert not SyncChange.objects.filter(table_name=hub_tag._meta.db_table, seq__gt=cursor).exists()


def test_a_twin_of_a_held_back_item_tag_gets_the_same_answer_as_any_held_back_row(user, token):
    item = EvidenceItem.objects.create(label="EV-0905", title="Synthetic sealed note", created_by=user)
    tag = Tag.objects.create(name="Sealed notes")
    on_item = ItemTag.objects.create(item=item, tag=tag, proceeding=None, added_by=user)
    Restriction.objects.create(item=item, category=Restriction.Category.SEALED, created_by=user)
    body = _push(token, [_incoming(on_item)])
    assert body["applied"] == 0 and [e["detail"] for e in body["errors"]] == [push.HELD_BACK], body
