"""Tests for AI agent runtime tool confinement, isolated storage inspection, and cleanup."""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest
from django.contrib.auth import get_user_model
from django_q.models import Schedule
from rest_framework.test import APIClient

from caseorg_core.ai.models import AgentRuntimeConfig
from caseorg_core.ai.services import agent_launch, agent_runtime

pytestmark = pytest.mark.django_db


def _authed_client() -> APIClient:
    User = get_user_model()
    user = User.objects.create_user(username="agent_qa_user", password="test-password-123")
    client = APIClient()
    client.force_authenticate(user=user)
    return client


def _write(path: Path, data: bytes, *, age_days: int = 0) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    if age_days > 0:
        ts = time.time() - (age_days * 86400)
        os.utime(path, (ts, ts))


def test_launch_spec_defaults_to_mcp_only_and_scrubs_secrets(settings, tmp_path, monkeypatch):
    settings.AGENT_DATA_DIR = tmp_path / "agents"
    monkeypatch.setattr(agent_launch, "landlock_abi", lambda: 8)
    monkeypatch.setenv("DJANGO_SECRET_KEY", "super-secret-value")
    monkeypatch.setenv("POSTGRES_PASSWORD", "db-secret-value")

    scratch = agent_runtime.create_run_scratch("run-101")
    # Even if a caller asks for file tools + web search, policy defaults clamp them off.
    spec = agent_runtime.build_cli_launch_spec(
        "claude",
        "run-101",
        scratch_dir=scratch,
        allow_file_tools=True,
        allow_web_search=True,
    )
    assert spec["effective_capabilities"] == {
        "mcp_only": True,
        "scratch_file_tools": False,
        "web_search": False,
        "persist_session": False,
        "enforced_by": "os-sandbox",
    }
    assert "DJANGO_SECRET_KEY" not in spec["env"]
    assert "POSTGRES_PASSWORD" not in spec["env"]
    assert spec["env"]["CLAUDE_CONFIG_DIR"].startswith(str(settings.AGENT_DATA_DIR))
    assert spec["env"]["CLAUDE_CODE_SKIP_PROMPT_HISTORY"] == "1"
    assert "--no-session-persistence" in spec["flags"]
    assert spec["flags"][spec["flags"].index("--tools") + 1] == ""
    assert "Bash,WebFetch" in spec["flags"]

    freed = agent_runtime.cleanup_run_scratch("run-101")
    assert freed > 0
    assert not scratch.exists()


def test_launch_spec_enables_confined_file_and_web_search_when_opted_in(settings, tmp_path, monkeypatch):
    settings.AGENT_DATA_DIR = tmp_path / "agents"
    monkeypatch.setattr(agent_launch, "landlock_abi", lambda: 8)
    cfg = AgentRuntimeConfig.load()
    cfg.allow_scratch_file_tools = True
    cfg.allow_web_search = True
    cfg.save()

    scratch = agent_runtime.create_run_scratch("run-202")
    claude_spec = agent_runtime.build_cli_launch_spec(
        "claude", "run-202", scratch_dir=scratch, allow_file_tools=True, allow_web_search=True, cfg=cfg
    )
    assert claude_spec["effective_capabilities"]["scratch_file_tools"] is True
    assert claude_spec["effective_capabilities"]["web_search"] is True
    assert claude_spec["flags"][claude_spec["flags"].index("--tools") + 1] == "Read,Edit,Write,WebSearch"
    assert "Bash,WebFetch" in claude_spec["flags"]

    codex_spec = agent_runtime.build_cli_launch_spec(
        "codex", "run-202", scratch_dir=scratch, allow_file_tools=True, allow_web_search=True, cfg=cfg
    )
    assert codex_spec["flags"][0] == "exec"
    assert "--ephemeral" in codex_spec["flags"]
    assert "--skip-git-repo-check" in codex_spec["flags"]
    assert codex_spec["flags"][codex_spec["flags"].index("--sandbox") + 1] == "workspace-write"
    assert codex_spec["flags"][codex_spec["flags"].index("--cd") + 1] == str(scratch)
    assert 'web_search="live"' in codex_spec["flags"]


