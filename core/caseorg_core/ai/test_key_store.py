"""AI keys kept in the desktop's keychain. A fake helper program stands in for the app: no real keychain is used."""

from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
from types import SimpleNamespace

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from caseorg_core.ai.models import AgentRun, AiProfile, AiQuestion
from caseorg_core.ai.services import agent_launch, agent_registry, agent_runner, key_store, providers
from caseorg_core.audit.models import AuditEvent
from caseorg_core.cases.models import Proceeding

pytestmark = pytest.mark.django_db

KEY = "sk-synthetic-saved-key"

FAKE_HELPER = """#!{python}
import json, os, pathlib, sys, time
folder = pathlib.Path({folder!r})
request = json.loads(sys.stdin.read())
with open(folder / "calls", "a") as log:
    log.write(json.dumps({{"argv": sys.argv[1:], "env": sorted(os.environ), "op": request["op"]}}) + "\\n")
fault = (folder / "fault").read_text() if (folder / "fault").exists() else ""
if fault == "hang":
    time.sleep(30)
if fault == "garbage":
    print("not json " + request.get("key", "")); sys.exit(3)
if fault and request["op"] != "list":
    print(json.dumps({{"ok": False, "error": fault}})); sys.exit()
store = folder / "store"
keys = json.loads(store.read_text()) if store.exists() else {{}}
answer = {{"ok": True}}
if request["op"] == "list":
    answer["names"] = list(keys)
elif request["op"] == "get":
    answer["key"] = keys.get(request["name"])
elif request["op"] == "set":
    keys[request["name"]] = request["key"]
elif request["op"] == "remove":
    keys.pop(request["name"], None)
store.write_text(json.dumps(keys))
print(json.dumps(answer))
"""


@pytest.fixture(autouse=True)
def no_keys_in_the_environment(monkeypatch):
    for name in ("OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GEMINI_API_KEY", key_store.HELPER_VAR):
        monkeypatch.delenv(name, raising=False)
    key_store.forget_cached_names()
    yield
    key_store.forget_cached_names()


@pytest.fixture
def keychain(tmp_path, monkeypatch, settings):
    """The desktop app with a fake key helper."""
    helper = tmp_path / "helper"
    helper.write_text(FAKE_HELPER.format(python=sys.executable, folder=str(tmp_path)), encoding="utf-8")
    os.chmod(helper, 0o755)
    settings.CASEORG_MODE = "desktop"
    monkeypatch.setenv(key_store.HELPER_VAR, str(helper))
    monkeypatch.setattr(key_store, "PLATFORM", "darwin")

    def calls():
        log = tmp_path / "calls"
        return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []

    return SimpleNamespace(fault=lambda name: (tmp_path / "fault").write_text(name), calls=calls,
                           keys=lambda: json.loads((tmp_path / "store").read_text()))


def _client(**kwargs):
    user = get_user_model().objects.create_user("key-user", password="synthetic-pass-123", **kwargs)
    client = APIClient()
    client.force_authenticate(user)
    return client


@pytest.fixture
def staff():
    return _client(is_staff=True)


def _profile(**kwargs):
    return AiProfile.objects.create(**{"name": "Hosted", "kind": "openai", "model_id": "fake", **kwargs})


def test_save_replace_and_remove_a_provider_key(keychain, staff, caplog):
    caplog.set_level(logging.DEBUG)
    profile = _profile()
    url = f"/api/ai/profiles/{profile.id}/key"
    before = staff.get("/api/ai/profiles").json()[0]
    assert before["has_api_key"] is False and before["key"]["can_save"] is True

    saved = staff.put(url, {"key": f"  {KEY}\n"}, format="json")
    assert saved.status_code == 200, saved.content
    assert saved.json()["has_api_key"] is True
    assert saved.json()["key"]["source"] == "saved"
    assert keychain.keys() == {"provider:OPENAI_API_KEY": KEY}
    assert staff.put(url, {"key": "sk-synthetic-second"}, format="json").status_code == 200
    assert keychain.keys() == {"provider:OPENAI_API_KEY": "sk-synthetic-second"}
    listed = staff.get("/api/ai/profiles")
    removed = staff.delete(url)
    assert removed.json()["has_api_key"] is False and keychain.keys() == {}

    # The key is in no answer, audit record, database row, log or command line.
    events = list(AuditEvent.objects.order_by("id"))
    assert [e.detail["change"] for e in events] == ["key_saved", "key_saved", "key_removed"]
    seen = [saved.content.decode(), listed.content.decode(), removed.content.decode(), caplog.text,
            str([(e.detail, e.target_label) for e in events]), str(list(AiProfile.objects.values())),
            str(keychain.calls())]
    assert not [text for text in seen if "sk-synthetic" in text]
    assert {tuple(call["argv"]) for call in keychain.calls()} == {("--key-store",)}
    assert not any("DJANGO" in name or "POSTGRES" in name for call in keychain.calls() for name in call["env"])


