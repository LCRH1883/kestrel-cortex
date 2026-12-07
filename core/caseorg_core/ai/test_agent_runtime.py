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
from caseorg_core.ai.services import agent_runtime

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


def test_launch_spec_enables_confined_file_and_web_search_when_opted_in(settings, tmp_path):
    settings.AGENT_DATA_DIR = tmp_path / "agents"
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
    assert "--ephemeral" in codex_spec["flags"]
    assert codex_spec["flags"][codex_spec["flags"].index("--sandbox") + 1] == "workspace-write"
    assert codex_spec["flags"][codex_spec["flags"].index("--cd") + 1] == str(scratch)
    assert "--search" in codex_spec["flags"]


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

