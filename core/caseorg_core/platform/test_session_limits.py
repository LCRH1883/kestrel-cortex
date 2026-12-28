"""Automatic sign-out, and everything it must leave alone. Made-up accounts only."""

import uuid

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from caseorg_core.ai.models import AiProfile, McpToken
from caseorg_core.audit import actions
from caseorg_core.audit.models import AuditEvent
from caseorg_core.platform import session_limits
from caseorg_core.platform.models import SignInTimes, TwoStepSignIn

pytestmark = pytest.mark.django_db
PASSWORD = "a-long-test-password"
URL = "/api/settings/sign-in-protection"
MIN, HOUR, DAY = 60, 3600, 86400


@pytest.fixture
def clock(monkeypatch):
    class Clock:
        now = timezone.now().timestamp()

        def time(self):
            return self.now

    c = Clock()
    monkeypatch.setattr(session_limits, "time", c)
    return c


@pytest.fixture
def owner(django_user_model, settings):
    settings.CASEORG_MODE = "server"
    return django_user_model.objects.create_superuser("owner", password=PASSWORD)


@pytest.fixture
def client(owner, clock):
    return sign_in()


def sign_in():
    c = APIClient()
    assert c.post("/api/auth/login", {"username": "owner", "password": PASSWORD}, format="json").status_code == 200
    return c


def choose(client, idle=0, hours=336, password=PASSWORD):
    return client.put(f"{URL}/times", {"idle_minutes": idle, "session_hours": hours, "current_password": password},
                      format="json")


def ok(client):
    return client.get("/api/proceedings").status_code == 200


def test_by_default_nobody_is_signed_out_for_being_idle(client, clock):
    limits = client.get("/api/auth/session").json()["limits"]
    assert limits["idle_seconds"] is None and 14 * DAY - 2 <= limits["ends_in"] <= 14 * DAY
    clock.now += 13 * DAY
    assert ok(client)
    clock.now += DAY + HOUR
    assert not ok(client)


def test_idle_time_ends_the_session_and_says_so_in_the_log(client, clock):
    assert choose(client, idle=15).json()["limits"]["idle_seconds"] == 15 * MIN
    clock.now += 15 * MIN
    assert ok(client)  # the web app is first; the server allows a little more
    clock.now += session_limits.GRACE_S + 1
    assert not ok(client)
    assert client.get("/api/auth/session").json()["authenticated"] is False
    assert AuditEvent.objects.get(action=actions.SESSION_ENDED).detail == {"why": "idle"}


def test_reading_is_not_activity_but_typing_is(client, clock):
    choose(client, idle=15)
    for _ in range(4):
        clock.now += 10 * MIN
        assert client.post("/api/auth/activity").status_code == 200
    for _ in range(3):
        clock.now += 5 * MIN
        client.get("/api/proceedings")  # an open screen refreshing by itself
    clock.now += 3 * MIN
    assert not ok(client)


def test_activity_cannot_bring_back_an_ended_session(client, clock):
    choose(client, idle=15)
    clock.now += 20 * MIN
    assert client.post("/api/auth/activity").status_code == 403
    assert not ok(client)


def test_the_longest_time_ends_it_even_while_working(client, clock):
    choose(client, idle=15, hours=12)
    for _ in range(12 * 6):
        assert client.post("/api/auth/activity").status_code == 200
        clock.now += 10 * MIN
    clock.now += session_limits.GRACE_S
    assert not ok(client)
    assert AuditEvent.objects.get(action=actions.SESSION_ENDED).detail == {"why": "longest"}


def test_a_shorter_choice_spares_this_browser_and_counts_for_the_others(client, clock):
    other = sign_in()
    clock.now += DAY
    recent = sign_in()
    assert choose(client, hours=12).status_code == 200
    assert ok(client) and ok(recent)
    assert not ok(other)


