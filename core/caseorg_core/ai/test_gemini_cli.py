"""Gemini CLI: installing the pinned version with its own Node.js, going back, one confined run, and Health."""

import hashlib
import io
import json
import tarfile
from pathlib import Path
from unittest import mock

import pytest

from caseorg_core.ai.models import AgentEvent, AgentRun, AgentRuntimeConfig
from caseorg_core.ai.services import (
    agent_health, agent_installer, agent_launch, agent_registry, agent_runner, agent_runtime, gemini_cli, managed_node,
)
from caseorg_core.cases.models import Proceeding

pytestmark = pytest.mark.django_db


@pytest.fixture
def agents(tmp_path, settings, monkeypatch):
    for name in ("vault", "agent-data"):
        (tmp_path / name).mkdir(exist_ok=True)
    settings.VAULT_DIR, settings.AGENT_DATA_DIR = tmp_path / "vault", tmp_path / "agent-data"
    settings.BACKUP_DIR = tmp_path / "backups"
    monkeypatch.setenv("HOME", str(tmp_path / "person"))
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setattr(agent_launch, "landlock_abi", lambda: 8)
    monkeypatch.setattr(agent_installer, "_platform_info", lambda: ("linux", "x64"))
    agent_installer.invalidate_auth_cache()
    return tmp_path / "agent-data"


def _tar(path: Path, files: dict[str, bytes], *, link: tuple[str, str] | None = None) -> str:
    with tarfile.open(path, "w:gz") as tf:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size, info.mode = len(data), 0o777
            tf.addfile(info, io.BytesIO(data))
        if link:
            info = tarfile.TarInfo(link[0])
            info.type, info.linkname = tarfile.SYMTYPE, link[1]
            tf.addfile(info)
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture
def official(agents, tmp_path, monkeypatch):
    """The two official files, made here: a "node" that runs the CLI file as a shell script."""
    files = tmp_path / "official"
    files.mkdir()

    def publish(version="0.74.1", prints=None):
        monkeypatch.setattr(gemini_cli, "VERSION", version)
        node = _tar(files / "node", {
            "node-v24/bin/node": b'#!/bin/sh\nexec /bin/sh "$@"\n', "node-v24/LICENSE": b"MIT",
            "node-v24/lib/node_modules/npm/x.js": b"x"}, link=("node-v24/bin/npm", "../lib/npm"))
        cli = _tar(files / "cli", {"package/package.json": b"{}", "package/bundle/gemini.js":
                                   f"echo {prints or version}\n".encode()})
        monkeypatch.setitem(managed_node.SHA256, ("linux", "x64"), node)
        monkeypatch.setattr(gemini_cli, "PACKAGE_SHA256", cli)

    asked = []

    def urlopen(request, timeout=None):
        asked.append(request.full_url)
        name = "node" if request.full_url.startswith("https://nodejs.org/dist/") else "cli"
        return io.BytesIO((files / name).read_bytes())

    monkeypatch.setattr(agent_installer.urllib.request, "urlopen", urlopen)
    publish()
    return mock.Mock(publish=publish, asked=asked, files=files)


def test_install_update_and_go_back(agents, official):
    assert agent_installer.can_install_in_app("gemini")
    assert agent_installer.install_managed_sync("gemini")["version"] == "0.74.1"
    assert official.asked == [
        "https://nodejs.org/dist/v24.24.0/node-v24.24.0-linux-x64.tar.gz",
        "https://registry.npmjs.org/@google/gemini-cli/-/gemini-cli-0.74.1.tgz"]
    folder = (agents / "gemini/versions/0.74.1").resolve()
    assert agent_installer.detect_managed_binary("gemini") == (folder / "gemini", "0.74.1")
    assert sorted(p.name for p in (folder / "node").rglob("*") if p.is_file()) == ["LICENSE", "node"]  # no npm
    assert (folder / "cli/bundle/gemini.js").stat().st_mode & 0o777 == 0o644
    assert list((agents / "tmp").iterdir()) == []

    agent_installer.install_managed_sync("gemini")
    assert len(official.asked) == 2  # already here: nothing is downloaded or replaced

    official.publish("0.75.0")
    assert agent_installer.install_managed_sync("gemini")["version"] == "0.75.0"
    assert agent_installer.kept_versions("gemini") == ["0.74.1"]
    agent_installer.use_version("gemini", "0.74.1")
    assert agent_installer.detect_managed_binary("gemini") == (folder / "gemini", "0.74.1")
    agent_installer.uninstall_managed("gemini")
    assert agent_installer.detect_managed_binary("gemini") == (None, None)


