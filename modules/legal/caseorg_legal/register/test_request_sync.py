"""Who asked, and "not a request", between two copies when only one of them knows them. Made up."""

from __future__ import annotations

from datetime import date
from uuid import uuid4

import pytest
from django.contrib.auth import get_user_model

from caseorg_core.cases.models import Proceeding
from caseorg_core.platform import version
from caseorg_core.sync import applier, client as sync_client, hooks, rows, serializer
from caseorg_core.sync.identity import uuid_for
from caseorg_core.sync.models import SyncDevice, SyncPeer
from caseorg_core.sync.s3_testing import HubTransport, ReplayTransport
from caseorg_core.sync.test_sync_s3 import V1
from caseorg_legal.register.models import CorrespondenceEntry, CorrespondenceRequest, CorrespondenceRequestActivity
from caseorg_legal.register.request_access import CAPABILITY

pytestmark = pytest.mark.django_db
URL = "https://hub.example/api/sync/v1"
HELLO = f"POST {V1}/hello"


@pytest.fixture
def user():
    return get_user_model().objects.create_superuser("sync-owner", password="a-long-test-password")


@pytest.fixture
def letter(user):
    case = Proceeding.objects.create(code="RQ1", court_file_number="F-RQ1", court="Test court", title="RQ1")
    return CorrespondenceEntry.objects.create(proceeding=case, subject="Letter", correspondence_date=date(2026, 3, 1), created_by=user)


def _request(letter, **more) -> CorrespondenceRequest:
    return CorrespondenceRequest.objects.create(origin=letter, subject="Send the drawings", responsible_party="Alice Sample",
                                                asked_on=date(2026, 3, 2), created_by=letter.created_by, **more)


def _activity(request, kind) -> CorrespondenceRequestActivity:
    return CorrespondenceRequestActivity.objects.create(origin=request.origin, request=request, kind=kind, created_by=request.created_by)


def _older() -> list[str]:
    return [c for c in hooks.capabilities() if c != CAPABILITY]


def _change(row, drop=()) -> dict:
    fields = {k: v for k, v in rows.encode_row(row, rows.UuidCache()).items() if k not in drop}
    return {"seq": 1, "op": "U", "table": row._meta.db_table, "model": row._meta.label, "uuid": str(uuid_for(row)), "fields": fields}


def test_only_who_asked_and_not_a_request_need_the_update(letter):
    plain = _request(letter)
    changes = [(plain, False), (_request(letter, asked_by="them"), True), (_activity(plain, "close"), False),
               (_activity(plain, "not_request"), True)]
    for row, needed in changes:
        change = _change(row)
        assert hooks.supports_batch([change], set(_older())) is not needed
        assert hooks.supports_batch([change], set(hooks.capabilities()))
        assert hooks.supports_batch([{**change, "op": "D", "fields": None}], set(_older()))


@pytest.mark.parametrize("make", [
    lambda letter: _request(letter, asked_by="you"),
    lambda letter: _activity(CorrespondenceRequest.objects.get(), "not_request"),
])
def test_the_server_holds_it_back_from_an_older_desktop(user, letter, make):
    start = serializer.latest_cursor()
    _request(letter)
    _device, token = SyncDevice.mint("Older laptop", uuid4(), user)
    hub = HubTransport()
    status, facts = hub.request_json("POST", URL + "/hello", token=token, body={"sync_protocol": version.SYNC_PROTOCOL})
    assert status == 200 and CAPABILITY in facts["sync_capabilities"]
    older, newer = ",".join(_older()), ",".join(hooks.capabilities())
    status, _ = hub.request_json("GET", f"{URL}/changes?since={start}&capabilities={older}", token=token)
    assert status == 200  # a request as before still travels

    since = serializer.latest_cursor()
    row = make(letter)
    status, refusal = hub.request_json("GET", f"{URL}/changes?since={since}&capabilities={older}", token=token)
    assert status == 409 and refusal["code"] == "update_desktop" and "changes" not in refusal
    status, batch = hub.request_json("GET", f"{URL}/changes?since={since}&capabilities={newer}", token=token)
    assert status == 200 and [c["uuid"] for c in batch["changes"] if c["model"] == row._meta.label] == [str(uuid_for(row))]


def test_a_desktop_does_not_push_it_to_an_older_server(user, letter):
    since = serializer.latest_cursor()
    _request(letter, asked_by="them")
    peer = SyncPeer.objects.create(pk=1, server_url="https://hub.example", hub_replica_uuid=uuid4(),
                                   device_token="synthetic-only", last_pushed_cursor=since)
    hello = {"ok": True, "replica_uuid": str(peer.hub_replica_uuid), "sync_capabilities": _older()}
    transport = ReplayTransport({HELLO: (200, hello)})
    result = sync_client.push_once(user=user, transport=transport)
    peer.refresh_from_db()
    assert result["status"] == peer.status == SyncPeer.Status.PAUSED_UPDATE_SERVER
    assert peer.last_pushed_cursor == since and transport.calls == [HELLO]

    hello["sync_capabilities"] = hooks.capabilities()
    transport.routes[f"POST {V1}/push"] = (200, {"applied": 1})
    result = sync_client.push_once(user=user, transport=transport)
    peer.refresh_from_db()
    assert result["status"] == peer.status == SyncPeer.Status.SYNCED and peer.last_pushed_cursor > since


def test_a_change_from_an_older_copy_leaves_who_asked_alone(user, letter):
    row = _request(letter, asked_by="them")
    change = _change(row, drop=("asked_by",))
    change["fields"]["status"] = "partial"
    assert not applier.apply_batch([change], default_user=user)["errors"]
    row.refresh_from_db()
    assert (row.status, row.asked_by) == ("partial", "them")


def test_a_new_request_from_an_older_copy_says_nothing_about_who_asked(user, letter):
    row = _request(letter)
    change = {**_change(row, drop=("asked_by",)), "uuid": str(uuid4())}
    assert not applier.apply_batch([change], default_user=user)["errors"]
    assert CorrespondenceRequest.objects.exclude(pk=row.pk).get().asked_by == ""