def test_a_new_idle_time_counts_from_when_it_was_chosen(client, clock):
    other = sign_in()
    clock.now += 2 * HOUR
    SignInTimes.objects.create(user_id=client.get("/api/auth/session").wsgi_request.user.pk, idle_minutes=15,
                               changed_at=timezone.datetime.fromtimestamp(clock.now, timezone.get_current_timezone()))
    assert ok(other)
    clock.now += 18 * MIN
    assert not ok(other)


def test_changing_the_times_needs_the_password_and_a_listed_time(client):
    assert choose(client, idle=15, password="wrong").status_code == 400
    assert choose(client, idle=15, password="").status_code == 400
    for bad in ({"idle": 1}, {"idle": -15}, {"idle": True}, {"idle": "15"}, {"hours": 9999}, {"hours": None}):
        assert choose(client, **bad).status_code == 400
    assert not SignInTimes.objects.exists()


# ------------------------------------------------------------------ what must never be ended or asked


def _protect(owner):
    """The strictest choices, long ago, and two-step sign-in on."""
    long_ago = timezone.now() - timezone.timedelta(days=30)
    SignInTimes.objects.create(user=owner, idle_minutes=15, session_hours=12, changed_at=long_ago)
    TwoStepSignIn.objects.create(user=owner, secret="unreadable", started_at=long_ago, enabled_at=long_ago)


def test_a_session_from_before_the_update_stays(client, owner, clock):
    session = client.session
    del session[session_limits.KEY]  # as sessions were before this existed
    session.save()
    _protect(owner)
    clock.now += 10 * DAY
    assert ok(client)
    assert client.post("/api/auth/activity").json() == {"limits": None}
    assert ok(client) and session_limits.KEY not in client.session


def test_the_desktop_app_is_never_signed_out(owner, clock, settings):
    settings.CASEORG_MODE = "desktop"
    _protect(owner)
    c = sign_in()
    clock.now += 10 * DAY
    assert ok(c) and c.get("/api/auth/session").json()["limits"] is None
    assert choose(c, idle=15).status_code == 409


def test_sync_tokens_are_never_ended_or_asked(client, owner, clock):
    code = client.post("/api/settings/sync/pairing-codes", {"device_name": "Laptop"}, format="json").json()["code"]
    _protect(owner)
    desktop = APIClient()
    paired = desktop.post("/api/sync/v1/pair", {"pairing_code": code, "replica_uuid": str(uuid.uuid4()),
                                                "device_name": "Laptop"}, format="json")
    assert paired.status_code == 201, paired.content
    desktop.credentials(HTTP_AUTHORIZATION=f"Bearer {paired.json()['device_token']}")
    clock.now += 30 * DAY
    assert desktop.get("/api/sync/v1/changes?since=0").status_code == 200
    # Even when the same program also sends a browser session that has ended.
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {paired.json()['device_token']}")
    assert client.get("/api/sync/v1/changes?since=0").status_code == 200


def test_ai_agent_tokens_are_never_ended_or_asked(owner, clock, settings):
    settings.MCP_HTTP_ALLOW_REMOTE = True
    _protect(owner)
    _, raw = McpToken.mint(name="agent", created_by=owner, destination=AiProfile.Destination.HOSTED_AI)
    clock.now += 30 * DAY
    agent = APIClient(HTTP_AUTHORIZATION=f"Bearer {raw}")
    r = agent.post("/mcp", {"jsonrpc": "2.0", "id": 1, "method": "ping"}, format="json")
    assert r.status_code == 200 and "error" not in r.json()


def test_changing_the_password_keeps_the_session_and_its_times(client, clock):
    started = client.session[session_limits.KEY]["started"]
    clock.now += HOUR
    r = client.post("/api/settings/account/password",
                    {"current_password": PASSWORD, "new_password": "another-long-password"}, format="json")
    assert r.status_code == 200 and ok(client)
    assert client.session[session_limits.KEY]["started"] == started
