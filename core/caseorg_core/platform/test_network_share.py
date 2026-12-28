"""The desktop app's share process: what it refuses, what it leaves alone, and that nothing changes without it."""

import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
import uuid
from pathlib import Path

import pytest
from django.test import RequestFactory
from django.urls import get_resolver, resolve
from django.urls.resolvers import RoutePattern, URLResolver
from rest_framework.test import APIClient

from caseorg_core.ai import mcp_http
from caseorg_core.audit import actions
from caseorg_core.audit.models import AuditEvent
from caseorg_core.platform import desktop_config, desktop_server, network_share, setup_views, sign_in_wait
from caseorg_core.platform.loopback import is_loopback_request
from caseorg_core.platform.models import TwoStepSignIn

PASSWORD = "a-long-test-password"
HOST_ONLY = {"detail": "Do this on the computer that shares its app.", "code": "host_only"}
MIDDLEWARE = "caseorg_core.platform.network_share.NetworkShareMiddleware"
METHODS = ("GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS")
SAMPLES = {"int": "1", "str": "x", "slug": "x", "uuid": str(uuid.UUID(int=1))}

WHOLLY_CLOSED = ("/mcp", "/api/setup", "/api/sync/", "/api/settings/", "/api/chats/import-path",
                 "/api/chats/import-folder", "/api/chats/import-purview")
OPEN_SETTINGS = {"/api/settings/list-preferences": METHODS, "/api/settings/date-format": METHODS,
                 "/api/settings/backups": ("GET", "HEAD"), "/api/settings/updates": ("GET", "HEAD"),
                 "/api/settings/ai-agents": ("GET", "HEAD")}
MAIL = "/api/correspondence/accounts"
CALENDAR = "/api/calendar/accounts"
MAIL_CLOSED = {MAIL: ("POST",), f"{MAIL}/1": ("GET", "PATCH", "DELETE"), f"{MAIL}/1/graph-sign-in": ("GET", "POST"),
               "/api/correspondence/receipt-settings": ("PATCH", "PUT", "POST"),
               CALENDAR: ("POST",), f"{CALENDAR}/1": ("GET", "PATCH", "DELETE")}
READABLE_AI = {"/api/ai/profiles", "/api/ai/agents/registry", "/api/ai/mcp-tokens"}


def _paths(patterns=None, before="/"):
    """One real path for every route of the app."""
    for entry in get_resolver().url_patterns if patterns is None else patterns:
        if not isinstance(entry.pattern, RoutePattern):
            continue  # the web app's own pages
        route = before + str(entry.pattern)
        if isinstance(entry, URLResolver):
            yield from _paths(entry.url_patterns, route)
            continue
        for name, converter in entry.pattern.converters.items():
            kind = type(converter).__name__.removesuffix("Converter").lower().replace("string", "str")
            route = route.replace(f"<{kind}:{name}>", SAMPLES[kind])
        assert "<" not in route and resolve(route)
        yield route


@pytest.fixture
def shared(settings):
    settings.CASEORG_MODE = "desktop"
    settings.CASEORG_NETWORK_SHARE = True
    settings.MIDDLEWARE = [MIDDLEWARE, *settings.MIDDLEWARE]
    return settings


@pytest.fixture
def owner(django_user_model):
    return django_user_model.objects.create_superuser("owner", password=PASSWORD)


def sign_in(**extra):
    client = APIClient()
    answer = client.post("/api/auth/login", {"username": "owner", "password": PASSWORD}, format="json", **extra)
    return client, answer


# ------------------------------------------------------------------ what is closed


