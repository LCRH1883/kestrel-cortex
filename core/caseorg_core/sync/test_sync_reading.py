"""Pages seen (review.PageView) on two devices merge in sync and never become a conflict. Synthetic data only.

One test database plays the hub (the real push and export endpoints) and, through ``applier.apply_batch``, the
desktop's receiving side, as in ``test_sync_saved_views.py``.
"""

import uuid

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from caseorg_core.cases.models import Proceeding
from caseorg_core.citations.testing import make_source
from caseorg_core.review import reading
from caseorg_core.review.models import PageView
from caseorg_core.sync import applier, field_merge, rows, serializer
from caseorg_core.sync.identity import uuid_for
from caseorg_core.sync.models import SyncConflict, SyncDevice
from caseorg_core.sync.s3_testing import HubTransport

pytestmark = pytest.mark.django_db

HUB_URL = "https://hub.example"
V1 = "/api/sync/v1"
TABLE = PageView._meta.db_table
PAGES = [(f"Synthetic page {n}.", "text") for n in range(1, 7)]


@pytest.fixture
def staff():
    user = get_user_model().objects.create_superuser("sync-reader", password="a-long-test-password")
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
def version(staff):
    case = Proceeding.objects.create(code="RS1", court_file_number="F-RS1", court="Test court", title="Reading")
    _item, version, _acq = make_source(staff.user, case, "EV-RS-1", PAGES)
    return version


def _change(obj, **fields) -> dict:
    out = {"seq": 1, "op": "U", "table": TABLE, "model": "review.PageView", "uuid": str(uuid_for(obj)),
           "fields": {**rows.encode_row(obj, rows.UuidCache()), **fields}}
    key = rows.natural_key(obj, rows.UuidCache())
    if key:
        out["natural_key"] = key
    return out


def test_merge_rule_is_union_max_and_later():
    merged = field_merge.merge("review.PageView", {"pages": [1, 2, 3], "last_page": 3, "updated_at": 5},
                               {"pages": [1, 5], "last_page": 2, "updated_at": 4})
    assert merged == {"pages": [1, 2, 3, 5], "last_page": 3, "updated_at": 5}
    assert field_merge.merge("review.Tag", {"name": "a"}, {"name": "b"}) == {"name": "b"}


def test_divergent_readings_pushed_to_the_hub_merge_without_a_conflict(staff, token, version):
    reading.record(staff.user, version, [1, 2])
    view = PageView.objects.get()
    desktop = _change(view, pages=[1, 2, 5, 6], last_page=6)  # read on the desktop while apart
    cursor = serializer.latest_cursor()
    reading.record(staff.user, version, [3], last_page=3)  # read on the server meanwhile
    before_push = serializer.latest_cursor()
    status, body = HubTransport().request_json("POST", f"{HUB_URL}{V1}/push", token=token,
                                               body={"last_pulled_cursor": cursor, "changes": [desktop]})
    assert status == 200, body
    assert body["conflicts"] == [] and body["applied"] == 1, body
    assert not SyncConflict.objects.exists()
    view.refresh_from_db()
    assert view.pages == [1, 2, 3, 5, 6] and view.last_page == 6
    # The desktop lacked page 3: the merged row is queued for it too (its own push alone would be left out).
    device = SyncDevice.objects.get()
    pulled = [c for c in serializer.export_changes(device, since=before_push, limit=500)["changes"]
              if c["table"] == TABLE]
    assert pulled and pulled[-1]["fields"]["pages"] == [1, 2, 3, 5, 6]


def test_a_pulled_reading_merges_with_the_desktop_s_own(staff, version):
    reading.record(staff.user, version, [1, 4], last_page=4)
    view = PageView.objects.get()
    from_hub = _change(view, pages=[1, 2], last_page=2)
    summary = applier.apply_batch([from_hub], default_user=staff.user)
    assert summary["applied"] == 1 and not summary["errors"], summary
    view.refresh_from_db()
    assert view.pages == [1, 2, 4] and view.last_page == 4
