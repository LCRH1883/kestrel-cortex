"""The Health row for disk encryption. ``fdesetup`` is always faked here."""

import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from caseorg_core.platform import disk_encryption


@pytest.fixture
def mac(monkeypatch, settings):
    settings.CASEORG_MODE = "desktop"
    monkeypatch.setattr(disk_encryption.sys, "platform", "darwin")
    calls = []

    def answer(out):
        def run(args, **kwargs):
            calls.append((args, kwargs))
            if isinstance(out, Exception):
                raise out
            return SimpleNamespace(stdout=out, returncode=0)

        monkeypatch.setattr(disk_encryption.subprocess, "run", run)
        return disk_encryption.disk_encryption_checks()["disk_encryption"]

    answer.calls = calls
    return answer


@pytest.mark.parametrize(("out", "status", "ok"), [
    ("FileVault is On.\n", "ok", True),
    ("FileVault is Off.\n", "warn", False),
    ("FileVault is On.\nEncryption in progress: Percent completed = 40\n", "ok", True),
    ("FileVault is On.\nDecryption in progress: Percent completed = 40\n", "warn", False),
    ("something new", "not_checked", True),
    ("", "not_checked", True),
    (OSError("missing"), "not_checked", True),
    (subprocess.TimeoutExpired("fdesetup", 3), "not_checked", True),
])
def test_filevault_answers(mac, out, status, ok):
    row = mac(out)
    assert (row["status"], row["ok"], row["optional"]) == (status, ok, True)
    if status == "warn":
        assert "System Settings" in row["detail"]
    args, kwargs = mac.calls[0]
    assert args == ["/usr/bin/fdesetup", "status"] and kwargs["timeout"] <= 5


def test_files_on_another_drive_are_said_not_to_be_checked(mac, settings):
    settings.VAULT_DIR = Path("/Volumes/Synthetic/vault")
    assert "another drive" in mac("FileVault is On.\n")["detail"]


@pytest.mark.parametrize("platform", ["win32", "linux"])
def test_windows_and_linux_are_not_checked(monkeypatch, settings, platform):
    settings.CASEORG_MODE = "desktop"
    monkeypatch.setattr(disk_encryption.sys, "platform", platform)
    monkeypatch.setattr(disk_encryption.subprocess, "run", lambda *a, **k: pytest.fail("must not run anything"))
    assert disk_encryption.disk_encryption_checks()["disk_encryption"]["status"] == "not_checked"


@pytest.mark.django_db
def test_the_server_never_runs_it_and_the_desktop_health_shows_it(monkeypatch, settings, client, django_user_model):
    client.force_login(django_user_model.objects.create_user("health-user"))
    settings.CASEORG_MODE = "server"
    monkeypatch.setattr(disk_encryption, "_macos", lambda: pytest.fail("must not run on the server"))
    monkeypatch.setattr(disk_encryption.sys, "platform", "darwin")
    assert "disk_encryption" not in client.get("/api/health").json()["checks"]
    settings.CASEORG_MODE = "desktop"
    monkeypatch.setattr(disk_encryption, "_macos", lambda: disk_encryption._row("warn", "synthetic"))
    assert client.get("/api/health").json()["checks"]["disk_encryption"]["ok"] is False