def test_environment_variable_comes_first(keychain, staff, monkeypatch):
    profile = _profile(api_key_env="SYNTH_KEY")
    key_store.save("provider:SYNTH_KEY", KEY)
    assert providers.OpenAiAdapter()._get_key(profile) == KEY
    assert "keychain" in providers.OpenAiAdapter().probe(profile)["detail"]
    monkeypatch.setenv("SYNTH_KEY", "from-environment")
    asked = len(keychain.calls())
    assert providers.OpenAiAdapter()._get_key(profile) == "from-environment"
    assert len(keychain.calls()) == asked  # not even asked
    state = staff.get("/api/ai/profiles").json()[0]["key"]
    assert (state["source"], state["saved"]) == ("environment", True)


def test_a_provider_without_a_key_name_never_asks(keychain, staff):
    profile = _profile(kind="openai_compatible", base_url="http://127.0.0.1:9", destination="local_ai")
    assert providers._resolve_key(profile) == ("", "")
    assert keychain.calls() == []
    refused = staff.put(f"/api/ai/profiles/{profile.id}/key", {"key": KEY}, format="json")
    assert refused.status_code == 400 and "name" in refused.json()["detail"]


def test_server_and_other_systems_say_why(staff, settings, monkeypatch):
    profile = _profile()
    settings.CASEORG_MODE = "server"
    monkeypatch.setenv(key_store.HELPER_VAR, "/nonexistent")  # never used by a server
    refused = staff.put(f"/api/ai/profiles/{profile.id}/key", {"key": KEY}, format="json")
    assert refused.status_code == 409 and "environment variables only" in refused.json()["detail"]
    assert KEY not in refused.content.decode()
    with pytest.raises(providers.ProviderError, match="'OPENAI_API_KEY'.$"):
        providers.OpenAiAdapter()._get_key(profile)
    monkeypatch.setenv("OPENAI_API_KEY", "from-environment")
    assert staff.get("/api/ai/profiles").json()[0]["has_api_key"] is True

    settings.CASEORG_MODE = "desktop"
    monkeypatch.delenv(key_store.HELPER_VAR)
    assert "only in the installed" in staff.get("/api/ai/profiles").json()[0]["key"]["why_not"]


@pytest.mark.parametrize(("fault", "words"), [("locked", "locked"), ("refused", "save the key again"),
                                              ("garbage", "could not be used"), ("hang", "did not answer in time")])
def test_keychain_trouble_is_a_plain_message(keychain, staff, monkeypatch, caplog, fault, words):
    profile = _profile()
    keychain.fault(fault)
    monkeypatch.setattr(key_store, "TIME_LIMIT_S", 1.0)
    with pytest.raises(providers.ProviderError, match=words) as caught:
        providers.OpenAiAdapter()._get_key(profile)
    assert caught.value.status_code == AiQuestion.Status.AUTH_ERROR
    refused = staff.put(f"/api/ai/profiles/{profile.id}/key", {"key": KEY}, format="json")
    assert refused.status_code == 400 and words in refused.json()["detail"]
    assert KEY not in caplog.text + refused.content.decode()
    assert staff.get("/api/ai/profiles").status_code == 200


def test_bad_keys_are_not_saved_or_repeated(keychain, staff):
    url = f"/api/ai/profiles/{_profile().id}/key"
    for bad in ("", "  ", "two words", "line\nbreak", "ключ", "x" * 5000, 5, None):
        refused = staff.put(url, {"key": bad}, format="json")
        assert refused.status_code == 400, bad
        assert not str(bad or "").strip() or str(bad) not in refused.json()["detail"]
    assert "set" not in [call["op"] for call in keychain.calls()]


def test_only_people_who_manage_ai_settings(keychain):
    get_user_model().objects.create_user("someone-else", password="synthetic-pass-123", is_staff=True)
    client = _client()
    profile = _profile()
    for url in (f"/api/ai/profiles/{profile.id}/key", "/api/ai/agents/claude/key"):
        assert client.put(url, {"key": KEY}, format="json").status_code == 403
        assert client.delete(url).status_code == 403
    assert keychain.calls() == []


def test_a_key_is_removed_with_its_last_provider(keychain, staff):
    first, second = _profile(), _profile(name="Second")
    key_store.save("provider:OPENAI_API_KEY", KEY)
    assert staff.delete(f"/api/ai/profiles/{first.id}").status_code == 200
    assert keychain.keys()  # the second still uses it
    assert staff.patch(f"/api/ai/profiles/{second.id}", {"api_key_env": "OTHER_KEY"}, format="json").status_code == 200
    assert keychain.keys() == {}


