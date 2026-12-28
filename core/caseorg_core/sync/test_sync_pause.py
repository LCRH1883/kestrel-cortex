"""A person pauses a desktop's sync: nothing reaches the server, work waits, and resuming sends it first."""

from __future__ import annotations

from datetime import timedelta

import pytest
from django.contrib.auth import get_user_model
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.utils import timezone
from rest_framework.test import APIClient

from caseorg_core.cases.models import Proceeding
from caseorg_core.tasks.models import Task

from . import client, pause
from .identity import uuid_for
from .models import LabelBlock, SyncCasePolicy, SyncPeer
from .s5_testing import CopyTransport
from .test_sync_restored_server import Office, copies  # noqa: F401 - a fixture


class Watched(CopyTransport):
    """Notes every request; ``on_push`` runs on the desktop just after the server took a batch."""

    def __init__(self, copies, hub):  # noqa: F811
        super().__init__(copies, hub)
        self.calls, self.on_push = [], None

    def request_json(self, method, url, *, token=None, body=None):
        self.calls.append(url.split("/api/sync/v1/")[1].split("?")[0])
        answer = super().request_json(method, url, token=token, body=body)
        if self.calls[-1] == "push" and self.on_push:
            self.on_push()
        return answer


@pytest.fixture
def office(copies):  # noqa: F811
    made = Office(copies)
    made.net = Watched(copies, made.hub)
    return made


def _pause(office, until=None):
    with office.copies.on(office.desk):
        assert pause.start(office.desk.user, until)


def test_nothing_is_asked_or_sent_while_paused_and_resuming_sends_first(office):
    with office.copies.on(office.desk):
        numbers = list(LabelBlock.objects.values_list("series", "start", "next_value"))
    _pause(office)
    office.task(office.desk, "Made here while paused")
    office.task(office.hub, "Made there while paused")
    for _ in range(3):
        assert office.sync()["status"] == "paused"
    assert office.net.calls == []
    peer = office.peer()
    assert peer.status == "synced" and peer.device_token  # still connected
    with office.copies.on(office.desk):
        assert list(LabelBlock.objects.values_list("series", "start", "next_value")) == numbers
        with pytest.raises(client.SyncError, match="paused"):
            client.rejoin_hub(office.desk.user, transport=office.net)
        assert pause.resume(office.desk.user)
    assert office.net.calls == []
    assert office.sync()["status"] == "synced"
    assert office.net.calls.index("push") < office.net.calls.index("changes")
    both = {"Before the backup", "Made here while paused", "Made there while paused"}
    assert office.titles(office.hub) == both and office.titles(office.desk) == both


def test_a_pause_with_an_end_time_ends_by_itself(office):
    _pause(office, timezone.now() + timedelta(hours=1))
    assert office.sync()["status"] == "paused"
    with office.copies.on(office.desk):
        SyncPeer.objects.update(paused_until=timezone.now() - timedelta(seconds=1))
        assert pause.state(SyncPeer.objects.get()) is None
    assert office.sync()["status"] == "synced"
    assert office.peer().paused_at is None


def test_pausing_stops_a_sync_that_is_running(office):
    office.task(office.desk, "Sent already")
    office.task(office.hub, "Not fetched yet")
    office.net.on_push = lambda: pause.start(None)  # the desktop's database is the current one between requests
    result = office.sync()
    assert result["status"] == "paused" and result["pushed"] >= 1
    assert "changes" not in office.net.calls
    assert "Sent already" in office.titles(office.hub) and "Not fetched yet" not in office.titles(office.desk)
    assert office.peer().status == "synced"  # not left on "syncing"
    office.net.on_push = None
    with office.copies.on(office.desk):
        pause.resume(office.desk.user)
    assert office.sync()["status"] == "synced"
    assert "Not fetched yet" in office.titles(office.desk)


def test_versions_that_differ_after_a_pause_show_the_usual_message(office):
    _pause(office)
    office.hub.protocol = 99
    assert office.sync()["status"] == "paused"
    with office.copies.on(office.desk):
        pause.resume(office.desk.user)
    assert office.sync()["status"] == "paused_protocol"