@pytest.mark.parametrize("which", ["node", "cli"])
def test_a_changed_download_is_never_unpacked(agents, official, which, monkeypatch):
    with (official.files / which).open("ab") as out:
        out.write(b"changed")
    real, opened = managed_node.unpack, []
    monkeypatch.setattr(managed_node, "unpack", lambda archive, *a, **k: opened.append(archive.name) or real(archive, *a, **k))
    with pytest.raises(agent_installer.AgentInstallError, match="checksum"):
        agent_installer.install_managed_sync("gemini")
    assert opened == ([] if which == "node" else ["node.tar.gz"])
    assert agent_installer.detect_managed_binary("gemini") == (None, None)
    assert agent_installer.get_install_state("gemini")["status"] == "error"


def test_a_version_that_does_not_start_leaves_the_one_in_use(agents, official):
    agent_installer.install_managed_sync("gemini")
    official.publish("0.75.0", prints="broken")
    with pytest.raises(agent_installer.AgentInstallError, match="does not start"):
        agent_installer.install_managed_sync("gemini")
    assert agent_installer.detect_managed_binary("gemini")[1] == "0.74.1"
    assert agent_installer.kept_versions("gemini") == []


@pytest.mark.parametrize("name", ["package/../../escape.js", "/etc/escape.js", "../escape.js", "package/a\\..\\b"])
def test_an_archive_cannot_write_outside_its_folder(tmp_path, name):
    _tar(tmp_path / "bad.tgz", {name: b"x"})
    with pytest.raises(managed_node.UnsafeArchive):
        managed_node.unpack(tmp_path / "bad.tgz", tmp_path / "out")
    assert [p.name for p in tmp_path.rglob("*") if "escape" in p.name] == []


def test_links_and_oversized_archives_are_refused(tmp_path, monkeypatch):
    _tar(tmp_path / "link.tgz", {}, link=("package/in", "/etc"))
    with pytest.raises(managed_node.UnsafeArchive, match="link"):
        managed_node.unpack(tmp_path / "link.tgz", tmp_path / "a")
    _tar(tmp_path / "big.tgz", {"package/x": b"12345"})
    monkeypatch.setattr(managed_node, "MAX_UNPACKED_BYTES", 4)
    with pytest.raises(managed_node.UnsafeArchive, match="larger"):
        managed_node.unpack(tmp_path / "big.tgz", tmp_path / "b")


def test_a_copy_installed_with_npm_is_found_and_can_find_its_node(agents, tmp_path):
    assert gemini_cli.system_copy() is None
    prefix = tmp_path / "person/.nvm/versions/node/v24.1.0"
    package = prefix / "lib/node_modules/@google/gemini-cli"
    (package / "bundle").mkdir(parents=True)
    (package / "package.json").write_text('{"name": "@google/gemini-cli", "version": "0.70.2"}')
    (package / "bundle/gemini.js").write_text("#!/usr/bin/env node\n")
    (package / "bundle/gemini.js").chmod(0o755)
    (prefix / "bin").mkdir()
    (prefix / "bin/gemini").symlink_to(package / "bundle/gemini.js")

    row = next(r for r in agent_registry.agent_registry_status() if r["id"] == "gemini")
    assert (row["available"], row["binary_source"], row["managed_installed"]) == (True, "system", False)
    assert row["system_version"] == "0.70.2" and row["can_install_in_app"] and row["can_sign_in"] is False
    spec = agent_runtime.build_cli_launch_spec("gemini", "run-1", scratch_dir=agent_runtime.create_run_scratch("run-1"))
    assert spec["env"]["PATH"].split(":")[-1] == str(prefix / "bin")


