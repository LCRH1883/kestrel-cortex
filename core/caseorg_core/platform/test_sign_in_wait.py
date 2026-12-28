"""Waits after repeated wrong passwords and pairing codes. Made-up accounts only."""

import uuid

import pytest
from django.core.cache import cache
from rest_framework.test import APIClient

from caseorg_core.audit import actions
from caseorg_core.audit.models import AuditEvent
from caseorg_core.platform import sign_in_wait
from caseorg_core.sync.models import SyncDevice, SyncPairingCode

pytestmark = pytest.mark.django_db
PASSWORD = "a-long-test-password"
ATTACKER, OWNER_NEW = "192.0.2.66", "192.0.2.10"


@pytest.fixture
def clock(monkeypatch):
    class Clock:
        now = 1_900_000_000.0

        def time(self):
            return self.now

    c = Clock()
    monkeypatch.setattr(sign_in_wait, "time", c)
    return c


@pytest.fixture
def owner(django_user_model):
    return django_user_model.objects.create_user("owner", password=PASSWORD, is_staff=True)


def browser(ip):
    return APIClient(REMOTE_ADDR=ip)


def sign_in(client, password=PASSWORD, name="owner", **extra):
    return client.post("/api/auth/login", {"username": name, "password": password}, format="json", **extra)


def fail(client, times, **kwargs):
    for _ in range(times):
        assert sign_in(client, "wrong", **kwargs).status_code == 400


def test_wait_starts_after_five_failures_grows_and_is_bounded(owner, clock):
    c = browser(ATTACKER)
    fail(c, 5)
    waits = []
    for _ in range(8):
        r = sign_in(c, "wrong")
        assert r.status_code == 429
        waits.append(r.json()["retry_after"])
        assert r["Retry-After"] == str(waits[-1])
        clock.now += waits[-1] + 1
        assert sign_in(c, "wrong").status_code == 400
    assert waits[:5] == [15, 30, 60, 120, 240] and waits[5:] == [300, 300, 300]


def test_even_the_right_password_waits_then_works_and_refusals_do_not_extend_it(owner, clock):
    c = browser(ATTACKER)
    fail(c, 5)
    for _ in range(20):
        assert sign_in(c).status_code == 429
    clock.now += 15.5
    assert sign_in(c).status_code == 200


def test_the_owners_known_browser_is_never_slowed_by_others(owner, clock):
    home = browser(ATTACKER)  # even behind the same address as the guesser
    assert sign_in(home).status_code == 200
    home.post("/api/auth/logout")
    guesser = browser(ATTACKER)
    fail(guesser, 5)
    assert sign_in(guesser).status_code == 429
    assert sign_in(home).status_code == 200


def test_a_browser_already_signed_in_becomes_known(owner, clock):
    home = browser(ATTACKER)
    home.force_login(owner)
    assert sign_in_wait.KNOWN_BROWSER_COOKIE not in home.cookies
    home.get("/api/auth/session")
    cookie = home.cookies[sign_in_wait.KNOWN_BROWSER_COOKIE]
    assert cookie["httponly"]
    fail(browser(ATTACKER), 5)
    assert sign_in(home).status_code == 200


def test_known_browser_has_its_own_wait_and_covers_one_account(owner, clock):
    home = browser(OWNER_NEW)
    sign_in(home)
    home.post("/api/auth/logout")
    fail(home, 5)
    assert sign_in(home).status_code == 429
    clock.now += 16
    assert sign_in(home).status_code == 200
    home.post("/api/auth/logout")
    fail(home, 4)  # a success cleared the earlier failures
    assert sign_in(home).status_code == 200
    home.post("/api/auth/logout")
    fail(home, 5, name="someone-else")  # another account counts by address
    assert sign_in(home, name="someone-else").status_code == 429
    assert sign_in(home).status_code == 200


def test_a_forged_browser_cookie_is_ignored(owner, clock):
    c = browser(ATTACKER)
    fail(c, 5)
    c.cookies[sign_in_wait.KNOWN_BROWSER_COOKIE] = "made-up:cookie:value"
    assert sign_in(c).status_code == 429


def test_one_guessing_address_delays_a_new_browser_only_briefly(owner, clock):
    """The guesser retries every second for an hour; the owner on a new computer never waits over 30 seconds."""
    guesser, longest, blocked = browser(ATTACKER), 0, 0
    for second in range(3600):
        clock.now += 1
        # Refusals change nothing, so skip the ones inside a known wait.
        if second >= blocked:
            r = sign_in(guesser, "wrong")
            if r.status_code == 429:
                blocked = second + r.json()["retry_after"]
        state = cache.get(sign_in_wait._key("account", "owner"))
        if state:
            longest = max(longest, state["at"] + sign_in_wait.ACCOUNT.wait_s(state["n"]) - clock.now)
    assert 0 < longest <= 30
    clock.now += 30
    assert sign_in(browser(OWNER_NEW)).status_code == 200