def test_pairing_again_asks_to_sync(office):
    _pause(office)
    office.disconnect()
    office.pair()
    assert office.peer().paused_at is None


def test_waiting_counts_what_would_be_sent(office):
    _pause(office)
    first = office.task(office.desk, "One")
    office.task(office.desk, "Two")
    with office.copies.on(office.desk):
        Task.objects.filter(pk=first).update(title="One, edited twice")
        kept = Proceeding.objects.create(code="KEPT", title="Stays here")
        SyncCasePolicy.objects.create(proceeding_uuid=uuid_for(kept), keep_local_only=True)
        Task.objects.create(proceeding=kept, title="Never sent", created_by=office.desk.user)
        peer = SyncPeer.objects.get()
        with CaptureQueriesContext(connection, ) as few:
            found = pause.waiting(peer, office.desk.user)
        assert found == {"count": 2, "more": False, "kinds": [{"kind": "tasks", "count": 2}]}
        case = Proceeding.objects.get(code="RS")
        Task.objects.bulk_create(Task(proceeding=case, title=f"T{n}", created_by=office.desk.user) for n in range(60))
        with CaptureQueriesContext(connection) as many:
            assert pause.waiting(peer, office.desk.user)["count"] == 62
        assert len(many) == len(few)


# --------------------------------------------------------------------------- the settings calls


def _api(name, **extra):
    user = get_user_model().objects.create_user(name, password="a-long-test-password", **extra)
    api = APIClient()
    api.force_authenticate(user)
    return api


@pytest.fixture
def peer(db):
    return SyncPeer.objects.create(pk=1, server_url="https://hub.example", hub_name="Office",
                                   hub_replica_uuid="01890000-0000-7000-8000-000000000001", device_token="cxs_x",
                                   status="synced")


def test_pause_and_resume_in_settings(peer, monkeypatch, django_capture_on_commit_callbacks):
    queued = []
    monkeypatch.setattr("caseorg_core.sync.api_settings.async_task", queued.append)
    api, other, plain = _api("boss", is_staff=True), _api("second", is_staff=True), _api("plain")
    until = (timezone.now() + timedelta(hours=1)).isoformat()
    for bad in ({}, {"until": ""}, {"until": 5}, {"until": "2099-01-01T08:00:00"}, {"until": "2020-01-01T08:00:00Z"},
                {"until": "2099-13-01T08:00:00Z"}):
        assert api.post("/api/settings/sync/pause", bad, format="json").status_code == 400, bad
    assert plain.post("/api/settings/sync/pause", {"until": None}, format="json").status_code == 403
    assert api.get("/api/settings/sync/status").json()["waiting"] is None

    body = api.post("/api/settings/sync/pause", {"until": until}, format="json").json()
    assert body["pause"]["by_you"] is True and body["pause"]["until"] and body["status"] == "synced"
    seen = other.get("/api/settings/sync/status").json()
    assert seen["peer"]["pause"]["by"] == "boss" and seen["peer"]["pause"]["by_you"] is False
    assert seen["waiting"]["count"] == 0
    assert plain.get("/api/settings/sync/status").json()["waiting"] is None
    assert api.post("/api/settings/sync/pull").json()["result"]["status"] == "paused"
    assert plain.post("/api/settings/sync/resume").status_code == 403

    with django_capture_on_commit_callbacks(execute=True):
        assert other.post("/api/settings/sync/resume").json()["pause"] is None
    assert queued == ["caseorg_core.sync.tasks.run_background_sync"]
    assert api.post("/api/settings/sync/pause", {"until": None}, format="json").json()["pause"]["until"] is None


def test_a_computer_without_a_server_has_nothing_to_pause(db):
    api = _api("boss", is_staff=True)
    assert api.post("/api/settings/sync/pause", {"until": None}, format="json").status_code == 404
    assert api.post("/api/settings/sync/resume").status_code == 404
