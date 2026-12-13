"""No raw error pages: a database restart is retried or answered 503; a bug answers a plain message with a
reference saved to the error log (without the error's words). Synthetic data only."""

import json
import secrets

import pytest
from django.contrib.auth import get_user_model
from django.test import Client, override_settings

from caseorg_core.platform import resilience
from caseorg_core.platform import resilience_test_urls as urls

pytestmark = pytest.mark.django_db


@pytest.fixture
def log_path(tmp_path, settings, monkeypatch):
    settings.ERROR_LOG_PATH = str(tmp_path / "errors.jsonl")
    monkeypatch.setattr(resilience, "RETRY_PAUSE_S", 0)
    monkeypatch.setattr(resilience, "_last_outage_record", [-1e9])
    urls.CALLS["flaky"] = 0
    return tmp_path / "errors.jsonl"


def client():
    return Client(raise_request_exception=False)


@override_settings(ROOT_URLCONF="caseorg_core.platform.resilience_test_urls", DEBUG=False)
def test_a_bug_answers_a_plain_message_with_a_reference(log_path):
    r = client().get("/api/test/boom")
    assert r.status_code == 500
    body = r.json()
    assert body["code"] == "server_error" and body["reference"].startswith("E-")
    assert "Traceback" not in r.content.decode() and "private words" not in r.content.decode()
    entry = json.loads(log_path.read_text().splitlines()[-1])
    assert entry["reference"] == body["reference"] and entry["error"] == "RuntimeError"
    assert entry["path"] == "/api/test/boom" and entry["where"].startswith("caseorg_core/platform/")
    assert "private words" not in log_path.read_text()


@override_settings(ROOT_URLCONF="caseorg_core.platform.resilience_test_urls", DEBUG=False)
def test_a_page_never_shows_djangos_error_page(log_path):
    r = client().get("/page/boom", HTTP_ACCEPT="text/html")
    assert r.status_code == 500
    html = r.content.decode()
    assert "Something went wrong" in html and "Reference E-" in html and "Traceback" not in html


@override_settings(ROOT_URLCONF="caseorg_core.platform.resilience_test_urls", DEBUG=False)
def test_a_read_is_tried_again_when_the_database_was_restarting(log_path):
    r = client().get("/api/test/flaky")
    assert r.status_code == 200 and r.json() == {"ok": True, "calls": 2}


@override_settings(ROOT_URLCONF="caseorg_core.platform.resilience_test_urls", DEBUG=False)
def test_database_away_answers_503_reconnecting(log_path):
    r = client().get("/api/test/down")
    assert r.status_code == 503 and r["Retry-After"] == "2"
    assert r.json()["code"] == "database_unavailable"
    # A change is never sent twice: it is answered 503 at once.
    urls.CALLS["flaky"] = 0
    r = client().post("/api/test/flaky")
    assert r.status_code == 503 and urls.CALLS["flaky"] == 1


def test_ready_and_diagnostics(log_path):
    assert client().get("/api/health/ready").json() == {"ok": True}
    resilience.record("server_error", None, RuntimeError("x"))
    User = get_user_model()
    password = secrets.token_urlsafe()
    User.objects.create_user("plain", password=password)
    User.objects.create_user("boss", password=password, is_staff=True)
    c = Client()
    assert c.login(username="plain", password=password)
    assert c.get("/api/settings/diagnostics").status_code == 403
    c = Client()
    assert c.login(username="boss", password=password)
    body = c.get("/api/settings/diagnostics").json()
    assert body["database_ok"] is True and body["errors"][0]["kind"] == "server_error"


def test_cause_chain_is_recognised():
    from django.db.utils import OperationalError

    try:
        try:
            raise OperationalError("Connection refused")
        except OperationalError:
            raise AttributeError("'SessionStore' object has no attribute '_session_cache'")
    except AttributeError as exc:
        assert resilience.is_database_unavailable(exc)
    assert not resilience.is_database_unavailable(RuntimeError("x"))


@override_settings(ROOT_URLCONF="caseorg_core.platform.resilience_test_urls", DEBUG=True)
def test_database_away_is_503_even_with_debug_pages_on(log_path):
    r = client().get("/api/test/down", HTTP_ACCEPT="application/json")
    assert r.status_code == 503 and r.json()["code"] == "database_unavailable"


@override_settings(ROOT_URLCONF="caseorg_core.platform.resilience_test_urls", DEBUG=False)
def test_an_outage_is_logged_once_not_per_request(log_path):
    for _ in range(5):
        assert client().get("/api/test/down").status_code == 503
    assert len(log_path.read_text().splitlines()) == 1


def test_ready_needs_no_session(log_path, monkeypatch):
    """The reconnect check is answered before the session middleware (which needs the database)."""
    from django.contrib.sessions.backends import db as session_db

    def broken(self, *a, **k):
        raise AssertionError("the session was loaded")

    monkeypatch.setattr(session_db.SessionStore, "load", broken)
    c = client()
    c.cookies["sessionid"] = "abc123abc123abc123abc123abc123ab"
    assert c.get("/api/health/ready").status_code == 200
