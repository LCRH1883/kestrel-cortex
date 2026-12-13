"""AI agents: their folder stays out of the vault, and "case tools only" is enforced or refused, never assumed."""

from __future__ import annotations

import json
import subprocess
import sys
import tarfile
from io import StringIO
from pathlib import Path

import pytest
from django.core.management import call_command

from caseorg_core.ai.models import AgentRuntimeConfig
from caseorg_core.ai.services import agent_data_dir, agent_launch, agent_runtime, landlock_exec
from caseorg_core.documents.volume_models import StorageVolume

pytestmark = pytest.mark.django_db


@pytest.fixture
def places(settings, tmp_path):
    """A synthetic vault, backup folder and agent folder in tmp_path (never the real /vault)."""
    settings.VAULT_DIR = tmp_path / "vault"
    settings.BACKUP_DIR = tmp_path / "backups"
    settings.AGENT_DATA_DIR = tmp_path / "agent-data"
    settings.VAULT_DIR.mkdir(exist_ok=True)
    return tmp_path


@pytest.fixture
def abi(monkeypatch):
    def set_abi(value: int):
        monkeypatch.setattr(agent_launch, "landlock_abi", lambda: value)

    set_abi(8)
    return set_abi


def _files_cfg() -> AgentRuntimeConfig:
    cfg = AgentRuntimeConfig.load()
    cfg.allow_scratch_file_tools = True
    cfg.save()
    return cfg


# ------------------------------------------------------------------ the agents' folder


def test_default_agent_folder_is_beside_the_vault_not_in_it(settings, places):
    settings.AGENT_DATA_DIR = None
    assert agent_data_dir.configured_agent_dir() == places / "agent-data"
    assert agent_data_dir.data_dir_problem() is None
    source = (Path(__file__).resolve().parents[3] / "apps/legal/backend/config/settings.py")
    if source.exists():  # the shipped default is no longer VAULT_DIR / "_agents"
        assert 'VAULT_DIR / "_agents"' not in source.read_text(encoding="utf-8")


@pytest.mark.parametrize("inside", ["vault", "backups", "drive"])
def test_agents_refuse_to_start_when_their_folder_is_in_the_vault_backups_or_a_drive(settings, places, abi, inside):
    if inside == "drive":
        StorageVolume.objects.create(label="Evidence-02", volume_id="v-02", mount_path=str(places / "drive"))
    settings.AGENT_DATA_DIR = places / inside / "_agents"

    problem = agent_data_dir.data_dir_problem()
    assert problem and "Agents will not start" in problem
    with pytest.raises(agent_launch.AgentLaunchRefused):
        agent_runtime.create_run_scratch("run-1")
    with pytest.raises(agent_launch.AgentLaunchRefused):
        agent_runtime.build_cli_launch_spec("claude", "run-1", scratch_dir=places / "scratch")
    assert not (places / inside / "_agents").exists()  # nothing was created there

    summary = agent_runtime.agent_enforcement()
    assert {s["case_tools_only"]["enforced_by"] for s in summary.values()} == {"refused"}
    assert agent_runtime.inspect_agent_storage()["data_dir_problem"] == problem


def test_old_agents_folder_moves_out_of_the_vault_keeping_sign_ins_and_never_overwriting(settings, places):
    legacy = places / "vault" / "_agents"
    (legacy / "claude/home").mkdir(parents=True)
    (legacy / "claude/home/.credentials.json").write_text('{"token":"old-claude"}')
    (legacy / "codex/home").mkdir(parents=True)
    (legacy / "codex/home/auth.json").write_text('{"token":"old-codex"}')
    (legacy / "gemini/home/.gemini").mkdir(parents=True)
    (legacy / "gemini/home/.gemini/settings.json").write_text('{"from":"legacy"}')
    dest = places / "agent-data"
    (dest / "gemini/home/.gemini").mkdir(parents=True)
    (dest / "gemini/home/.gemini/settings.json").write_text('{"from":"new"}')

    out = StringIO()
    call_command("move_agent_data", stdout=out)

    assert (dest / "claude/home/.credentials.json").read_text() == '{"token":"old-claude"}'
    assert (dest / "codex/home/auth.json").read_text() == '{"token":"old-codex"}'
    assert (dest / "gemini/home/.gemini/settings.json").read_text() == '{"from":"new"}'  # not overwritten
    assert (legacy / "gemini/home/.gemini/settings.json").read_text() == '{"from":"legacy"}'  # kept, not lost
    assert not (legacy / "claude").exists() and not (legacy / "codex").exists()
    text = out.getvalue()
    assert "moved claude" in text and "kept in place" in text and "gemini/home/.gemini/settings.json" in text

    # Running again (or the automatic move on first use) changes nothing.
    report = agent_data_dir.move_legacy_agent_data()
    assert report["moved"] == []
    agent_runtime.agent_data_root()
    assert (dest / "gemini/home/.gemini/settings.json").read_text() == '{"from":"new"}'


