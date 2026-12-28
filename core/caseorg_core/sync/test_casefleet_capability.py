"""casefleet-v1: a copy without the CaseFleet tables is never sent their rows, and never moves its cursor past them."""

from uuid import uuid4

import pytest
from django.contrib.auth import get_user_model

from caseorg_core.cases.apps import CASEFLEET_CAPABILITY, CASEFLEET_CORE_MODELS
from caseorg_core.cases.models import Proceeding
from caseorg_core.cases.thing_models import ProceedingThing, Thing
from caseorg_core.platform import version
from caseorg_core.sync import client as sync_client, hooks, registry, serializer
from caseorg_core.sync.models import SyncDevice, SyncPeer
from caseorg_core.sync.s3_testing import HubTransport, ReplayTransport

pytestmark = pytest.mark.django_db

V1 = "/api/sync/v1"
URL = "https://hub.example" + V1
HELLO = f"POST {V1}/hello"


@pytest.fixture
def user():
    return get_user_model().objects.create_superuser("sync-owner", password="a-long-test-password")


@pytest.fixture
def since_thing():
    """The cursor just before a thing is added to a case."""
    since = serializer.latest_cursor()
    case = Proceeding.objects.create(code="CF1", court_file_number="F-CF1", court="Test court", title="CF1")
    thing = Thing.objects.create(kind=Thing.Kind.PLACE, name="Synthetic warehouse")
    ProceedingThing.objects.create(proceeding=case, thing=thing)
    return since


def _older_copy() -> str:
    """Every capability this release has except casefleet-v1: a copy from just before CaseFleet."""
    return ",".join(c for c in hooks.capabilities() if c != CASEFLEET_CAPABILITY)


def test_every_synced_casefleet_core_model_needs_the_capability():
    assert CASEFLEET_CAPABILITY in hooks.capabilities()
    covered = hooks.capability_models(CASEFLEET_CAPABILITY)
    assert CASEFLEET_CORE_MODELS <= covered
    for label in covered:
        assert registry.REGISTRY[label] != registry.LOCAL, label
        assert not hooks.supports_batch([{"model": label}], set())
        assert hooks.supports_batch([{"model": label}], {CASEFLEET_CAPABILITY})
    assert hooks.supports_batch([{"model": "documents.EvidenceItem"}], set())
    # Run logs on one machine never sync, so they never need it.
    assert "documents.MediaTranscriptJob" not in covered


def test_hub_holds_back_casefleet_rows_from_an_older_copy(user, since_thing):
    device, token = SyncDevice.mint("Older laptop", uuid4(), user)
    hub = HubTransport()
    status, facts = hub.request_json("POST", URL + "/hello", token=token,
                                     body={"sync_protocol": version.SYNC_PROTOCOL})
    assert status == 200 and CASEFLEET_CAPABILITY in facts["sync_capabilities"]
    page = f"{URL}/changes?since={since_thing}"
    status, refusal = hub.request_json("GET", f"{page}&capabilities={_older_copy()}", token=token)
    assert status == 409 and refusal["code"] == "update_desktop" and "changes" not in refusal
    device.refresh_from_db()
    assert device.last_cursor == 0

    status, batch = hub.request_json("GET", f"{page}&capabilities={','.join(hooks.capabilities())}", token=token)
    assert status == 200
    assert {"cases.Thing", "cases.ProceedingThing"} <= {c["model"] for c in batch["changes"]}


def test_desktop_does_not_push_casefleet_rows_to_an_older_hub(user, since_thing):
    peer = SyncPeer.objects.create(pk=1, server_url="https://hub.example", hub_replica_uuid=uuid4(),
                                   device_token="synthetic-only", last_pushed_cursor=since_thing)
    hello = {"ok": True, "replica_uuid": str(peer.hub_replica_uuid), "sync_capabilities": _older_copy().split(",")}
    transport = ReplayTransport({HELLO: (200, hello)})
    result = sync_client.push_once(user=user, transport=transport)
    peer.refresh_from_db()
    assert result["status"] == peer.status == SyncPeer.Status.PAUSED_UPDATE_SERVER
    assert peer.last_pushed_cursor == since_thing and transport.calls == [HELLO]

    hello["sync_capabilities"] = hooks.capabilities()
    transport.routes[f"POST {V1}/push"] = (200, {"applied": 2})
    result = sync_client.push_once(user=user, transport=transport)
    peer.refresh_from_db()
    assert result["status"] == peer.status == SyncPeer.Status.SYNCED
    assert peer.last_pushed_cursor > since_thing