@pytest.mark.django_db
def test_every_route_under_a_closed_prefix_is_refused_for_the_signed_in_owner(shared, owner):
    client = APIClient()
    client.force_login(owner)
    closed = 0
    for path in _paths():
        if path.startswith(WHOLLY_CLOSED):
            methods = [m for m in METHODS if m not in OPEN_SETTINGS.get(path, ())]
        elif path.startswith("/api/ai/"):
            methods = [m for m in METHODS if not (path in READABLE_AI and m in ("GET", "HEAD"))]
        elif path in MAIL_CLOSED:
            methods = MAIL_CLOSED[path]
        else:
            continue
        for method in methods:
            answer = client.generic(method, path)
            assert answer.status_code == 403, (method, path)
            if method != "HEAD":
                assert answer.json() == HOST_ONLY, (method, path)
            assert answer["X-Content-Type-Options"] == "nosniff"
            closed += 1
    assert closed > 300


def test_every_other_route_is_left_alone():
    others = [p for p in _paths() if not p.startswith((*WHOLLY_CLOSED, "/api/ai/"))]
    assert len(others) > 300 and MAIL_CLOSED.keys() <= set(others)
    # An endpoint of its own kind that is new under the mail accounts fails here: open or close it on purpose.
    assert [p for p in others if p not in MAIL_CLOSED for m in ("GET", "POST") if network_share.is_host_only(p, m)
            and not (m == "POST" and p in (f"{MAIL}/1/folders", f"{MAIL}/1/archived", f"{CALENDAR}/1/calendars"))] == []


def test_calendars_that_are_set_up_can_be_read_and_synced():
    assert not network_share.is_host_only(CALENDAR, "GET") and not network_share.is_host_only(f"{CALENDAR}/7/sync-all", "POST")
    assert not network_share.is_host_only(f"{CALENDAR}/7/calendars", "GET")
    assert network_share.is_host_only(CALENDAR, "POST") and network_share.is_host_only(f"{CALENDAR}/7", "GET")


def test_mail_that_is_set_up_can_be_read_and_synced():
    for path in (MAIL, f"{MAIL}/7/folders", f"{MAIL}/7/archived", "/api/correspondence/receipt-settings"):
        assert not network_share.is_host_only(path, "GET")
    for step in ("test", "preview", "import", "sync", "sync-all"):
        assert not network_share.is_host_only(f"{MAIL}/7/{step}", "POST")
    for path in (f"{MAIL}/7", f"{MAIL}/7/graph-sign-in", f"{MAIL}/7/new", f"{MAIL}/7/sync/more"):
        assert network_share.is_host_only(path, "POST")


@pytest.mark.parametrize("path", [
    "/api/settings", "/api/settings/", "/api/settings/added-next-year", "/api/settings/added/next/year",
    "//api/settings/account", "/api//settings/account", "/api/settings//account/", "/api/settings/backups/run",
    "/api/settings/list-preferences/more", "/api/settings/date-format/x", "/api/sync/v2/new", "/api/setup/",
    "/api/ai/new-thing", "/api/ai/profiles/1", "/mcp/", "//mcp", "/mcp/x", "/api/chats/import-path/",
])
def test_other_spellings_and_later_endpoints_are_closed(path):
    assert network_share.is_host_only(path, "GET") and network_share.is_host_only(path, "POST")


@pytest.mark.django_db
def test_encoded_and_doubled_paths_are_refused(shared, owner):
    client = APIClient()
    client.force_login(owner)
    for path in ("/api/%73ettings/account", "/%61pi/settings/account", "/api%2Fsettings%2Faccount",
                 "/api//settings/account", "/api/settings/account/", "/api/settings/%62ackups/run"):
        assert client.get(path).json() == HOST_ONLY, path


def test_a_case_named_like_a_closed_part_stays_open():
    for path in ("/api/proceedings/settings", "/api/proceedings/sync/evidence", "/settings/backups", "/setup",
                 "/api/settings-like", "/api/time-zone"):
        assert not network_share.is_host_only(path, "POST")


# ------------------------------------------------------------------ what still works


