"""An older receiver must never acknowledge a review or save an unresolvable citation."""

from uuid import uuid4

import pytest

from caseorg_core.cases.models import Proceeding
from caseorg_core.extraction.tests import client, ingest, process, user  # noqa: F401
from caseorg_core.platform import version
from caseorg_core.sync import client as sync_client, hooks, serializer
from caseorg_core.sync.identity import uuid_for
from caseorg_core.sync.models import SyncDevice, SyncPeer
from caseorg_core.sync.s3_testing import HubTransport, ReplayTransport

from .test_decision_sync import _accept
from .test_document_jobs import CSV

V1 = "/api/sync/v1"
FEATURE = "statement-reviews-v1"
HELLO = f"POST {V1}/hello"


@pytest.fixture
def since_review(user, client):
    source = ingest(user, CSV, "compatibility.csv")
    process(source)
    since = serializer.latest_cursor()
    _accept(client, source)
    return since


def test_hub_blocks_only_pages_requiring_a_newer_client(user, since_review):
    device, token = SyncDevice.mint("Synthetic", uuid4(), user)
    hub = HubTransport()
    url = "https://hub.example" + V1
    status, facts = hub.request_json("POST", url + "/hello", token=token,
                                     body={"sync_protocol": version.SYNC_PROTOCOL})
    assert status == 200 and facts["ok"] and FEATURE in facts["sync_capabilities"]
    page = f"{url}/changes?since={since_review}"
    status, refusal = hub.request_json("GET", page, token=token)
    assert status == 409 and refusal["code"] == "update_desktop" and "changes" not in refusal
    device.refresh_from_db()
    assert device.last_cursor == 0
    # Neither a blocked page nor its existence should be revealed to a different case.
    other = uuid_for(Proceeding.objects.get(code="C2"))
    assert hub.request_json("GET", f"{page}&proceedings={other}", token=token)[0] == 200
    status, batch = hub.request_json("GET", f"{page}&capabilities={FEATURE}", token=token)
    assert status == 200
    anchor, = [c for c in batch["changes"] if "statement_anchor" in c]
    decision, = [c for c in batch["changes"] if c["model"] == "analysis.TransactionDecision"]
    for change in (anchor, decision):
        assert not hooks.supports_batch([change], set())
        assert hooks.supports_batch([change], {FEATURE})


@pytest.mark.parametrize("offered", [None, "statement-reviews-v1", ["other", {}]])
def test_desktop_stops_before_pushing_to_old_hub_and_resumes_after_upgrade(user, since_review, offered):
    peer = SyncPeer.objects.create(pk=1, server_url="https://hub.example", hub_replica_uuid=uuid4(),
                                   device_token="synthetic-only", last_pushed_cursor=since_review)
    hello = {"ok": True, "replica_uuid": str(peer.hub_replica_uuid)}
    if offered is not None:
        hello["sync_capabilities"] = offered
    transport = ReplayTransport({HELLO: (200, hello)})
    result = sync_client.push_once(user=user, transport=transport)
    peer.refresh_from_db()
    assert result["status"] == peer.status == SyncPeer.Status.PAUSED_UPDATE_SERVER
    assert peer.last_pushed_cursor == since_review and transport.calls == [HELLO]
    hello["sync_capabilities"] = [FEATURE]
    transport.routes[f"POST {V1}/push"] = (200, {"applied": 2})
    result = sync_client.push_once(user=user, transport=transport)
    peer.refresh_from_db()
    assert result["status"] == peer.status == SyncPeer.Status.SYNCED
    assert result["pushed"] == 2 and peer.last_pushed_cursor > since_review


@pytest.mark.parametrize("details", [{"detail": "Update this copy."}, {}])
def test_receiver_announces_support_on_each_pull_and_does_not_ack_a_refusal(user, details):
    peer = SyncPeer.objects.create(pk=1, server_url="https://hub.example", hub_replica_uuid=uuid4(),
                                   device_token="synthetic-only", last_cursor=42)
    hello = {"ok": True, "replica_uuid": str(peer.hub_replica_uuid)}
    transport = ReplayTransport({HELLO: (200, hello), f"GET {V1}/changes": (
        409, {"code": "update_desktop", **details})})
    result = sync_client.pull_once(user=user, transport=transport)
    peer.refresh_from_db()
    assert FEATURE in transport.calls[-1]
    assert result["status"] == SyncPeer.Status.PAUSED_UPDATE_DESKTOP
    assert peer.last_cursor == 42
    assert peer.status_detail == details.get("detail", "Update this device to receive the next batch.")
