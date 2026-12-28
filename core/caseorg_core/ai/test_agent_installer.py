"""Tests for in-app managed CLI install/sign-in and macOS Seatbelt sandbox confinement."""

from __future__ import annotations

import hashlib
import io
import json
import os
import tarfile
from pathlib import Path
from unittest import mock

import pytest
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from caseorg_core.ai.models import AgentRuntimeConfig
from caseorg_core.ai.services import agent_installer, agent_launch, agent_runtime

pytestmark = pytest.mark.django_db
User = get_user_model()


def _make_agent_dirs(tmp_path: Path, settings) -> tuple[Path, Path]:
    vault = tmp_path / "vault"
    agent_dir = tmp_path / "agent-data"
    vault.mkdir(exist_ok=True)
    agent_dir.mkdir(exist_ok=True)
    settings.VAULT_DIR = vault
    settings.AGENT_DATA_DIR = agent_dir
    settings.BACKUP_DIR = tmp_path / "backups"
    return vault, agent_dir


def test_macos_seatbelt_enforces_codex_and_blocks_vault(tmp_path, settings):
    vault, agent_dir = _make_agent_dirs(tmp_path, settings)
    how = agent_launch.enforcement("codex", file_tools=False, abi=0, seatbelt=True)
    assert how.enforced is True
    assert how.enforced_by == "os-sandbox"
    assert "sandbox-exec" in how.detail

    with (
        mock.patch.object(agent_launch, "landlock_abi", return_value=0),
        mock.patch.object(agent_launch, "macos_seatbelt_available", return_value=True),
    ):
        scratch = agent_runtime.create_run_scratch("run-seatbelt-1")
        spec = agent_runtime.build_cli_launch_spec(
            "codex",
            "run-seatbelt-1",
            scratch_dir=scratch,
            allow_file_tools=False,
            cfg=AgentRuntimeConfig.load(),
            mcp_url="http://127.0.0.1:8000/mcp",
            prompt="List claims",
        )
    assert spec["wrapper"][:2] == ["/usr/bin/sandbox-exec", "-f"]
    profile_path = Path(spec["wrapper"][2])
    assert profile_path.is_file()
    profile_text = profile_path.read_text(encoding="utf-8")
    assert str(vault.resolve()) in profile_text
    assert "(deny file-read* file-write*" in profile_text
    assert 'cli_auth_credentials_store="file"' in spec["flags"]
    assert spec["env"]["CODEX_HOME"] == str((agent_dir / "codex" / "home").resolve())


def test_install_codex_verifies_sha256_and_isolates_versions(tmp_path, settings):
    _make_agent_dirs(tmp_path, settings)
    agent_installer.invalidate_auth_cache()

    fake_bin = b"#!/bin/sh\necho codex-test\n"
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        info = tarfile.TarInfo(name="codex-aarch64-apple-darwin")
        info.size = len(fake_bin)
        tf.addfile(info, io.BytesIO(fake_bin))
    tar_bytes = buf.getvalue()
    sha = hashlib.sha256(tar_bytes).hexdigest()

    release_json = json.dumps(
        {
            "tag_name": "rust-v0.175.0",
            "assets": [
                {
                    "name": "codex-aarch64-apple-darwin.tar.gz",
                    "browser_download_url": "https://example.invalid/codex.tar.gz",
                    "digest": f"sha256:{sha}",
                }
            ],
        }
    ).encode("utf-8")

    def fake_download(url, dest, *, expected_sha256=None, timeout=300):
        dest.write_bytes(tar_bytes)
        actual = hashlib.sha256(tar_bytes).hexdigest()
        assert expected_sha256 == f"sha256:{sha}"
        return actual

    with (
        mock.patch.object(agent_installer, "_platform_info", return_value=("darwin", "arm64")),
        mock.patch.object(agent_installer, "_http_get_bytes", return_value=release_json),
        mock.patch.object(agent_installer, "_http_download_file", side_effect=fake_download),
    ):
        state = agent_installer.install_managed_sync("codex")

    assert state["status"] == "installed"
    assert state["version"] == "0.175.0"
    managed_bin, ver = agent_installer.detect_managed_binary("codex")
    assert managed_bin is not None
    assert managed_bin.is_file()
    assert os.access(managed_bin, os.X_OK)
    assert ver == "0.175.0"

    agent_installer.uninstall_managed("codex")
    assert agent_installer.detect_managed_binary("codex") == (None, None)