@pytest.mark.django_db
def test_the_owner_signs_in_and_works_as_usual(shared, owner):
    client, answer = sign_in(HTTP_X_REAL_IP="203.0.113.9", REMOTE_ADDR="127.0.0.1")
    assert answer.status_code == 200
    for path in ("/api/auth/session", "/api/proceedings", "/api/people", "/api/inbox", "/api/tags", "/api/time-zone",
                 "/api/document-types", "/api/settings/list-preferences", "/api/settings/date-format",
                 "/api/settings/backups", "/api/settings/updates",
                 "/api/correspondence/accounts", "/api/correspondence/receipt-settings", "/api/ai/profiles", "/api/health/ready"):
        assert client.get(path).status_code == 200, path
    assert client.patch("/api/settings/date-format", {"date_format": "nonsense"}, format="json").status_code == 400
    assert client.get("/api/meta").json()["shared"] is True
    assert client.post("/api/auth/logout").status_code == 200
    row = AuditEvent.objects.get(action=actions.SIGN_IN)
    assert row.detail == {"shared": True} and row.ip is None
    assert AuditEvent.objects.get(action=actions.SIGN_OUT).detail == {"shared": True}


# ------------------------------------------------------------------ every request comes from another computer


def test_no_request_counts_as_local_whatever_it_or_the_environment_says(shared, monkeypatch):
    monkeypatch.setenv("CASEORG_SETUP_ALLOW_REMOTE", "1")
    shared.MCP_HTTP_ALLOW_REMOTE = True
    for headers in ({}, {"HTTP_X_FORWARDED_FOR": "127.0.0.1"}, {"REMOTE_ADDR": "::1"}):
        request = RequestFactory().get("/", **headers)
        assert not is_loopback_request(request)
        assert not setup_views.is_setup_request_allowed(request)
    assert not mcp_http.is_remote_allowed()


@pytest.mark.django_db
def test_wrong_passwords_wait_without_slowing_down_this_computer(shared, owner):
    for _ in range(sign_in_wait.ADDRESS.free):
        wrong = APIClient().post("/api/auth/login", {"username": "someone", "password": "no"}, format="json")
        assert wrong.status_code == 400
    # A header cannot make it another caller.
    assert sign_in(HTTP_X_REAL_IP="203.0.113.77")[1].status_code == 429
    assert AuditEvent.objects.filter(action=actions.SIGN_IN_FAILED, detail={"shared": True}).exists()
    shared.CASEORG_NETWORK_SHARE = False
    shared.MIDDLEWARE = shared.MIDDLEWARE[1:]
    assert sign_in()[1].status_code == 200


@pytest.mark.django_db
def test_session_limits_and_two_step_apply_only_when_shared(shared, owner):
    client, _ = sign_in()
    assert client.get("/api/auth/session").json()["limits"]["ends_in"] > 0
    TwoStepSignIn.objects.create(user=owner, secret="unreadable", enabled_at="2026-01-01T00:00:00Z",
                                 started_at="2026-01-01T00:00:00Z")
    assert sign_in()[1].json()["code"] == "code_required"
    shared.CASEORG_NETWORK_SHARE = False
    shared.MIDDLEWARE = shared.MIDDLEWARE[1:]
    client, answer = sign_in()
    assert answer.status_code == 200
    assert client.get("/api/auth/session").json()["limits"] is None


# ------------------------------------------------------------------ settings


def test_only_the_desktop_app_can_share():
    on = desktop_config.resolve_network_share
    assert on({"CASEORG_NETWORK_SHARE": "1", "CASEORG_MODE": "desktop"})
    assert not on({"CASEORG_NETWORK_SHARE": "1", "CASEORG_MODE": "server"})
    assert not on({"CASEORG_NETWORK_SHARE": "1"})
    assert not on({"CASEORG_NETWORK_SHARE": "0", "CASEORG_MODE": "desktop"})
    assert not on({"CASEORG_MODE": "desktop"})


def _env(**more):
    left_out = ("CASEORG_NETWORK_SHARE", "AGENT_MCP_URL", "PUBLIC_URL")
    return {**{k: v for k, v in os.environ.items() if k not in left_out}, "CASEORG_MODE": "desktop",
            "CASEORG_EDITION": "desktop", **more}