def test_selective_cleanup_protects_auth_and_active_runs(settings, tmp_path):
    root = tmp_path / "agents"
    settings.AGENT_DATA_DIR = root

    # Protected auth/config files across all 3 CLIs.
    claude_cred = root / "claude" / "home" / ".credentials.json"
    codex_auth = root / "codex" / "home" / "auth.json"
    gemini_auth = root / "gemini" / "home" / ".gemini" / "oauth_creds.json"
    _write(claude_cred, b'{"token":"keep"}')
    _write(codex_auth, b'{"token":"keep"}')
    _write(gemini_auth, b'{"token":"keep"}')

    # Prunable transcripts/logs.
    claude_log = root / "claude" / "home" / "projects" / "p1" / "sess.jsonl"
    codex_log = root / "codex" / "home" / "sessions" / "2026" / "r1.jsonl"
    gemini_tmp = root / "gemini" / "home" / ".gemini" / "tmp" / "proj" / "shell_history"
    _write(claude_log, b"x" * 2048)
    _write(codex_log, b"y" * 2048)
    _write(gemini_tmp, b"z" * 1024)

    # Scratch (one active, one finished) + npm cache.
    active_run = agent_runtime.create_run_scratch("active-1")
    _write(active_run / "draft.md", b"active-data")
    stale_run = root / "scratch" / "stale-1" / "draft.md"
    _write(stale_run, b"stale-data" * 100)
    npm_blob = root / "cache" / "npm" / "pkg.tgz"
    _write(npm_blob, b"c" * 4096)

    # 3 CLI versions (keep active + 1 previous -> 1 old version removable).
    _write(root / "codex" / "versions" / "1.0.0" / "codex", b"v1" * 500, age_days=20)
    _write(root / "codex" / "versions" / "1.1.0" / "codex", b"v2" * 500, age_days=5)
    _write(root / "codex" / "versions" / "1.2.0" / "codex", b"v3" * 500, age_days=1)

    overview = agent_runtime.inspect_agent_storage()
    assert overview["active_runs"] == 1
    assert overview["categories"]["protected"]["bytes"] > 0
    assert overview["categories"]["transcripts"]["bytes"] == 5120
    assert overview["categories"]["binaries"]["old_versions_count"] == 1

    # 1) Clean scratch & caches: skips active run, keeps transcripts & auth.
    res1 = agent_runtime.cleanup_agent_storage("scratch_and_caches")
    assert res1["freed_bytes"] >= 4096
    assert active_run.exists()
    assert not stale_run.exists()
    assert not npm_blob.exists()
    assert claude_log.exists()
    assert claude_cred.exists() and codex_auth.exists() and gemini_auth.exists()

    # 2) Purge transcripts: removes transcripts/logs, keeps auth.
    res2 = agent_runtime.cleanup_agent_storage("transcripts")
    assert res2["freed_bytes"] == 5120
    assert not claude_log.exists()
    assert not codex_log.exists()
    assert not gemini_tmp.exists()
    assert claude_cred.exists() and codex_auth.exists() and gemini_auth.exists()

    # 3) Remove old CLI versions: removes 1.0.0, keeps 1.1.0 and 1.2.0.
    res3 = agent_runtime.cleanup_agent_storage("old_versions")
    assert res3["freed_bytes"] == 1000
    assert not (root / "codex" / "versions" / "1.0.0").exists()
    assert (root / "codex" / "versions" / "1.1.0").exists()
    assert (root / "codex" / "versions" / "1.2.0").exists()


