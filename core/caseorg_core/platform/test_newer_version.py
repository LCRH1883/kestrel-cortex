"""The "update available" line: what paired desktops say they run, never an internet check."""

import uuid
from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APIClient

from caseorg_core.sync import client, clone, registry
from caseorg_core.sync.identity import current_replica
from caseorg_core.sync.models import SyncChange, SyncDevice, SyncPeer

from . import version

pytestmark = pytest.mark.django_db


@pytest.fixture
def owner(monkeypatch):
    monkeypatch.setattr(version, "EDITION", "server")
    monkeypatch.setattr(version, "APP_VERSION", "0.15.0")
    return get_user_model().objects.create_superuser("update-owner", password="a-long-test-password")


def _newer(user):
    client = APIClient()
    client.force_authenticate(user)
    response = client.get("/api/settings/updates")
    assert response.status_code == 200
    return response.json()["newer"]


def _desktop(user, name="Front desk", app_version="0.16.0", **fields):
    device, raw = SyncDevice.mint(name, uuid.uuid4(), user)
    SyncDevice.objects.filter(pk=device.pk).update(
        **{"app_version": app_version, "last_seen_at": timezone.now(), **fields})
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {raw}")
    return device, client


@pytest.mark.parametrize("said,stored,told", [
    ("0.14.9", "0.14.9", False),
    ("0.15.0", "0.15.0", False),
    ("0.16.0", "0.16.0", True),
    ("v0.16.0-beta.1", "0.16.0", True),
    ("0.15.10", "0.15.10", True),
    ("newest", "", False),
    ("", "", False),
    (None, "", False),
    (["0.16.0"], "", False),
    ("9" * 5000 + ".0.0", "", False),
    ("9" * 30 + ".0.0", "", False),
])
def test_hello_keeps_a_plain_version_and_the_owner_hears_of_a_newer_one(owner, said, stored, told):
    device, client = _desktop(owner, app_version="0.1.0")
    assert client.post("/api/sync/v1/hello", {"app_version": said}, format="json").status_code == 200
    device.refresh_from_db()
    assert device.app_version == stored
    assert _newer(owner) == ({"version": stored, "computer": "Front desk", "detail": "", "source": "desktop"} if told else None)


def test_hello_writes_the_version_only_when_it_changed(owner):
    _, client = _desktop(owner)
    for said, writes in (("0.16.0", 0), ("0.16.1", 1), ("0.16.1", 0)):
        with CaptureQueriesContext(connection) as queries:
            client.post("/api/sync/v1/hello", {"app_version": said}, format="json")
        assert sum(q["sql"].startswith("UPDATE") and '"app_version" =' in q["sql"] for q in queries) == writes


def test_the_highest_version_wins_by_number(owner):
    _desktop(owner, "Old", "0.9.9")
    _desktop(owner, "Newest", "0.16.10")
    _desktop(owner, "Newer", "0.16.9")
    assert _newer(owner) == {"version": "0.16.10", "computer": "Newest", "detail": "", "source": "desktop"}


def test_removed_and_long_unseen_desktops_do_not_count(owner):
    _desktop(owner, revoked_at=timezone.now())
    _desktop(owner, last_seen_at=timezone.now() - timedelta(days=91))
    _desktop(owner, last_seen_at=None)
    left = get_user_model().objects.create_user("left", password="a-long-test-password", is_staff=True, is_active=False)
    _desktop(left)
    assert _newer(owner) is None
    _desktop(owner, "Seen", last_seen_at=timezone.now() - timedelta(days=89))
    assert _newer(owner)["computer"] == "Seen"


def test_only_someone_who_may_update_the_server_is_told(owner):
    _desktop(owner)
    staff = get_user_model().objects.create_user("staff", password="a-long-test-password", is_staff=True)
    assert _newer(staff) is None
    assert _newer(owner)["version"] == "0.16.0"


