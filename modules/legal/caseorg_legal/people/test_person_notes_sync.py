"""Why a person matters: an older copy has no table for it, so its rows wait until that copy is updated."""

from uuid import uuid4

import pytest
from django.contrib.auth import get_user_model

from caseorg_core.cases.models import Party, Proceeding
from caseorg_core.sync import client as sync_client, hooks, serializer
from caseorg_core.sync.models import SyncDevice, SyncPeer
from caseorg_core.sync.s3_testing import HubTransport, ReplayTransport
from caseorg_legal.people.apps import PERSON_NOTES_CAPABILITY
from caseorg_legal.people.models import CasePersonNote

pytestmark = pytest.mark.django_db
URL, HELLO = "https://hub.example/api/sync/v1", "POST /api/sync/v1/hello"


@pytest.fixture
def noted():
    """(owner, the cursor just before the note, what a copy without the table says it knows)"""
    owner = get_user_model().objects.create_superuser("sync-owner", password="a-long-test-password")
    case = Proceeding.objects.create(code="PN1", court_file_number="F-PN1", court="Test court", title="PN1")
    person = Party.objects.create(name="Made-up Person")
    since = serializer.latest_cursor()
    CasePersonNote.objects.create(proceeding=case, party=person, why="Saw the made-up delivery", updated_by=owner)
    return owner, since, [c for c in hooks.capabilities() if c != PERSON_NOTES_CAPABILITY]


def test_the_server_holds_a_note_back_from_an_older_desktop(noted):
    owner, since, older = noted
    device, token = SyncDevice.mint("Older laptop", uuid4(), owner)
    page, hub = f"{URL}/changes?since={since}&capabilities=", HubTransport()
    status, refusal = hub.request_json("GET", page + ",".join(older), token=token)
    assert status == 409 and refusal["code"] == "update_desktop" and "changes" not in refusal
    device.refresh_from_db()
    assert device.last_cursor == 0
    status, batch = hub.request_json("GET", page + ",".join(hooks.capabilities()), token=token)
    assert status == 200 and "people.CasePersonNote" in {c["model"] for c in batch["changes"]}


def test_a_desktop_does_not_push_a_note_to_an_older_server(noted):
    owner, since, older = noted
    peer = SyncPeer.objects.create(pk=1, server_url="https://hub.example", hub_replica_uuid=uuid4(),
                                   device_token="synthetic-only", last_pushed_cursor=since)
    transport = ReplayTransport({HELLO: (200, {"ok": True, "replica_uuid": str(peer.hub_replica_uuid),
                                               "sync_capabilities": older})})
    assert sync_client.push_once(user=owner, transport=transport)["status"] == SyncPeer.Status.PAUSED_UPDATE_SERVER
    peer.refresh_from_db()
    assert peer.last_pushed_cursor == since and transport.calls == [HELLO]