def test_settings_api_patch_schedule_and_cleanup(settings, tmp_path):
    settings.AGENT_DATA_DIR = tmp_path / "agents"
    _write(settings.AGENT_DATA_DIR / "tmp" / "scratch.tmp", b"t" * 1024, age_days=15)
    _write(settings.AGENT_DATA_DIR / "claude" / "home" / ".credentials.json", b'{"ok":true}')

    client = _authed_client()
    r = client.get("/api/settings/ai-agents")
    assert r.status_code == 200
    body = r.json()
    assert body["config"]["allow_scratch_file_tools"] is False
    assert body["config"]["allow_web_search"] is False
    assert body["storage"]["categories"]["scratch"]["bytes"] == 1024
    assert len(body["cli_specs"]) == 3

    r2 = client.patch(
        "/api/settings/ai-agents",
        {
            "allow_scratch_file_tools": True,
            "allow_web_search": True,
            "auto_cleanup_enabled": True,
            "retention_days": 14,
            "max_storage_mb": 250,
            "keep_previous_versions": 2,
        },
        format="json",
    )
    assert r2.status_code == 200
    assert r2.json()["config"]["allow_scratch_file_tools"] is True
    assert r2.json()["config"]["allow_web_search"] is True
    assert r2.json()["config"]["retention_days"] == 14
    assert Schedule.objects.filter(name=agent_runtime.CLEANUP_SCHEDULE_NAME).exists()

    r3 = client.post("/api/settings/ai-agents/cleanup", {"scope": "auto_policy"}, format="json")
    assert r3.status_code == 200
    assert r3.json()["freed_bytes"] == 1024
    assert r3.json()["storage"]["categories"]["scratch"]["bytes"] == 0
    assert (settings.AGENT_DATA_DIR / "claude" / "home" / ".credentials.json").exists()

    # Invalid scope rejected.
    r4 = client.post("/api/settings/ai-agents/cleanup", {"scope": "wipe_auth"}, format="json")
    assert r4.status_code == 400


def test_stale_active_marker_is_pruned_and_first_get_schedules_cleanup(settings, tmp_path):
    settings.AGENT_DATA_DIR = tmp_path / "agents"
    orphaned = agent_runtime.create_run_scratch("crashed-run")
    _write(orphaned / "leftover.txt", b"orphan-data")
    old_ts = time.time() - (26 * 3600)
    os.utime(orphaned / agent_runtime.ACTIVE_MARKER, (old_ts, old_ts))

    client = _authed_client()
    assert not Schedule.objects.filter(name=agent_runtime.CLEANUP_SCHEDULE_NAME).exists()
    r = client.get("/api/settings/ai-agents")
    assert r.status_code == 200
    assert r.json()["config"]["next_run"] is not None
    assert Schedule.objects.filter(name=agent_runtime.CLEANUP_SCHEDULE_NAME).exists()
    assert r.json()["storage"]["active_runs"] == 0

    res = agent_runtime.cleanup_agent_storage("scratch_and_caches")
    assert res["freed_bytes"] > 0
    assert not orphaned.exists()


def test_per_run_temp_and_caches_protected_while_active_and_cleaned_on_finish(settings, tmp_path, monkeypatch):
    root = tmp_path / "agents"
    settings.AGENT_DATA_DIR = root
    monkeypatch.setattr(agent_launch, "landlock_abi", lambda: 8)

    active_scratch = agent_runtime.create_run_scratch("active-gemini")
    active_spec = agent_runtime.build_cli_launch_spec("gemini", "active-gemini", scratch_dir=active_scratch)
    active_tmp = Path(active_spec["env"]["TMPDIR"]) / "work.tmp"
    active_cache = Path(active_spec["env"]["XDG_CACHE_HOME"]) / "pip" / "pkg.whl"
    active_settings = Path(active_spec["env"]["GEMINI_CLI_HOME"]) / ".gemini/settings.json"
    _write(active_tmp, b"active-tmp")
    _write(active_cache, b"active-cache")
    assert active_settings.exists()

    # Finished run (no .active marker) has leftover tmp + per-run cache
    done_tmp = root / "tmp" / "done-run" / "old.tmp"
    done_cache = root / "cache" / "runs" / "done-run" / "pip" / "old.whl"
    _write(done_tmp, b"d" * 512)
    _write(done_cache, b"e" * 512)

    # Global scratch_and_caches cleanup cleans finished runs, keeps active run's tmp/cache/settings intact
    res = agent_runtime.cleanup_agent_storage("scratch_and_caches")
    assert res["freed_bytes"] >= 1024
    assert not done_tmp.exists() and not done_cache.exists()
    assert active_tmp.exists() and active_cache.exists() and active_settings.exists()

    # Finishing the run removes scratch, per-run tmp (including Gemini settings), per-run caches, and .gemini/tmp
    gemini_home_tmp = root / "gemini" / "home" / ".gemini" / "tmp" / "hist"
    _write(gemini_home_tmp, b"ephemeral-gemini-tmp")
    freed = agent_runtime.cleanup_run_scratch("active-gemini", agent_id="gemini", persist_session=False)
    assert freed > 0
    assert not active_scratch.exists()
    assert not active_tmp.parent.exists()
    assert not active_cache.parent.parent.exists()
    assert not active_settings.exists()
    assert not gemini_home_tmp.exists()