def test_first_use_moves_the_old_folder_automatically(places):
    legacy = places / "vault" / "_agents" / "claude" / "home"
    legacy.mkdir(parents=True)
    (legacy / ".credentials.json").write_text('{"token":"keep"}')
    root = agent_runtime.agent_data_root()
    assert (root / "claude/home/.credentials.json").read_text() == '{"token":"keep"}'
    assert not (places / "vault" / "_agents").exists()


def test_vault_backup_never_archives_agent_data(places):
    from caseorg_core.platform.backups import _archive_blobs_dir

    (places / "vault/blobs/ab").mkdir(parents=True)
    (places / "vault/blobs/ab/abcd").write_bytes(b"evidence")
    (places / "vault/_agents/claude/home").mkdir(parents=True)
    (places / "vault/_agents/claude/home/.credentials.json").write_text("{}")
    with tarfile.open(places / "v.tar", "w") as tf:
        _archive_blobs_dir(tf, places / "vault" / "blobs", set())
    with tarfile.open(places / "v.tar") as tf:
        assert tf.getnames() == ["blobs/ab/abcd"]


# ------------------------------------------------------------------ case tools only, enforced


def _rules(spec: dict) -> list[tuple[str, str]]:
    wrapper = spec["wrapper"]
    rules, command = landlock_exec.parse_args(wrapper[3:] + ["true"])
    assert wrapper[:3] == [sys.executable, "-I", str(agent_launch.LAUNCHER)] and command == ["true"]
    return rules


def _assert_confined(rules: list[tuple[str, str]], places: Path, scratch: Path) -> None:
    writable = {path for mode, path in rules if mode == "rw"}
    assert str(scratch) in writable
    for _mode, path in rules:
        for forbidden in (places / "vault", places / "backups", Path("/vault"), Path("/backups"), Path("/app")):
            assert not (path == str(forbidden) or str(forbidden).startswith(path.rstrip("/") + "/")), path
    assert all(p.startswith(str(places / "agent-data")) for p in writable)


@pytest.mark.parametrize("agent_id", ["claude", "codex", "gemini"])
def test_case_tools_only_spec_has_no_shell_or_file_tools_and_runs_in_the_sandbox(places, abi, agent_id):
    scratch = agent_runtime.create_run_scratch("run-mcp")
    spec = agent_runtime.build_cli_launch_spec(agent_id, "run-mcp", scratch_dir=scratch, allow_file_tools=True)
    caps = spec["effective_capabilities"]
    assert caps["mcp_only"] is True and caps["scratch_file_tools"] is False
    assert caps["enforced_by"] == "os-sandbox"
    _assert_confined(_rules(spec), places, scratch)
    for key in ("DJANGO_SECRET_KEY", "POSTGRES_PASSWORD", "VAULT_DIR", "BACKUP_DIR"):
        assert key not in spec["env"]
    flags = spec["flags"]
    if agent_id == "claude":
        assert flags[flags.index("--tools") + 1] == ""
    elif agent_id == "codex":
        assert flags[flags.index("--sandbox") + 1] == "read-only"
        assert "features.shell_tool=false" in flags
    else:
        assert spec["env"]["GEMINI_SANDBOX"] == "false" and "--sandbox" not in flags
        excluded = json.loads(Path(spec["env"]["GEMINI_CLI_SYSTEM_SETTINGS_PATH"]).read_text())["tools"]["exclude"]
        assert {"run_shell_command", "read_file", "write_file", "glob"} <= set(excluded)


@pytest.mark.parametrize("agent_id", ["claude", "codex", "gemini"])
def test_scratch_file_tools_spec_is_confined_to_the_scratch_folder(places, abi, agent_id):
    cfg = _files_cfg()
    scratch = agent_runtime.create_run_scratch("run-files")
    spec = agent_runtime.build_cli_launch_spec(agent_id, "run-files", scratch_dir=scratch, allow_file_tools=True,
                                               cfg=cfg)
    assert spec["effective_capabilities"]["scratch_file_tools"] is True
    assert spec["effective_capabilities"]["enforced_by"] == "os-sandbox"
    _assert_confined(_rules(spec), places, scratch)
    if agent_id == "codex":
        assert spec["flags"][spec["flags"].index("--sandbox") + 1] == "workspace-write"
    if agent_id == "gemini":
        excluded = json.loads(Path(spec["env"]["GEMINI_CLI_SYSTEM_SETTINGS_PATH"]).read_text())["tools"]["exclude"]
        assert "run_shell_command" in excluded and "read_file" not in excluded