def test_agent_install_and_logout_endpoints_require_staff(tmp_path, settings):
    _make_agent_dirs(tmp_path, settings)
    regular = User.objects.create_user(username="reader", password="pw", is_staff=False)
    staff = User.objects.create_user(username="admin", password="pw", is_staff=True)

    c_reg = APIClient()
    c_reg.force_authenticate(user=regular)
    assert c_reg.post("/api/ai/agents/codex/install").status_code == 403

    c_staff = APIClient()
    c_staff.force_authenticate(user=staff)
    with mock.patch.object(
        agent_installer,
        "start_install",
        return_value={"status": "installing", "message": "Starting download…", "version": None},
    ):
        r = c_staff.post("/api/ai/agents/codex/install")
    assert r.status_code == 202
    assert r.json()["install_state"]["status"] == "installing"

    reg = c_staff.get("/api/ai/agents/registry")
    assert reg.status_code == 200
    by_id = {a["id"]: a for a in reg.json()["agents"]}
    assert by_id["codex"]["can_install_in_app"] is True
    assert by_id["claude"]["can_install_in_app"] is True
    assert by_id["gemini"]["can_install_in_app"] is True and by_id["gemini"]["can_sign_in"] is False
    assert "auth" in by_id["codex"]
    assert "login_session" in by_id["codex"]

    r_out = c_staff.post("/api/ai/agents/codex/logout")
    assert r_out.status_code == 200
    assert r_out.json()["auth"]["signed_in"] is False


def test_login_session_persists_across_workers_and_cancels_by_pid(tmp_path, settings):
    _make_agent_dirs(tmp_path, settings)
    agent_installer.invalidate_auth_cache()

    # Install a tiny fake codex binary that prints device-auth output and waits.
    ver_dir = tmp_path / "agent-data" / "codex" / "versions" / "0.175.0"
    ver_dir.mkdir(parents=True)
    fake_bin = ver_dir / "codex"
    fake_bin.write_text(
        "#!/bin/sh\n"
        "echo '1. Open https://auth.openai.com/codex/device'\n"
        "echo '2. Enter code ABCD-12345'\n"
        "sleep 30\n",
        encoding="utf-8",
    )
    os.chmod(fake_bin, 0o755)

    try:
        started = agent_installer.start_login("codex")
        assert started["status"] == "pending"
        assert started["verification_url"] == "https://auth.openai.com/codex/device"
        assert started["user_code"] == "ABCD-12345"

        # Simulate a different Gunicorn worker with empty in-memory dicts.
        with agent_installer._LOCK:
            proc = agent_installer._LOGIN_PROCS.pop("codex", None)
            agent_installer._LOGIN_STATE.clear()
        assert proc is not None

        from_other_worker = agent_installer.get_login_session("codex")
        assert from_other_worker["status"] == "pending"
        assert from_other_worker["verification_url"] == "https://auth.openai.com/codex/device"
        assert from_other_worker["user_code"] == "ABCD-12345"

        # Cancelling from the other worker terminates the subprocess by PID.
        cancelled = agent_installer.cancel_login("codex")
        assert cancelled["status"] == "idle"
        assert proc.wait(timeout=5) != 0
    finally:
        agent_installer.cancel_login("codex")


def test_auth_cache_busts_when_auth_file_appears_from_another_worker(tmp_path, settings):
    _make_agent_dirs(tmp_path, settings)
    agent_installer.invalidate_auth_cache()

    ver_dir = tmp_path / "agent-data" / "codex" / "versions" / "0.175.0"
    ver_dir.mkdir(parents=True)
    fake_bin = ver_dir / "codex"
    fake_bin.write_text("#!/bin/sh\necho 'Logged in using ChatGPT'\nexit 0\n", encoding="utf-8")
    os.chmod(fake_bin, 0o755)

    first = agent_installer.check_auth_status("codex")
    assert first["signed_in"] is False

    # Simulate another worker completing login and writing auth.json.
    auth_file = tmp_path / "agent-data" / "codex" / "home" / "auth.json"
    auth_file.parent.mkdir(parents=True, exist_ok=True)
    auth_file.write_text('{"tokens": {"access_token": "tok"}}', encoding="utf-8")

    # Even without force=True or invalidate_auth_cache(), the fingerprint change busts the cache.
    second = agent_installer.check_auth_status("codex")
    assert second["signed_in"] is True
    assert "Logged in" in second["detail"]