SAID = "Update the desktop app to receive the next group of records, then sync again."


@pytest.fixture
def peer(owner, monkeypatch):
    monkeypatch.setattr(version, "EDITION", "desktop")
    return SyncPeer.objects.create(pk=1, server_url="https://hub.example", hub_replica_uuid=uuid.uuid4(),
                                   hub_name="Office", device_token="cxs_made-up", status=SyncPeer.Status.SYNCED)


@pytest.mark.parametrize("hub_version,paused,told", [
    ("", False, None),
    ("0.14.0", False, None),
    ("0.15.0", False, None),
    ("0.16.0", False, ("0.16.0", "")),  # sync still runs
    ("0.16.0", True, ("0.16.0", "")),  # one notice, not two
    ("", True, ("", SAID)),
    ("0.15.0", True, ("", SAID)),
])
def test_a_desktop_names_its_servers_newer_version(owner, peer, hub_version, paused, told):
    _desktop(owner)  # desktops paired with this one say nothing about its own update
    status = SyncPeer.Status.PAUSED_UPDATE_DESKTOP if paused else SyncPeer.Status.SYNCED
    SyncPeer.objects.update(hub_version=hub_version, status=status, status_detail=SAID if paused else "")
    assert _newer(owner) == (told and {"version": told[0], "computer": "Office", "detail": told[1], "source": "server"})


def test_a_desktop_without_a_server_hears_nothing(owner, monkeypatch):
    monkeypatch.setattr(version, "EDITION", "desktop")
    assert _newer(owner) is None


class _Server:
    """Answers hello, and pairing, as a server would."""

    def __init__(self, **answer):
        self.answer = answer

    def request_json(self, method, url, *, token=None, body=None):
        return (201 if url.endswith("/pair") else 200), self.answer


def _hello(peer, server_version, ok=True, replica=None):
    with CaptureQueriesContext(connection) as queries:
        client._ask_hello(peer, _Server(ok=ok, status="protocol_mismatch", server_version=server_version,
                                        replica_uuid=str(replica or peer.hub_replica_uuid)))
    writes = sum(q["sql"].startswith("UPDATE") and '"hub_version" =' in q["sql"] for q in queries)
    return SyncPeer.objects.get(pk=1).hub_version, writes


def test_a_desktop_keeps_the_servers_version_and_writes_only_a_change(peer):
    assert _hello(peer, "v0.16.0") == ("0.16.0", 1)
    assert _hello(peer, "0.16.0") == ("0.16.0", 0)
    assert _hello(peer, "0.17.0", ok=False) == ("0.17.0", 1)  # refused to sync: still worth knowing
    assert _hello(peer, "0.18.0", replica=uuid.uuid4()) == ("0.17.0", 0)  # another server
    assert _hello(peer, "newest") == ("", 1)


def test_the_servers_version_goes_with_the_pairing(owner, peer):
    SyncPeer.objects.update(hub_version="0.16.0")
    client.pair_with_hub("https://hub.example", "CODE", "", owner, transport=_Server(
        device_token="cxs_new", hub_replica_uuid=str(peer.hub_replica_uuid)))
    assert SyncPeer.objects.get(pk=1).hub_version == ""

    SyncPeer.objects.update(hub_version="0.16.0")
    clone.issue_fresh_identity(current_replica(), "another-database")  # a copied database is no longer paired
    assert SyncPeer.objects.get(pk=1).hub_version == ""

    client.disconnect_from_hub(owner)
    assert not SyncPeer.objects.exists()


def test_what_each_side_runs_stays_on_its_own_computer(owner, peer):
    assert registry.REGISTRY["sync.SyncPeer"] == registry.REGISTRY["sync.SyncDevice"] == registry.LOCAL
    _desktop(owner)
    SyncPeer.objects.update(hub_version="0.16.0")
    assert not SyncChange.objects.filter(table_name__in=["sync_syncpeer", "sync_syncdevice"]).exists()