def test_without_landlock_only_claude_case_tools_only_runs_and_the_rest_is_refused(places, abi):
    abi(0)
    scratch = agent_runtime.create_run_scratch("run-x")
    spec = agent_runtime.build_cli_launch_spec("claude", "run-x", scratch_dir=scratch)
    assert spec["effective_capabilities"]["enforced_by"] == "cli-flags" and spec["wrapper"] == []
    for agent_id in ("codex", "gemini"):
        with pytest.raises(agent_launch.AgentLaunchRefused, match="will not be started"):
            agent_runtime.build_cli_launch_spec(agent_id, "run-x", scratch_dir=scratch)
    cfg = _files_cfg()
    with pytest.raises(agent_launch.AgentLaunchRefused):
        agent_runtime.build_cli_launch_spec("claude", "run-x", scratch_dir=scratch, allow_file_tools=True, cfg=cfg)

    summary = agent_runtime.agent_enforcement(cfg)
    assert summary["claude"]["case_tools_only"]["enforced_by"] == "cli-flags"
    assert summary["codex"]["case_tools_only"]["enforced"] is False
    assert summary["claude"]["scratch_file_tools"]["enforced_by"] == "refused"


def test_settings_api_reports_enforcement_per_agent(places, abi, client, django_user_model):
    client.force_login(django_user_model.objects.create_user(username="enf_user"))
    body = client.get("/api/settings/ai-agents").json()
    assert set(body["enforcement"]) == {"claude", "codex", "gemini"}
    assert body["enforcement"]["codex"]["case_tools_only"]["enforced_by"] == "os-sandbox"
    assert body["enforcement"]["codex"]["scratch_file_tools"] is None  # not allowed in Settings
    assert body["storage"]["data_dir_problem"] is None


@pytest.mark.skipif(landlock_exec.abi_version() < 1, reason="Linux Landlock is not available here")
def test_sandbox_really_blocks_reads_outside_the_agent_folders(settings, places):
    outside = places / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("synthetic secret")
    (settings.VAULT_DIR / "blobs").mkdir()
    (settings.VAULT_DIR / "blobs" / "evidence.txt").write_text("synthetic evidence")
    scratch = agent_runtime.create_run_scratch("run-real")
    (scratch / "staged.txt").write_text("staged copy\n")
    spec = agent_runtime.build_cli_launch_spec("codex", "run-real", scratch_dir=scratch)
    assert spec["effective_capabilities"]["enforced_by"] == "os-sandbox"

    script = (
        f"cat {scratch}/staged.txt; "
        f"cat {outside}/secret.txt >/dev/null 2>&1 && echo SECRET-READ || echo secret-denied; "
        f"cat {settings.VAULT_DIR}/blobs/evidence.txt >/dev/null 2>&1 && echo VAULT-READ || echo vault-denied; "
        "ls /vault >/dev/null 2>&1 && echo REAL-VAULT-LISTED || echo real-vault-denied; "
        "cat /proc/1/environ >/dev/null 2>&1 && echo PROC-READ || echo proc-denied; "
        f"echo ok > {scratch}/out.txt && echo scratch-written"
    )
    proc = subprocess.run(spec["wrapper"] + ["sh", "-c", script], env=spec["env"], cwd=spec["cwd"],
                          capture_output=True, text=True, timeout=30)
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.split() == ["staged", "copy", "secret-denied", "vault-denied", "real-vault-denied",
                                   "proc-denied", "scratch-written"]