def _settings(**env):
    names = ["MIDDLEWARE", "ALLOWED_HOSTS", "CSRF_TRUSTED_ORIGINS", "PUBLIC_URL", "MCP_HTTP_ALLOW_REMOTE", "DEBUG",
             "SECURE_PROXY_SSL_HEADER", "CASEORG_NETWORK_SHARE"]
    code = f"import json, config.settings as s; print(json.dumps({{n: getattr(s, n, None) for n in {names}}}))"
    done = subprocess.run([sys.executable, "-c", code], env=_env(**env), capture_output=True, text=True, check=True)
    return json.loads(done.stdout)


def test_an_inherited_environment_opens_nothing():
    inherited = {"DJANGO_ALLOWED_HOSTS": "*", "DJANGO_CSRF_TRUSTED_ORIGINS": "https://evil.example", "DJANGO_DEBUG": "1",
                 "PUBLIC_URL": "https://cases.example", "MCP_HTTP_ALLOW_REMOTE": "1"}
    alone, share = _settings(**inherited), _settings(**inherited, CASEORG_NETWORK_SHARE="1")
    assert share == {"MIDDLEWARE": [MIDDLEWARE, *alone["MIDDLEWARE"]], "ALLOWED_HOSTS": ["127.0.0.1", "localhost"],
                     "CSRF_TRUSTED_ORIGINS": [], "PUBLIC_URL": "", "MCP_HTTP_ALLOW_REMOTE": False, "DEBUG": False,
                     "SECURE_PROXY_SSL_HEADER": None, "CASEORG_NETWORK_SHARE": True}
    assert MIDDLEWARE not in alone["MIDDLEWARE"] and alone["ALLOWED_HOSTS"] == ["*"]
    assert alone["MCP_HTTP_ALLOW_REMOTE"] is True and alone["CASEORG_NETWORK_SHARE"] is False


def test_the_share_process_trusts_only_itself_and_leaves_the_agent_address(shared, monkeypatch):
    monkeypatch.delenv("AGENT_MCP_URL", raising=False)
    shared.ALLOWED_HOSTS, shared.CSRF_TRUSTED_ORIGINS, shared.AGENT_MCP_URL = [], [], "http://127.0.0.1:1/mcp"
    desktop_server.configure_runtime_origins(4567, allow_origins=["tauri://localhost"])
    assert shared.CSRF_TRUSTED_ORIGINS == ["http://127.0.0.1:4567", "http://localhost:4567"]
    assert shared.AGENT_MCP_URL == "http://127.0.0.1:1/mcp"


# ------------------------------------------------------------------ two servers side by side


def _status(url):
    try:
        with urllib.request.urlopen(url, timeout=30) as answer:
            return answer.status, json.loads(answer.read())
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read())


def test_both_servers_run_side_by_side_and_end_with_the_app():
    backend = Path(sys.modules["config"].__path__[0]).parent
    app = subprocess.Popen([sys.executable, "-c", "input()"], stdin=subprocess.PIPE)
    servers = []
    try:
        for more in ({}, {"CASEORG_NETWORK_SHARE": "1"}):
            servers.append(subprocess.Popen(
                [sys.executable, "manage.py", "serve_desktop", "--port", "0"], cwd=backend, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, text=True, env=_env(CASEORG_PARENT_PID=str(app.pid), **more)))
        main, share = (json.loads(s.stdout.readline())["url"] for s in servers)
        assert main != share
        assert _status(f"{main}/api/meta")[1]["shared"] is False
        assert _status(f"{share}/api/meta")[1]["shared"] is True
        assert _status(f"{main}/mcp")[0] == 405
        for path in ("/mcp", "//mcp", "/api/setup", "/api//settings/account", "/api%2fsettings/account"):
            assert _status(share + path) == (403, HOST_ONLY), path
        app.communicate(b"\n", timeout=10)
        assert [s.wait(timeout=20) for s in servers] == [0, 0]
    finally:
        for process in (app, *servers):
            process.kill()
            process.wait()