def test_guesses_from_many_addresses_are_slowed_by_account(owner, clock):
    for i in range(10):
        fail(browser(f"198.51.100.{i}"), 1)
    r = sign_in(browser("198.51.100.200"))
    assert r.status_code == 429 and r.json()["retry_after"] == 5


def test_changing_names_from_one_address_still_waits(owner, clock):
    c = browser(ATTACKER)
    for i in range(5):
        fail(c, 1, name=f"guess-{i}")
    assert sign_in(c, name="guess-9").status_code == 429


def test_the_answer_is_the_same_for_real_and_unknown_names(owner, clock):
    answers = []
    for name, ip in (("owner", "192.0.2.1"), ("nobody-here", "192.0.2.2")):
        c = browser(ip)
        answers.append([(r.status_code, r.json()) for r in (sign_in(c, "wrong", name=name) for _ in range(7))])
    assert answers[0] == answers[1]


def test_a_success_does_not_reset_the_address(owner, clock, django_user_model):
    django_user_model.objects.create_user("colleague", password=PASSWORD)
    fail(browser(ATTACKER), 4)
    assert sign_in(browser(ATTACKER), name="colleague").status_code == 200
    fail(browser(ATTACKER), 1)
    assert sign_in(browser(ATTACKER)).status_code == 429


def test_failures_are_forgotten_when_the_clock_goes_back(owner, clock):
    c = browser(ATTACKER)
    fail(c, 5)
    clock.now -= 86400
    assert sign_in(c).status_code == 200


def test_address_uses_the_proxys_header_on_the_server_only(rf, settings):
    request = rf.get("/", REMOTE_ADDR="172.18.0.2", HTTP_X_REAL_IP="192.0.2.5", HTTP_X_FORWARDED_FOR="203.0.113.9")
    settings.CASEORG_MODE = "server"
    assert sign_in_wait.client_address(request) == "192.0.2.5"
    settings.CASEORG_MODE = "desktop"
    assert sign_in_wait.client_address(request) == "172.18.0.2"
    v6 = [rf.get("/", REMOTE_ADDR=f"2001:db8:1:2::{i}") for i in (1, 2)]
    assert len({sign_in_wait.client_address(r) for r in v6}) == 1


def test_one_activity_row_per_wait(owner, clock):
    c = browser(ATTACKER)
    fail(c, 5)
    for _ in range(4):
        sign_in(c, "wrong-secret")
    row = AuditEvent.objects.get(action=actions.SIGN_IN_WAIT)
    assert row.ip == ATTACKER and row.actor_label == "owner" and row.detail == {"for": "sign-in", "wait_seconds": 15}


def test_a_broken_counter_does_not_keep_the_owner_out(owner, monkeypatch):
    from django.db import DatabaseError

    def broken():
        raise DatabaseError("synthetic")

    monkeypatch.setattr(sign_in_wait, "_lock", broken)
    assert sign_in(browser(OWNER_NEW)).status_code == 200


def test_current_password_checks_in_settings_wait_too(owner, clock):
    c = browser(OWNER_NEW)
    c.force_login(owner)
    body = {"username": "owner2", "current_password": "wrong"}
    for _ in range(5):
        assert c.post("/api/settings/account/username", body, format="json").status_code == 400
    new = {"current_password": PASSWORD, "new_password": "another-long-password"}
    assert c.post("/api/settings/account/password", new, format="json").status_code == 429
    clock.now += 16
    assert c.post("/api/settings/account/password", new, format="json").status_code == 200


def pair(ip, code):
    return browser(ip).post("/api/sync/v1/pair", {"pairing_code": code, "replica_uuid": str(uuid.uuid4()),
                                                  "device_name": "Synthetic Mac"}, format="json")


def test_pairing_codes_wait_apart_from_passwords(owner, clock):
    _, code = SyncPairingCode.issue(owner)
    fail(browser(ATTACKER), 5)
    for _ in range(5):
        assert pair(ATTACKER, "AAAA-AAAA-AAAA").status_code == 403
    r = pair(ATTACKER, code)
    assert r.status_code == 429 and r["Retry-After"] == "15" and "Wait 15 seconds" in r.json()["detail"]
    clock.now += 16
    assert pair(ATTACKER, code).status_code == 201


def test_a_paired_desktop_keeps_syncing_while_sign_in_waits(owner, clock):
    device, token = SyncDevice.mint("Synthetic Mac", uuid.uuid4(), owner)
    fail(browser(ATTACKER), 5)
    for _ in range(5):
        pair(ATTACKER, "AAAA-AAAA-AAAA")
    assert sign_in(browser(ATTACKER)).status_code == 429
    for _ in range(12):
        r = browser(ATTACKER).post("/api/sync/v1/hello", {"replica_uuid": str(device.replica_uuid)}, format="json",
                                   HTTP_AUTHORIZATION=f"Bearer {token}")
        assert r.status_code == 200
