"""Reply dates between two copies when only one of them has the new columns."""

from __future__ import annotations

from datetime import datetime
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from django.contrib.auth import get_user_model

from caseorg_core.cases.models import Proceeding
from caseorg_core.platform import version
from caseorg_core.sync import applier, client as sync_client, hooks, rows, serializer
from caseorg_core.sync.identity import uuid_for
from caseorg_core.sync.models import SyncDevice, SyncPeer
from caseorg_core.sync.s3_testing import HubTransport, ReplayTransport
from caseorg_core.sync.test_sync_s3 import V1
from caseorg_legal.court_calendar.models import CourtDate
from caseorg_legal.court_calendar.reply import CAPABILITY, FIELDS

pytestmark = pytest.mark.django_db
URL = "https://hub.example/api/sync/v1"
HELLO = f"POST {V1}/hello"


@pytest.fixture
def user():
    return get_user_model().objects.create_superuser("sync-owner", password="a-long-test-password")


@pytest.fixture
def case():
    return Proceeding.objects.create(code="RP1", court_file_number="F-RP1", court="Test court", title="RP1")


def _date(user, case, **reply) -> CourtDate:
    return CourtDate.objects.create(
        proceeding=case, kind="deadline", title="Reply due", created_by=user,
        start_at=datetime(2027, 1, 6, tzinfo=ZoneInfo("America/Vancouver")), **reply,
    )


def _older() -> list[str]:
    """What a copy from just before reply dates says it knows."""
    return [c for c in hooks.capabilities() if c != CAPABILITY]


def _change(row, drop=()) -> dict:
    fields = {k: v for k, v in rows.encode_row(row, rows.UuidCache()).items() if k not in drop}
    return {"seq": 1, "op": "U", "table": CourtDate._meta.db_table, "model": CourtDate._meta.label,
            "uuid": str(uuid_for(row)), "fields": fields}


@pytest.mark.parametrize(("reply", "needed"), [
    ({}, False), ({"basis": "court"}, True), ({"basis_note": "Worked out by AI: two weeks"}, True),
])
def test_only_a_date_that_uses_the_new_columns_needs_the_update(user, case, reply, needed):
    change = _change(_date(user, case, **reply))
    assert hooks.supports_batch([change], set(_older())) is not needed
    assert hooks.supports_batch([change], set(hooks.capabilities()))
    assert hooks.supports_batch([{**change, "op": "D", "fields": None}], set(_older()))


def test_the_server_holds_a_reply_date_back_from_an_older_desktop(user, case):
    old_style = serializer.latest_cursor()
    _date(user, case)
    device, token = SyncDevice.mint("Older laptop", uuid4(), user)
    hub = HubTransport()
    status, facts = hub.request_json("POST", URL + "/hello", token=token, body={"sync_protocol": version.SYNC_PROTOCOL})
    assert status == 200 and CAPABILITY in facts["sync_capabilities"]
    older, newer = ",".join(_older()), ",".join(hooks.capabilities())
    status, _ = hub.request_json("GET", f"{URL}/changes?since={old_style}&capabilities={older}", token=token)
    assert status == 200  # a plain court date still travels

    since = serializer.latest_cursor()
    _date(user, case, basis="court")
    status, refusal = hub.request_json("GET", f"{URL}/changes?since={since}&capabilities={older}", token=token)
    assert status == 409 and refusal["code"] == "update_desktop" and "changes" not in refusal
    status, batch = hub.request_json("GET", f"{URL}/changes?since={since}&capabilities={newer}", token=token)
    assert status == 200
    assert [c["fields"]["basis"] for c in batch["changes"] if c["model"] == "court_calendar.CourtDate"] == ["court"]


def test_a_desktop_does_not_push_a_reply_date_to_an_older_server(user, case):
    since = serializer.latest_cursor()
    _date(user, case, basis="court")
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


def test_a_change_from_an_older_copy_leaves_the_reply_fields_alone(user, case):
    row = _date(user, case, basis="worked_out", basis_note="Rule 8-1(9)", counted_from="2026-12-16")
    change = _change(row, drop=FIELDS)
    change["fields"]["title"] = "Renamed on the older copy"
    assert not applier.apply_batch([change], default_user=user)["errors"]
    row.refresh_from_db()
    assert row.title == "Renamed on the older copy"
    assert (row.basis, row.basis_note, str(row.counted_from)) == ("worked_out", "Rule 8-1(9)", "2026-12-16")


def test_a_new_date_from_an_older_copy_has_an_empty_source(user, case):
    row = _date(user, case)
    change = _change(row, drop=FIELDS)
    change["uuid"] = str(uuid4())
    assert not applier.apply_batch([change], default_user=user)["errors"]
    made = CourtDate.objects.exclude(pk=row.pk).get()
    assert (made.basis, made.basis_note, made.reply_to_id, made.counted_from) == ("", "", None, None)