def test_agent_key_is_separate_and_reaches_only_the_child_environment(keychain, staff, monkeypatch):
    _profile()
    saved = staff.put("/api/ai/agents/codex/key", {"key": KEY}, format="json")
    assert saved.status_code == 200 and saved.json()["key"]["source"] == "saved"
    assert KEY not in saved.content.decode()
    assert agent_registry.has_api_key("codex") and not agent_registry.has_api_key("claude")
    assert staff.get("/api/ai/profiles").json()[0]["has_api_key"] is False

    codex, claude = agent_registry.get_agent_entry("codex"), agent_registry.get_agent_entry("claude")
    child: dict[str, str] = {}
    assert agent_runner._add_api_key(child, codex) == KEY
    assert child == {"OPENAI_API_KEY": KEY, "CODEX_API_KEY": KEY}
    child = {}
    assert agent_runner._add_api_key(child, claude) == "" and child == {}
    monkeypatch.setenv("OPENAI_API_KEY", "from-environment")
    agent_runner._add_api_key(child, codex)
    assert child == {"OPENAI_API_KEY": "from-environment"}
    assert agent_runner._redact_token(f"key {KEY} token abc", "abc", KEY) == "key [REDACTED] token [REDACTED]"

    # The older sign-in would write the key into the agent's folder.
    refused = staff.post("/api/ai/agents/codex/login", {"api_key": KEY}, format="json")
    assert refused.status_code == 409 and KEY not in refused.content.decode()


def test_a_run_uses_the_saved_key_and_keeps_it_out_of_the_transcript(keychain, tmp_path, monkeypatch):
    key_store.save("agent:claude", KEY)
    user = get_user_model().objects.create_user("run-user", password="synthetic-pass-123")
    case = Proceeding.objects.create(code="C-KEYS", title="Synthetic case")
    cli = tmp_path / "claude"
    cli.write_text(f"#!{sys.executable}\nimport json, os\n"
                   "print(json.dumps({'type': 'result', 'result': 'saw ' + os.environ['ANTHROPIC_API_KEY']}))\n")
    os.chmod(cli, 0o755)
    monkeypatch.setattr(agent_runner.agent_runtime, "prepare_run_scratch", lambda run_id: tmp_path)
    monkeypatch.setattr(agent_runner.agent_runtime, "cleanup_run_scratch", lambda *a, **kw: None)
    spec = {"env": {}, "wrapper": [], "flags": [], "cwd": str(tmp_path),
            "effective_capabilities": {"enforced_by": "cli-flags"}}
    monkeypatch.setattr(agent_runner.agent_runtime, "build_cli_launch_spec", lambda *a, **kw: spec)
    started: list[list[str]] = []
    popen = subprocess.Popen

    def record(argv, *args, **kwargs):
        started.append([str(part) for part in argv])
        return popen(argv, *args, **kwargs)

    monkeypatch.setattr(subprocess, "Popen", record)

    def run(run_id, **kwargs):
        made = AgentRun.objects.create(run_id=run_id, proceeding=case, user=user, agent_id="claude",
                                       prompt="Synthetic", enforced_by="cli-flags", **kwargs)
        agent_runner.run_agent_task(made.pk, binary_override=str(cli))
        made.refresh_from_db()
        return made

    done = run("run-key")
    assert done.status == AgentRun.Status.COMPLETED, done.error_detail
    assert done.final_answer == "saw [REDACTED]"
    assert KEY not in str(list(done.events.values())) + str(started)

    keychain.fault("locked")
    started.clear()
    failed = run("run-locked")
    assert failed.status == AgentRun.Status.FAILED and "keychain is locked" in failed.error_detail
    assert str(cli) not in [argv[0] for argv in started]
    assert failed.mcp_token.revoked_at is not None


def test_an_agent_may_not_run_the_key_helper(keychain, tmp_path):
    dirs = {name: tmp_path for name in ("home", "tmp", "npm_cache", "xdg_cache")}
    text = agent_launch._write_macos_seatbelt_profile(tmp_path, "r", dirs, tmp_path).read_text()
    assert f'(deny process-exec (literal "{os.path.realpath(os.environ[key_store.HELPER_VAR])}"))' in text


@pytest.mark.parametrize(("platform", "place", "locked"), [
    ("darwin", "this Mac's keychain", "Keychain Access"), ("win32", "Windows Credential Manager", "Credential Manager"),
    ("linux", "this computer's keyring", "keyring is locked")])
def test_each_system_names_its_own_store(monkeypatch, platform, place, locked):
    monkeypatch.setattr(key_store, "PLATFORM", platform)
    assert key_store.place() == place
    assert locked in key_store._message("locked")
    assert key_store.state("", "")["save_again_after_update"] is (platform == "darwin")