@pytest.mark.skipif(landlock_exec.abi_version() < 1, reason="Linux Landlock is not available here")
def test_sandbox_isolates_per_run_caches_and_temp_from_host_and_other_runs(settings, places):
    other_scratch = agent_runtime.create_run_scratch("run-other")
    other_spec = agent_runtime.build_cli_launch_spec("codex", "run-other", scratch_dir=other_scratch)
    other_tmp_file = Path(other_spec["env"]["TMPDIR"]) / "other-secret.tmp"
    other_cache_file = Path(other_spec["env"]["XDG_CACHE_HOME"]) / "other-cache.dat"
    other_tmp_file.write_text("other-case-tmp")
    other_cache_file.write_text("other-case-cache")

    scratch = agent_runtime.create_run_scratch("run-mine")
    spec = agent_runtime.build_cli_launch_spec("codex", "run-mine", scratch_dir=scratch)
    for var in (
        "TMPDIR",
        "TEMP",
        "TMP",
        "XDG_CACHE_HOME",
        "XDG_STATE_HOME",
        "XDG_DATA_HOME",
        "PIP_CACHE_DIR",
        "UV_CACHE_DIR",
        "PYTHONPYCACHEPREFIX",
        "NODE_COMPILE_CACHE",
    ):
        assert spec["env"][var].startswith(str(places / "agent-data")), var

    script = (
        'echo ok > "$TMPDIR/mine.tmp" && echo tmp-ok; '
        'echo ok > "$XDG_CACHE_HOME/mine.cache" && echo cache-ok; '
        'echo ok > "$PIP_CACHE_DIR/mine.whl" && echo pip-ok; '
        'echo x > /tmp/_cortex_sandbox_escape 2>/dev/null && echo HOST-TMP-WRITTEN || echo host-tmp-denied; '
        f"cat {other_tmp_file} >/dev/null 2>&1 && echo OTHER-TMP-READ || echo other-tmp-denied; "
        f"cat {other_cache_file} >/dev/null 2>&1 && echo OTHER-CACHE-READ || echo other-cache-denied"
    )
    proc = subprocess.run(
        spec["wrapper"] + ["sh", "-c", script],
        env=spec["env"],
        cwd=spec["cwd"],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.split() == [
        "tmp-ok",
        "cache-ok",
        "pip-ok",
        "host-tmp-denied",
        "other-tmp-denied",
        "other-cache-denied",
    ]


def test_launcher_refuses_rather_than_running_unconfined(monkeypatch, capsys):
    monkeypatch.setattr(landlock_exec, "abi_version", lambda: 0)
    assert landlock_exec.main(["--allow", "rx:/usr", "--", "true"]) == landlock_exec.EXIT_REFUSED
    assert "refusing to start" in capsys.readouterr().err
    assert landlock_exec.main(["true"]) == landlock_exec.EXIT_REFUSED


@pytest.mark.parametrize("agent_id", ["claude", "codex", "gemini"])
def test_external_http_mcp_bridge_wired_per_cli_without_raw_token_in_spec(places, abi, agent_id):
    scratch = agent_runtime.create_run_scratch(f"run-mcp-{agent_id}")
    spec = agent_runtime.build_cli_launch_spec(
        agent_id,
        f"run-mcp-{agent_id}",
        scratch_dir=scratch,
        mcp_url="http://app:8000/mcp",
        model_id="test-model",
        max_turns=5,
        prompt="Summarize timeline",
    )
    assert "CASEORG_MCP_TOKEN" not in spec["env"]  # injected strictly at Popen time
    flags = spec["flags"]
    if agent_id == "claude":
        cfg_path = Path(flags[flags.index("--mcp-config") + 1])
        assert cfg_path.is_file()
        assert (cfg_path.stat().st_mode & 0o777) == 0o600
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        assert cfg["mcpServers"]["cortex"]["url"] == "http://app:8000/mcp"
        assert cfg["mcpServers"]["cortex"]["headers"]["Authorization"] == "Bearer ${CASEORG_MCP_TOKEN}"
        assert "--strict-mcp-config" in flags
        assert "--output-format" in flags and "stream-json" in flags
    elif agent_id == "codex":
        assert flags[0] == "exec"
        assert flags.index("--ephemeral") > flags.index("exec")
        assert "--skip-git-repo-check" in flags
        assert 'approval_policy="never"' in flags
        assert "tools.view_image=false" not in flags
        assert 'mcp_servers.cortex.url="http://app:8000/mcp"' in flags
        assert 'mcp_servers.cortex.bearer_token_env_var="CASEORG_MCP_TOKEN"' in flags
        assert "--json" in flags
    else:
        cfg_path = Path(spec["env"]["GEMINI_CLI_SYSTEM_SETTINGS_PATH"])
        assert (cfg_path.stat().st_mode & 0o777) == 0o600
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        assert cfg["mcpServers"]["cortex"]["httpUrl"] == "http://app:8000/mcp"
        assert cfg["mcpServers"]["cortex"]["headers"]["Authorization"] == "Bearer ${CASEORG_MCP_TOKEN}"
        assert "--output-format" in flags and "stream-json" in flags

    agent_runtime.cleanup_run_scratch(f"run-mcp-{agent_id}", agent_id=agent_id)
    assert not (places / "agent-data" / "tmp" / f"run-mcp-{agent_id}").exists()
