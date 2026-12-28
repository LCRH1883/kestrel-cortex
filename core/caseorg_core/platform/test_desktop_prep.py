"""Tests for desktop platform prep: setup API, desktop config, SPA fallback, serve_desktop, and backup/restore CLI."""

from __future__ import annotations

import hashlib
import io
import json
import tarfile
from pathlib import Path
from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import override_settings
from rest_framework.test import APIClient

from caseorg_core.audit import actions
from caseorg_core.audit.models import AuditEvent
from caseorg_core.platform import backups, desktop_config, desktop_server, headers, version
from caseorg_core.platform.models import BackupRecord

pytestmark = pytest.mark.django_db
STRONG_PASSWORD = "Synthetic-Owner-Pass-2026!"


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _make_backup_dir(
    root: Path,
    *,
    db_bytes: bytes = b"PGDMP-synthetic",
    vault_entries: list[tuple[str, bytes]] | None = None,
    tamper_db: bool = False,
    unsafe_vault_member: str | None = None,
    symlink_vault_member: str | None = None,
) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    db_dump = root / "db.dump"
    db_dump.write_bytes(db_bytes)

    vault_tar = root / "vault.tar"
    with tarfile.open(vault_tar, "w") as tf:
        for arcname, payload in (vault_entries if vault_entries is not None else [("blobs/ab/cd/testblob", b"synthetic")]):
            info = tarfile.TarInfo(name=arcname)
            info.size = len(payload)
            info.mode = 0o444
            tf.addfile(info, io.BytesIO(payload))
        if unsafe_vault_member:
            info = tarfile.TarInfo(name=unsafe_vault_member)
            info.size = 4
            tf.addfile(info, io.BytesIO(b"evil"))
        if symlink_vault_member:
            info = tarfile.TarInfo(name=symlink_vault_member)
            info.type = tarfile.SYMTYPE
            info.linkname = "/etc/passwd"
            tf.addfile(info)

    manifest = {
        "format": "case-organizer-backup/1",
        "created_at": "2026-12-08T00:00:00Z",
        "version": "0.9.0",
        "files": {
            "db.dump": {"sha256": _sha256_bytes(db_bytes), "bytes": len(db_bytes)},
            "vault.tar": {"sha256": _sha256_bytes(vault_tar.read_bytes()), "bytes": vault_tar.stat().st_size},
        },
    }
    (root / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    if tamper_db:
        db_dump.write_bytes(db_bytes + b"-tampered")
    return root


def _pack_backup_archive(backup_dir: Path, archive_path: Path) -> Path:
    with tarfile.open(archive_path, "w:gz") as gz:
        for name in ("manifest.json", "db.dump", "vault.tar"):
            gz.add(backup_dir / name, arcname=name)
    return archive_path


# ---------------------------------------------------------------- First-run setup API


def test_setup_lifecycle_and_session_needs_setup():
    User = get_user_model()
    assert User.objects.count() == 0

    client = APIClient()
    sess = client.get("/api/auth/session")
    assert sess.status_code == 200
    assert sess.json() == {"authenticated": False, "needs_setup": True}

    status = client.get("/api/setup")
    assert status.status_code == 200
    body = status.json()
    assert body["needs_setup"] is True
    assert body["mode"] in ("desktop", "server")
    assert body["version"]

    # Mismatched confirm_password -> 400
    bad = client.post(
        "/api/setup",
        {"username": "owner", "password": STRONG_PASSWORD, "confirm_password": "different-password"},
        format="json",
    )
    assert bad.status_code == 400
    assert "match" in bad.json()["detail"].lower()

    # Too short password -> 400
    weak = client.post("/api/setup", {"username": "owner", "password": "123"}, format="json")
    assert weak.status_code == 400

    # Valid setup -> 201, logs in, creates superuser + audit event
    created = client.post(
        "/api/setup",
        {"username": "owner", "password": STRONG_PASSWORD, "confirm_password": STRONG_PASSWORD},
        format="json",
    )
    assert created.status_code == 201
    assert created.json() == {"authenticated": True, "username": "owner", "needs_setup": False}

    owner = User.objects.get(username="owner")
    assert owner.is_staff and owner.is_superuser and owner.is_active
    assert AuditEvent.objects.filter(action=actions.SETUP_OWNER, actor=owner).exists()

    # Session now authenticated and needs_setup is False
    sess_after = client.get("/api/auth/session")
    assert sess_after.status_code == 200
    body = sess_after.json()
    body.pop("limits")  # when this sign-in ends: test_session_limits.py
    assert body == {"authenticated": True, "username": "owner", "needs_setup": False,
                    "server_owner": version.EDITION == "server"}

    # Second setup attempt rejected with 403
    again = client.post(
        "/api/setup",
        {"username": "second", "password": STRONG_PASSWORD, "confirm_password": STRONG_PASSWORD},
        format="json",
    )
    assert again.status_code == 403


def test_setup_rejects_non_loopback_unless_explicitly_allowed(monkeypatch):
    client = APIClient()
    monkeypatch.delenv("CASEORG_SETUP_ALLOW_REMOTE", raising=False)

    remote_get = client.get("/api/setup", REMOTE_ADDR="203.0.113.10")
    assert remote_get.status_code == 403

    fwd_post = client.post(
        "/api/setup",
        {"username": "owner", "password": STRONG_PASSWORD},
        format="json",
        REMOTE_ADDR="127.0.0.1",
        HTTP_X_FORWARDED_FOR="198.51.100.7",
    )
    assert fwd_post.status_code == 403

    monkeypatch.setenv("CASEORG_SETUP_ALLOW_REMOTE", "1")
    allowed = client.get("/api/setup", REMOTE_ADDR="203.0.113.10")
    assert allowed.status_code == 200
    assert allowed.json()["needs_setup"] is True


# ---------------------------------------------------------------- Desktop config helpers


def test_derive_data_paths_with_and_without_data_dir(tmp_path):
    repo_root = tmp_path / "repo"

    default_paths = desktop_config.derive_data_paths({}, repo_root)
    assert default_paths["DATA_DIR"] is None
    assert default_paths["VAULT_DIR"] == repo_root / "vault"
    assert default_paths["BACKUP_DIR"] == repo_root / "vault" / "_backups"
    assert default_paths["AGENT_DATA_DIR"] == repo_root / "agent-data"
    assert default_paths["RESTORE_POINT_DIR"] is None

    data_root = tmp_path / "appdata"
    derived = desktop_config.derive_data_paths({"DATA_DIR": str(data_root)}, repo_root)
    assert derived["DATA_DIR"] == data_root
    assert derived["VAULT_DIR"] == data_root / "vault"
    assert derived["BACKUP_DIR"] == data_root / "backups"
    assert derived["AGENT_DATA_DIR"] == data_root / "agent-data"
    assert derived["RESTORE_POINT_DIR"] == str(data_root / "restore-points")

    # Individual overrides still win over DATA_DIR defaults
    custom_vault = tmp_path / "custom-vault"
    overridden = desktop_config.derive_data_paths(
        {"DATA_DIR": str(data_root), "VAULT_DIR": str(custom_vault)},
        repo_root,
    )
    assert overridden["VAULT_DIR"] == custom_vault
    assert overridden["BACKUP_DIR"] == data_root / "backups"


def test_derive_hosts_and_origins_from_public_url():
    hosts, origins = desktop_config.derive_hosts_and_origins({"PUBLIC_URL": "https://cases.example.com:8443/app"})
    assert hosts == ["localhost", "127.0.0.1", "app", "cases.example.com"]
    assert "https://cases.example.com:8443" in origins

    # Explicit overrides are respected verbatim
    hosts2, origins2 = desktop_config.derive_hosts_and_origins(
        {
            "PUBLIC_URL": "https://cases.example.com",
            "DJANGO_ALLOWED_HOSTS": "only.example.org",
            "DJANGO_CSRF_TRUSTED_ORIGINS": "https://only.example.org",
        }
    )
    assert hosts2 == ["only.example.org"]
    assert origins2 == ["https://only.example.org"]


def test_resolve_mode_and_normalize_base_path():
    assert desktop_config.resolve_mode({}) == "server"
    assert desktop_config.resolve_mode({"CASEORG_EDITION": "desktop"}) == "desktop"
    assert desktop_config.resolve_mode({"CASEORG_MODE": "desktop", "CASEORG_EDITION": "server"}) == "desktop"
    assert desktop_config.normalize_base_path(None) == "/"
    assert desktop_config.normalize_base_path("/") == "/"
    assert desktop_config.normalize_base_path("/caseorg/") == "/caseorg"
    assert desktop_config.normalize_base_path("caseorg") == "/caseorg"


# ---------------------------------------------------------------- SPA fallback serving


def test_spa_fallback_serves_index_and_rejects_missing_assets(tmp_path):
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<!doctype html><html><body>SPA</body></html>", encoding="utf-8")

    client = APIClient()
    with override_settings(WEB_DIST_DIR=dist):
        for route in ("/", "/c/C1/case", "/settings", "/settings/backups"):
            resp = client.get(route)
            assert resp.status_code == 200
            assert b"SPA" in resp.content
            assert resp["Content-Security-Policy"] == headers.CONTENT_SECURITY_POLICY
            assert resp["X-Content-Type-Options"] == "nosniff"

        for missing_asset in ("/assets/missing.js", "/pdfjs/pdf.worker.wasm", "/chunk.css", "/logo.png"):
            resp = client.get(missing_asset)
            assert resp.status_code == 404

        # API and MCP are never swallowed by SPA fallback
        assert client.get("/api/health/live").json() == {"ok": True}
        assert client.get("/api/does-not-exist").status_code == 404
        assert client.get("/mcp").status_code == 405


# ---------------------------------------------------------------- serve_desktop helpers


def test_serve_desktop_socket_binding_and_ready_payload():
    sock, port = desktop_server.bind_loopback_socket(0)
    try:
        assert port > 0
        assert sock.getsockname()[0] == "127.0.0.1"
        payload = desktop_server.ready_payload(port)
        assert payload == {"status": "ready", "url": f"http://127.0.0.1:{port}", "port": port}
    finally:
        sock.close()

    with override_settings(ALLOWED_HOSTS=["app"], CSRF_TRUSTED_ORIGINS=[]):
        desktop_server.configure_runtime_origins(45123, allow_origins=["tauri://localhost"])
        from django.conf import settings

        assert "127.0.0.1" in settings.ALLOWED_HOSTS
        assert "localhost" in settings.ALLOWED_HOSTS
        assert "http://127.0.0.1:45123" in settings.CSRF_TRUSTED_ORIGINS
        assert "tauri://localhost" in settings.CSRF_TRUSTED_ORIGINS


# ---------------------------------------------------------------- manage.py backup & restore


@pytest.fixture
def readable_dump():
    """These backups hold no real database part; reading one is covered by test_backup_check.py."""
    facts = {"counts": {"auth_user": 1}, "django_migrations": [], "documents_blob": []}
    with patch("caseorg_core.platform.backup_check.dump_facts", return_value=facts):
        yield


def test_restore_dry_run_verifies_directory_and_archive(tmp_path, readable_dump):
    bdir = _make_backup_dir(tmp_path / "dir-backup")
    archive = _pack_backup_archive(bdir, tmp_path / "backup.tar.gz")

    out = io.StringIO()
    call_command("restore", str(bdir), "--json", stdout=out)
    res_dir = json.loads(out.getvalue())
    assert res_dir["verified"] is True
    assert res_dir["restored"] is False
    assert res_dir["source_kind"] == "directory"
    assert res_dir["vault_files"] == 1

    out2 = io.StringIO()
    call_command("restore", str(archive), "--json", stdout=out2)
    res_arc = json.loads(out2.getvalue())
    assert res_arc["verified"] is True
    assert res_arc["restored"] is False
    assert res_arc["source_kind"] == "archive"
    assert res_arc["vault_files"] == 1


def test_restore_rejects_tampered_checksum_and_tar_traversal(tmp_path):
    tampered = _make_backup_dir(tmp_path / "tampered", tamper_db=True)
    with pytest.raises(CommandError, match="Checksum mismatch"):
        call_command("restore", str(tampered))

    traversal = _make_backup_dir(tmp_path / "traversal", unsafe_vault_member="../escape.txt")
    with pytest.raises(CommandError, match="Unsafe archive entry"):
        call_command("restore", str(traversal))

    symlink = _make_backup_dir(tmp_path / "symlink", symlink_vault_member="blobs/badlink")
    with pytest.raises(CommandError, match="Unsafe archive entry"):
        call_command("restore", str(symlink))

    # Outer .tar.gz path traversal is also rejected before extraction
    bad_outer = tmp_path / "bad-outer.tar.gz"
    with tarfile.open(bad_outer, "w:gz") as gz:
        info = tarfile.TarInfo(name="../../escape.txt")
        info.size = 4
        gz.addfile(info, io.BytesIO(b"nope"))
    with pytest.raises(CommandError, match="Unsafe archive entry"):
        call_command("restore", str(bad_outer))


def test_restore_refuses_non_empty_target_without_force(tmp_path, readable_dump):
    bdir = _make_backup_dir(tmp_path / "non-empty-check")
    with pytest.raises(backups.BackupError, match="not empty"):
        backups.restore_backup(bdir, yes=True, force=False)


def test_backup_command_json_output_and_output_dir(tmp_path):
    out_dir = tmp_path / "custom-backups"
    out_dir.mkdir()
    fake_file = out_dir / "cortex-case-backup-20261208T000000Z.tar.gz"
    fake_file.write_bytes(b"synthetic-archive")
    rec = BackupRecord.objects.create(
        stamp="20261208T000000Z",
        trigger=BackupRecord.Trigger.MANUAL,
        status=BackupRecord.Status.OK,
        include_vault=True,
        size_bytes=fake_file.stat().st_size,
        sha256="a" * 64,
        filename=fake_file.name,
        directory=str(out_dir),
    )

    out = io.StringIO()
    with patch("caseorg_core.platform.backups.create_backup", return_value=rec) as mock_create:
        call_command("backup", "--output", str(out_dir), "--json", stdout=out)

    mock_create.assert_called_once()
    assert mock_create.call_args.kwargs["output_dir"] == out_dir
    payload = json.loads(out.getvalue())
    assert payload["filename"] == fake_file.name
    assert payload["path"] == str(fake_file)