def _fake_version(agent_dir, version, *, at, runnable=True):
    folder = agent_dir / "codex" / "versions" / version
    folder.mkdir(parents=True)
    (folder / "codex").write_text("#!/bin/sh\n")
    (folder / "codex").chmod(0o755 if runnable else 0o644)
    os.utime(folder, (at, at))


def test_an_earlier_version_can_be_used_again_and_back(tmp_path, settings):
    _make_agent_dirs(tmp_path, settings)
    root = agent_installer.agent_data_dir.configured_agent_dir()
    for at, version in enumerate(("0.9.0", "0.10.0", "0.11.0"), 1_700_000_000):
        _fake_version(root, version, at=at)
    _fake_version(root, "0.12.0", at=1_700_000_009, runnable=False)
    agent_installer._point_current_at(root / "codex" / "versions", "0.11.0")
    assert agent_installer.kept_versions("codex") == ["0.10.0", "0.9.0"]  # by install time, and only usable ones

    staff = User.objects.create_user(username="admin", password="pw", is_staff=True)
    reader = User.objects.create_user(username="reader", password="pw")
    staff_client, reader_client = APIClient(), APIClient()
    staff_client.force_authenticate(user=staff)
    reader_client.force_authenticate(user=reader)
    url = "/api/ai/agents/codex/version"
    assert reader_client.post(url, {"version": "0.10.0"}, format="json").status_code == 403
    for bad in ("../../home", "0.12.0", "0.11.0", "current", "", None, 5, ["0.10.0"]):
        assert staff_client.post(url, {"version": bad}, format="json").status_code == 400, bad
    assert agent_installer.detect_managed_binary("codex")[1] == "0.11.0"

    done = staff_client.post(url, {"version": "0.10.0"}, format="json")
    assert done.status_code == 200 and done.json()["kept_versions"] == ["0.11.0", "0.9.0"]
    binary, version = agent_installer.detect_managed_binary("codex")
    assert version == "0.10.0" and binary == (root / "codex/versions/0.10.0/codex").resolve()
    assert staff_client.post(url, {"version": "0.11.0"}, format="json").status_code == 200
    assert agent_installer.detect_managed_binary("codex")[1] == "0.11.0"

    agent_installer._set_install_state("codex", {"status": "installing", "message": "Downloading", "version": None})
    assert staff_client.post(url, {"version": "0.10.0"}, format="json").status_code == 400


def test_clean_up_keeps_the_version_in_use_and_one_other(tmp_path, settings):
    _make_agent_dirs(tmp_path, settings)
    versions = agent_installer.agent_data_dir.configured_agent_dir() / "codex" / "versions"
    for at, version in enumerate(("0.9.0", "0.10.0", "0.11.0"), 1_700_000_000):
        _fake_version(versions.parent.parent, version, at=at)
        os.utime(versions / version / "codex", (at, at))
        os.utime(versions / version, (at, at))

    agent_installer._point_current_at(versions, "0.9.0")  # gone back to the oldest
    agent_runtime.cleanup_agent_storage("old_versions")
    assert sorted(p.name for p in versions.iterdir()) == ["0.11.0", "0.9.0", "current"]
    assert agent_installer.detect_managed_binary("codex")[1] == "0.9.0"
    assert agent_installer.kept_versions("codex") == ["0.11.0"]


@pytest.mark.django_db
def test_on_windows_no_agent_is_installed_or_started(tmp_path, settings, monkeypatch):
    settings.AGENT_DATA_DIR = tmp_path / "agent-data"
    for module in (agent_launch, agent_installer):
        monkeypatch.setattr(module, "sys", mock.Mock(platform="win32"))
    for agent_id in ("claude", "codex", "gemini"):
        for file_tools in (False, True):
            how = agent_launch.enforcement(agent_id, file_tools=file_tools)
            assert not how.enforced and "Windows" in how.detail
    assert not agent_installer.can_install_in_app("claude")
    with pytest.raises(agent_installer.AgentInstallError, match="Windows app"):
        agent_installer.start_install("claude")
    with pytest.raises(agent_installer.AgentInstallError, match="Windows app"):
        agent_installer.start_login("codex")
    with pytest.raises(agent_launch.AgentLaunchRefused, match="Windows app"):
        agent_runtime.build_cli_launch_spec("claude", "run-1", scratch_dir=tmp_path)
