"""Two-step sign-in. Made-up accounts only."""

import base64
import logging
import uuid
from urllib.parse import parse_qs, urlsplit

import pytest
from django.core.cache import cache
from django.core.management import CommandError, call_command
from rest_framework.test import APIClient

from caseorg_core.audit import actions
from caseorg_core.audit.models import AuditEvent
from caseorg_core.platform import sign_in_wait, two_step
from caseorg_core.platform.models import TwoStepRecoveryCode, TwoStepSignIn
from caseorg_core.sync import registry
from caseorg_core.sync.models import SyncChange

pytestmark = pytest.mark.django_db
PASSWORD = "a-long-test-password"
URL = "/api/settings/sign-in-protection"


@pytest.fixture
def clock(monkeypatch):
    class Clock:
        now = 1_900_000_000.0

        def time(self):
            return self.now

    c = Clock()
    monkeypatch.setattr(sign_in_wait, "time", c)
    monkeypatch.setattr(two_step, "time", c)
    return c


@pytest.fixture
def owner(django_user_model, settings):
    settings.CASEORG_MODE = "server"
    cache.clear()
    return django_user_model.objects.create_user("owner", password=PASSWORD, is_staff=True)


class Phone:
    def __init__(self, key, clock):
        self.secret, self.clock = base64.b32decode(key.replace(" ", "")), clock

    def code(self, steps=0):
        return two_step.code_at(self.secret, int(self.clock.now) // 30 + steps)

    def wrong(self):
        right = {self.code(n) for n in range(-2, 3)}
        return next(c for c in ("000000", "111111", "222222", "333333", "444444", "555555") if c not in right)


def browser(ip="192.0.2.10"):
    return APIClient(REMOTE_ADDR=ip)


def post(client, url, **body):
    return client.post(url, body, format="json")


def sign_in(client, password=PASSWORD, **more):
    return post(client, "/api/auth/login", username="owner", password=password, **more)


def signed_in(client):
    return client.get("/api/auth/session").json()["authenticated"]


@pytest.fixture
def phone(owner, clock):
    """The owner with two-step sign-in on. ``phone.codes`` are the recovery codes, ``phone.home`` the browser used."""
    home = browser()
    assert sign_in(home).status_code == 200
    key = post(home, f"{URL}/two-step/start", current_password=PASSWORD).json()["key"]
    p = Phone(key, clock)
    r = post(home, f"{URL}/two-step/confirm", code=p.code())
    assert r.status_code == 200, r.content
    p.codes, p.home = r.json()["recovery_codes"], home
    clock.now += 60
    return p


# ------------------------------------------------------------------ the codes


@pytest.mark.parametrize("at, expected", [
    (59, "94287082"), (1111111109, "07081804"), (1111111111, "14050471"),
    (1234567890, "89005924"), (2000000000, "69279037"), (20000000000, "65353130"),
])
def test_codes_match_rfc_6238(at, expected):
    assert two_step.code_at(b"12345678901234567890", at // 30, digits=8) == expected


# ------------------------------------------------------------------ setting it up


def test_off_by_default_and_sign_in_is_unchanged(owner, clock):
    c = browser()
    assert sign_in(c).json() == {"authenticated": True, "username": "owner"}
    assert c.get(URL).json()["two_step"]["on"] is False


def test_setup_needs_the_password_and_changes_nothing_until_a_right_code(owner, clock):
    c = browser()
    sign_in(c)
    assert post(c, f"{URL}/two-step/start").status_code == 400
    assert post(c, f"{URL}/two-step/start", current_password="wrong").status_code == 400
    assert not TwoStepSignIn.objects.exists()
    r = post(c, f"{URL}/two-step/start", current_password=PASSWORD)
    assert r["Cache-Control"] == "no-store"
    p = Phone(r.json()["key"], clock)
    uri = urlsplit(r.json()["uri"])
    assert (uri.scheme, uri.netloc) == ("otpauth", "totp")
    assert parse_qs(uri.query)["secret"] == [r.json()["key"].replace(" ", "")]
    assert sign_in(browser()).status_code == 200  # not confirmed yet
    assert post(c, f"{URL}/two-step/confirm", code=p.wrong()).json()["code"] == "wrong_code"
    assert c.get(URL).json()["two_step"]["on"] is False
    assert sign_in(browser()).status_code == 200


def test_an_old_setup_cannot_be_confirmed(owner, clock):
    c = browser()
    sign_in(c)
    p = Phone(post(c, f"{URL}/two-step/start", current_password=PASSWORD).json()["key"], clock)
    row = TwoStepSignIn.objects.get()
    row.started_at -= two_step.timedelta(minutes=two_step.SETUP_MINUTES + 1)
    row.save()
    assert post(c, f"{URL}/two-step/confirm", code=p.code()).status_code == 409


def test_a_new_setup_cannot_replace_one_that_is_on(phone):
    before = TwoStepSignIn.objects.get().secret
    assert post(phone.home, f"{URL}/two-step/start", current_password=PASSWORD).status_code == 409
    assert TwoStepSignIn.objects.get().secret == before


def test_these_settings_need_a_sign_in(phone):
    for step in ("start", "confirm", "turn-off", "recovery-codes"):
        assert post(browser(), f"{URL}/two-step/{step}", current_password=PASSWORD, code="1").status_code == 403
    assert browser().get(URL).status_code == 403


# ------------------------------------------------------------------ signing in


def test_the_password_alone_is_not_enough(phone):
    c = browser()
    r = sign_in(c)
    assert (r.status_code, r.json()["code"]) == (400, "code_required")
    assert not signed_in(c) and "sessionid" not in c.cookies
    assert c.get("/api/proceedings").status_code == 403


@pytest.mark.parametrize("code", ["", "   ", None, [], {}, 0, "------"])
def test_an_empty_or_odd_code_never_signs_in(phone, code):
    c = browser()
    assert sign_in(c, code=code).status_code == 400
    assert not signed_in(c)


def test_a_code_without_the_right_password_says_nothing_about_the_code(phone):
    r = sign_in(browser(), "wrong", code=phone.code())
    assert r.json() == {"detail": "Incorrect username or password."}
    assert sign_in(browser(), code=phone.code()).status_code == 200  # and did not use it up


def test_a_right_code_signs_in_with_spaces_and_a_slightly_wrong_clock(phone, clock):
    code = phone.code(-1)
    c = browser()
    assert sign_in(c, code=f"{code[:3]} {code[3:]}").status_code == 200
    assert signed_in(c)
    clock.now += 120
    assert sign_in(browser(), code=phone.code(-2)).status_code == 400
    assert sign_in(browser(), code=phone.code(2)).status_code == 400
    assert sign_in(browser(), code=phone.code(1)).status_code == 200


def test_a_code_works_once_and_so_do_older_ones(phone):
    code, older = phone.code(), phone.code(-1)
    assert sign_in(browser(), code=code).status_code == 200
    assert sign_in(browser("192.0.2.77"), code=code).status_code == 400
    assert sign_in(browser("192.0.2.77"), code=older).status_code == 400


def test_the_code_that_finished_the_setup_cannot_sign_in(owner, clock):
    c = browser()
    sign_in(c)
    p = Phone(post(c, f"{URL}/two-step/start", current_password=PASSWORD).json()["key"], clock)
    assert post(c, f"{URL}/two-step/confirm", code=p.code()).status_code == 200
    assert sign_in(browser(), code=p.code()).status_code == 400


def test_recovery_codes_work_once_and_new_ones_replace_the_old(phone):
    assert len(set(phone.codes)) == 10
    assert sign_in(browser(), code=phone.codes[0].lower().replace("-", " ")).status_code == 200
    assert sign_in(browser(), code=phone.codes[0]).status_code == 400
    assert phone.home.get(URL).json()["two_step"]["recovery_left"] == 9
    assert AuditEvent.objects.filter(action=actions.TWO_STEP_RECOVERY).count() == 1
    r = post(phone.home, f"{URL}/two-step/recovery-codes", current_password=PASSWORD, code=phone.code())
    assert r["Cache-Control"] == "no-store"
    assert sign_in(browser(), code=phone.codes[1]).status_code == 400
    assert sign_in(browser(), code=r.json()["recovery_codes"][1]).status_code == 200


# ------------------------------------------------------------------ guessing


def test_wrong_codes_wait_for_the_whole_account_from_every_address(phone, clock):
    for n in range(5):
        assert sign_in(browser(f"198.51.100.{n}"), code=phone.wrong()).status_code == 400
    r = sign_in(browser("203.0.113.9"), code=phone.code())
    assert r.status_code == 429 and r.json()["code"] == "too_many_attempts" and r["Retry-After"] == "15"
    clock.now += 16
    assert sign_in(browser("203.0.113.9"), code=phone.code()).status_code == 200


def test_sending_the_password_alone_does_not_clear_the_count(phone):
    c = browser()
    for _ in range(5):
        assert sign_in(c, code=phone.wrong()).json()["code"] == "wrong_code"
        assert sign_in(c).json()["code"] == "code_required"
    assert sign_in(c, code=phone.wrong()).status_code == 429


def test_knowing_only_the_password_gives_a_browser_no_count_of_its_own(phone):
    """``home`` signed in before two-step sign-in was on: its cookie must not bring five more guesses."""
    for n in range(5):
        sign_in(browser(f"198.51.100.{n}"), code=phone.wrong())
    assert sign_in_wait.KNOWN_BROWSER_COOKIE in phone.home.cookies
    assert sign_in(phone.home, code=phone.wrong()).status_code == 429


def test_a_browser_that_passed_a_code_is_not_slowed_by_guesses_elsewhere(phone, clock):
    mine = browser()
    assert sign_in(mine, code=phone.code()).status_code == 200
    clock.now += 60
    for n in range(5):
        sign_in(browser(f"198.51.100.{n}"), code=phone.wrong())
    assert sign_in(browser("198.51.100.9"), code=phone.code()).status_code == 429
    assert sign_in(mine, code=phone.code()).status_code == 200


# ------------------------------------------------------------------ turning it off


def test_turning_it_off_needs_the_password_and_a_code(phone):
    url = f"{URL}/two-step/turn-off"
    assert post(phone.home, url, code=phone.code()).status_code == 400
    assert post(phone.home, url, current_password=PASSWORD).status_code == 400
    assert post(phone.home, url, current_password=PASSWORD, code=phone.wrong()).status_code == 400
    assert sign_in(browser()).json()["code"] == "code_required"
    assert post(phone.home, url, current_password=PASSWORD, code=phone.code()).status_code == 200
    assert not TwoStepSignIn.objects.exists() and not TwoStepRecoveryCode.objects.exists()
    assert sign_in(browser()).status_code == 200


def test_the_server_command_turns_it_off(phone, monkeypatch, capsys):
    monkeypatch.setattr("builtins.input", lambda _: "no")
    with pytest.raises(CommandError, match="Nothing was changed"):
        call_command("turn_off_two_step", "owner")
    with pytest.raises(CommandError, match="no account"):
        call_command("turn_off_two_step", "nobody", "--yes")
    assert sign_in(browser()).json()["code"] == "code_required"
    call_command("turn_off_two_step", "owner", "--yes")
    assert sign_in(browser()).status_code == 200
    event = AuditEvent.objects.get(action=actions.TWO_STEP_OFF)
    assert event.detail == {"by": "server command"}
    call_command("turn_off_two_step", "owner", "--yes")
    assert "already off" in capsys.readouterr().out


# ------------------------------------------------------------------ keeping the secret


def test_the_secret_and_codes_are_nowhere_in_plain_form(owner, clock, caplog):
    caplog.set_level(logging.DEBUG)
    c = browser()
    sign_in(c)
    key = post(c, f"{URL}/two-step/start", current_password=PASSWORD).json()["key"]
    p = Phone(key, clock)
    codes = post(c, f"{URL}/two-step/confirm", code=p.code()).json()["recovery_codes"]
    c.get(URL), sign_in(browser(), code=p.wrong()), sign_in(browser(), code=codes[0])
    row = TwoStepSignIn.objects.get()
    kept = " ".join([row.secret, caplog.text, str(c.get(URL).json()), str(c.get("/api/auth/session").json()),
                     *TwoStepRecoveryCode.objects.values_list("digest", flat=True),
                     *(str(e) for e in AuditEvent.objects.values_list("detail", "target_label"))])
    for secret in (key, key.replace(" ", ""), p.secret.hex(), codes[0], codes[0].replace("-", "")):
        assert secret not in kept


def test_nothing_of_it_is_synced(phone):
    for name in ("core.TwoStepSignIn", "core.TwoStepRecoveryCode", "core.SignInTimes", "cases.Membership"):
        assert registry.REGISTRY[name] == registry.LOCAL
    assert not SyncChange.objects.filter(table_name__startswith="core_twostep").exists()


def test_after_the_server_key_changed_a_recovery_code_still_works(phone, settings):
    settings.SECRET_KEY = "another-key-entirely"
    assert sign_in(browser(), code=phone.code()).status_code == 400
    c = browser()
    assert sign_in(c, code=phone.codes[3]).status_code == 200
    assert c.get(URL).json()["two_step"]["readable"] is False


# ------------------------------------------------------------------ who is never asked


def test_a_session_from_before_is_not_asked(phone):
    assert signed_in(phone.home) and phone.home.get("/api/proceedings").status_code == 200


def test_the_desktop_app_never_asks(phone, settings):
    """Even with a database that came from a server where it was on."""
    settings.CASEORG_MODE = "desktop"
    c = browser("127.0.0.1")
    assert sign_in(c).status_code == 200 and signed_in(c)
    assert c.get(URL).json()["available"] is False
    assert post(c, f"{URL}/two-step/start", current_password=PASSWORD).status_code == 409
    assert post(c, f"{URL}/two-step/confirm", code=phone.code()).status_code == 409


# ------------------------------------------------------------------ the person's other browsers


def test_each_change_signs_out_the_other_browsers_and_nobody_else(owner, clock, django_user_model):
    django_user_model.objects.create_user("colleague", password=PASSWORD)
    here, colleague = browser(), browser("192.0.2.50")
    sign_in(here)
    post(colleague, "/api/auth/login", username="colleague", password=PASSWORD)

    def elsewhere(**more):
        c = browser("192.0.2.99")
        assert sign_in(c, **more).status_code == 200 and signed_in(c)
        return c

    def change(step, **body):
        clock.now += 60  # a new code
        return post(here, f"{URL}/two-step/{step}", **body)

    def only_here(other):
        return not signed_in(other) and signed_in(here) and signed_in(colleague)

    other = elsewhere()
    p = Phone(change("start", current_password=PASSWORD).json()["key"], clock)
    assert change("confirm", code=p.wrong()).status_code == 400
    assert signed_in(other)  # nothing changed yet
    clock.now += 60
    assert change("confirm", code=p.code(2)).status_code == 200
    assert only_here(other)

    clock.now += 60
    other = elsewhere(code=p.code())
    codes = change("recovery-codes", current_password=PASSWORD, code=p.code(2)).json()["recovery_codes"]
    assert only_here(other)

    other = elsewhere(code=codes[0])
    assert change("turn-off", current_password=PASSWORD, code=codes[1]).status_code == 200
    assert only_here(other)

    other = elsewhere()
    new = "another-long-test-password"
    url = "/api/settings/account/password"
    assert post(here, url, current_password="wrong", new_password=new).status_code == 400
    assert signed_in(other)
    assert post(here, url, current_password=PASSWORD, new_password=new).status_code == 200
    assert only_here(other)


def test_the_server_command_signs_out_every_browser(phone):
    call_command("turn_off_two_step", "owner", "--yes")
    assert not signed_in(phone.home)


def test_a_paired_desktop_stays_connected(phone):
    code = post(phone.home, "/api/settings/sync/pairing-codes", device_name="Laptop").json()["code"]
    paired = post(browser(), "/api/sync/v1/pair", pairing_code=code, replica_uuid=str(uuid.uuid4()), device_name="Laptop")
    laptop = browser()
    laptop.credentials(HTTP_AUTHORIZATION=f"Bearer {paired.json()['device_token']}")
    assert post(laptop, "/api/sync/v1/hello").status_code == 200
    assert post(phone.home, f"{URL}/two-step/turn-off", current_password=PASSWORD, code=phone.code()).status_code == 200
    assert post(laptop, "/api/sync/v1/hello").status_code == 200