def test_cli_launch_spec_passes_model_and_reasoning_effort(settings, tmp_path, monkeypatch):
    settings.AGENT_DATA_DIR = tmp_path / "agents"
    monkeypatch.setattr(agent_launch, "landlock_abi", lambda: 8)
    scratch = agent_runtime.create_run_scratch("effort-check")

    claude = agent_runtime.build_cli_launch_spec(
        "claude", "effort-check", scratch_dir=scratch, model_id="claude-opus-4-6", reasoning_effort="xhigh", fast_mode=True
    )
    assert "--model" in claude["flags"] and "claude-opus-4-6" in claude["flags"]
    assert "--effort" in claude["flags"] and "max" in claude["flags"]
    assert "--settings" in claude["flags"] and '{"fastMode":true}' in claude["flags"]

    claude_sonnet = agent_runtime.build_cli_launch_spec(
        "claude", "effort-check", scratch_dir=scratch, model_id="claude-sonnet-4-6", fast_mode=True
    )
    assert "--settings" not in claude_sonnet["flags"]

    codex = agent_runtime.build_cli_launch_spec(
        "codex", "effort-check", scratch_dir=scratch, model_id="gpt-5.3-codex", reasoning_effort="max", fast_mode=True
    )
    assert "--model" in codex["flags"] and "gpt-5.3-codex" in codex["flags"]
    assert 'model_reasoning_effort="xhigh"' in codex["flags"]
    assert 'service_tier="fast"' in codex["flags"]

    gemini = agent_runtime.build_cli_launch_spec(
        "gemini", "effort-check", scratch_dir=scratch, model_id="gemini-2.5-pro", reasoning_effort="high", fast_mode=True
    )
    assert "-m" in gemini["flags"] and "gemini-2.5-pro" in gemini["flags"]
    assert not any("effort" in f or "fast" in f for f in gemini["flags"])