def test_a_run_gets_only_the_tools_that_were_allowed(agents):
    cfg = AgentRuntimeConfig.load()
    cfg.allow_scratch_file_tools = cfg.allow_web_search = True
    cfg.save()

    def settings_for(run_id, **kwargs):
        spec = agent_runtime.build_cli_launch_spec(
            "gemini", run_id, scratch_dir=agent_runtime.create_run_scratch(run_id), mcp_url="http://127.0.0.1:1/mcp",
            max_turns=7, **kwargs)
        path = Path(spec["env"]["GEMINI_CLI_HOME"]) / ".gemini/settings.json"
        assert not Path(spec["env"]["GEMINI_CLI_SYSTEM_SETTINGS_PATH"]).exists()
        assert path.is_relative_to(agents.resolve() / "tmp" / run_id)  # removed with the run
        return json.loads(path.read_text())

    plain = settings_for("run-a")
    assert plain["tools"]["core"] == ["mcp_cortex_*"]
    assert plain["mcpServers"]["cortex"]["trust"] is True and plain["model"]["maxSessionTurns"] == 7
    assert plain["privacy"]["usageStatisticsEnabled"] is False and plain["telemetry"]["enabled"] is False
    assert plain["general"]["enableAutoUpdate"] is False
    more = settings_for("run-b", allow_file_tools=True, allow_web_search=True)["tools"]["core"]
    assert {"read_file", "write_file", "google_web_search"} <= set(more) and "run_shell_command" not in more


def test_there_is_no_google_account_sign_in(agents, official):
    agent_installer.install_managed_sync("gemini")
    with pytest.raises(agent_installer.AgentInstallError, match="API key"):
        agent_installer.start_login("gemini")


def _run(user, tmp_path, script):
    program = tmp_path / "fake-gemini"
    program.write_text("#!/bin/sh\n" + script)
    program.chmod(0o755)
    case, _ = Proceeding.objects.get_or_create(code="GEM", defaults={"label": "Synthetic", "is_synthetic": True})
    run = AgentRun.objects.create(run_id=f"run-{AgentRun.objects.count()}", proceeding=case, user=user,
                                  agent_id="gemini", prompt="Find it", timeout_s=20)
    # The sandbox has its own tests; here only the output matters.
    with mock.patch.object(agent_launch, "wrapper_argv", return_value=[]):
        agent_runner.run_agent_task(run.pk, binary_override=str(program))
    run.refresh_from_db()
    return run


def _line(**data):
    return f"printf '%s\\n' '{json.dumps(data)}'\n"


def test_a_run_joins_the_answer_and_reports_a_plain_error(agents, tmp_path, django_user_model, monkeypatch):
    user = django_user_model.objects.create_user(username="gem", is_staff=True)
    assert "needs a Gemini API key" in _run(user, tmp_path, "exit 0\n").error_detail

    monkeypatch.setenv("GEMINI_API_KEY", "synthetic-not-a-key")
    say = {"type": "message", "role": "assistant", "delta": True}
    done = _run(user, tmp_path, _line(type="init", session_id="s1") + _line(type="message", role="user", content="Find it")
                + _line(**say, content="I will look.") + _line(type="tool_use", tool_name="mcp_cortex_search_case")
                + _line(type="tool_result", status="success", output="EV-0001")
                + _line(**say, content="It is in ") + _line(**say, content="EV-0001.") + _line(type="result", status="success"))
    assert (done.status, done.final_answer, done.cli_session_id) == ("completed", "It is in EV-0001.", "s1")
    assert not done.events.filter(kind=AgentEvent.Kind.MESSAGE, summary="Find it").exists()

    bad = _run(user, tmp_path, "echo '    at trace (file.js:1)' >&2\n" + _line(
        type="result", status="error", error={"type": "Error", "message": "[API Error: API key not valid.]"}) + "exit 1\n")
    assert (bad.status, bad.error_detail) == ("failed", "API key not valid.")
    lost = {"type": "Error", "message": "[API Error: exception TypeError: fetch failed sending request]"}
    assert "could not reach Google" in gemini_cli.event({"type": "result", "status": "error", "error": lost})["message"]


def test_health_rows(agents, official, client, django_user_model, monkeypatch):
    rows = agent_health.agent_checks()
    assert set(rows) == {"agent_claude", "agent_codex", "agent_gemini"}
    assert rows["agent_gemini"]["ok"] and rows["agent_gemini"]["status"] == "not_checked"

    agent_installer.install_managed_sync("gemini")
    row = agent_health.agent_checks()["agent_gemini"]
    assert not row["ok"] and row["optional"] and "No API key" in row["detail"] and row["version"] == "0.74.1"
    monkeypatch.setenv("GEMINI_API_KEY", "synthetic-not-a-key")
    official.publish("0.75.0")
    client.force_login(django_user_model.objects.create_user(username="health"))
    row = client.get("/api/health").json()["checks"]["agent_gemini"]
    assert row["ok"] and "version 0.75.0 can be installed" in row["detail"] and "no finished run yet" in row["detail"]
    assert "synthetic-not-a-key" not in json.dumps(row)