def test_profile_with_overrides_and_adapter_reasoning(monkeypatch):
    from types import SimpleNamespace

    from caseorg_core.ai.models import AiProfile
    from caseorg_core.ai.services import providers

    profile = AiProfile.objects.create(
        name="Test OpenAI",
        kind=AiProfile.Kind.OPENAI,
        destination=AiProfile.Destination.HOSTED_AI,
        model_id="gpt-4.1-mini",
        reasoning_effort="low",
    )
    overridden = providers.profile_with_overrides(
        profile, model_id="gpt-5.4", reasoning_effort="max", fast_mode=True
    )
    assert overridden.model_id == "gpt-5.4"
    assert overridden.reasoning_effort == "max"
    assert getattr(overridden, "fast_mode", False) is True
    profile.refresh_from_db()
    assert profile.model_id == "gpt-4.1-mini"
    assert profile.reasoning_effort == "low"

    captured_openai: dict = {}
    fake_openai_client = SimpleNamespace(
        responses=SimpleNamespace(
            create=lambda **kw: (captured_openai.update(kw) or SimpleNamespace(output_text="ok", output=[]))
        )
    )
    monkeypatch.setattr(providers.OpenAiAdapter, "_make_client", lambda self, p: fake_openai_client)
    assert providers.OpenAiAdapter().complete(overridden, "sys", "hi", max_tokens=200) == "ok"
    assert captured_openai["model"] == "gpt-5.4"
    assert captured_openai["reasoning"] == {"effort": "high"}
    assert captured_openai["service_tier"] == "priority"

    anth = AiProfile(
        name="Test Claude",
        kind=AiProfile.Kind.ANTHROPIC,
        destination=AiProfile.Destination.HOSTED_AI,
        model_id="claude-sonnet-4-6",
        reasoning_effort="medium",
    )
    captured_anth: dict = {}
    fake_anth_client = SimpleNamespace(
        messages=SimpleNamespace(
            create=lambda **kw: (
                captured_anth.update(kw)
                or SimpleNamespace(content=[SimpleNamespace(type="text", text="done")])
            )
        )
    )
    monkeypatch.setattr(providers.AnthropicAdapter, "_make_client", lambda self, p: fake_anth_client)
    assert providers.AnthropicAdapter().complete(anth, "sys", "hi", max_tokens=200) == "done"
    assert captured_anth["thinking"] == {"type": "adaptive"}
    assert captured_anth["output_config"] == {"effort": "medium"}
    assert captured_anth["max_tokens"] >= 16000


def test_registry_and_profile_endpoints_expose_model_catalog_and_reasoning(settings, tmp_path):
    settings.AGENT_DATA_DIR = tmp_path / "agents"
    client = _authed_client()

    reg = client.get("/api/ai/agents/registry")
    assert reg.status_code == 200
    by_id = {a["id"]: a for a in reg.json()["agents"]}
    assert by_id["codex"]["supports_reasoning"] is True
    assert by_id["codex"]["supports_fast"] is True
    assert "xhigh" in by_id["codex"]["reasoning_efforts"]
    assert "gpt-5.3-codex" in by_id["codex"]["models"]
    assert by_id["claude"]["supports_reasoning"] is True
    assert by_id["claude"]["supports_fast"] is True
    assert "claude-opus-4-6" in by_id["claude"]["fast_models"]
    assert "max" in by_id["claude"]["reasoning_efforts"]
    assert by_id["gemini"]["supports_reasoning"] is False
    assert by_id["gemini"]["supports_fast"] is False

    created = client.post(
        "/api/ai/profiles",
        {
            "name": "Catalog OpenAI",
            "kind": "openai",
            "model_id": "gpt-5.4",
            "reasoning_effort": "high",
        },
        format="json",
    )
    assert created.status_code == 201
    body = created.json()
    assert body["reasoning_effort"] == "high"
    assert body["supports_reasoning"] is True
    assert body["supports_fast"] is True
    assert "gpt-5.4" in body["models"]



def test_agent_runtime_api_enforces_ai_settings_permission_in_multi_user_mode(settings, tmp_path):
    settings.AGENT_DATA_DIR = tmp_path / "agents"
    User = get_user_model()
    staff = User.objects.create_user(username="ai_staff", is_staff=True)
    regular = User.objects.create_user(username="ai_member", is_staff=False)

    member_client = APIClient()
    member_client.force_authenticate(user=regular)
    assert member_client.patch("/api/settings/ai-agents", {"allow_web_search": True}, format="json").status_code == 403
    assert member_client.post("/api/settings/ai-agents/cleanup", {"scope": "scratch_and_caches"}, format="json").status_code == 403

    staff_client = APIClient()
    staff_client.force_authenticate(user=staff)
    assert staff_client.patch("/api/settings/ai-agents", {"allow_web_search": True}, format="json").status_code == 200
    assert staff_client.post("/api/settings/ai-agents/cleanup", {"scope": "scratch_and_caches"}, format="json").status_code == 200

