"""manage.py upgrade refuses to migrate unless its restore point is usable. Synthetic data only.

Covers the checks that run before anything changes: disk space before the backup and again before
migrate, a failing or silently truncated pg_dump, a missing vault file, and the full read-back of the dump
(``pg_restore --list`` alone accepts a truncated custom-format dump).
"""

from __future__ import annotations

import json
import stat
from collections import namedtuple

import pytest
from django.contrib.auth import get_user_model

from caseorg_core.platform import tools, upgrade
from caseorg_core.platform.test_upgrade import _make_blob, _pretend_upgrade_needed

Usage = namedtuple("Usage", "total used free")


def _fake_pg_dump(tmp_path, monkeypatch, body: str):
    """Point tools.require('pg_dump') at a wrapper script around the real pg_dump."""
    real_require = tools.require
    real = real_require("pg_dump")
    script = tmp_path / "fake_pg_dump.sh"
    script.write_text(f'#!/bin/sh\nREAL="{real}"\n{body}\n')
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setattr(tools, "require", lambda key: str(script) if key == "pg_dump" else real_require(key))


def _no_migrate(monkeypatch):
    calls = []
    monkeypatch.setattr(upgrade, "run_migrate", lambda: calls.append("migrate") or "migrated")
    return calls


def _assert_nothing_changed(result, calls, settings, counts_before):
    assert result.code == upgrade.NOT_CHANGED, result.message
    assert "Nothing was changed" in result.message
    assert calls == []
    assert upgrade.pending_restore_point() is None
    assert {t: n for t, n in upgrade.row_counts().items() if not t.startswith(upgrade.VOLATILE_PREFIXES)} == {
        t: n for t, n in counts_before.items() if not t.startswith(upgrade.VOLATILE_PREFIXES)
    }


@pytest.fixture
def needs_upgrade(monkeypatch, settings, tmp_path):
    settings.RESTORE_POINT_DIR = tmp_path / "rp"
    get_user_model().objects.create_user("backup-owner", password="a-long-test-password")
    _pretend_upgrade_needed(monkeypatch)
    return _no_migrate(monkeypatch)


@pytest.mark.django_db(transaction=True)
def test_disk_space_is_checked_again_after_the_backup(monkeypatch, settings, tmp_path, needs_upgrade):
    real_usage = upgrade.shutil.disk_usage
    seen = []

    def usage(path):
        seen.append(path)
        return real_usage(path) if len(seen) == 1 else Usage(1, 1, 0)

    monkeypatch.setattr(upgrade.shutil, "disk_usage", usage)
    before = upgrade.row_counts()
    result = upgrade.run_upgrade()
    _assert_nothing_changed(result, needs_upgrade, settings, before)
    assert len(seen) == 2 and "disk space" in result.message
    assert [s["step"] for s in result.steps] == ["restore_point", "disk_space"]
    folder, = settings.RESTORE_POINT_DIR.iterdir()  # the good restore point is kept, not marked pending
    assert json.loads((folder / "result.json").read_text())["code"] == upgrade.NOT_CHANGED


@pytest.mark.django_db(transaction=True)
def test_failing_pg_dump_refuses_to_migrate(monkeypatch, settings, tmp_path, needs_upgrade):
    _fake_pg_dump(tmp_path, monkeypatch, 'echo "pg_dump: error: synthetic failure" >&2; exit 1')
    before = upgrade.row_counts()
    result = upgrade.run_upgrade()
    _assert_nothing_changed(result, needs_upgrade, settings, before)
    assert "synthetic failure" in result.message
    assert list(settings.RESTORE_POINT_DIR.iterdir()) == []


@pytest.mark.django_db(transaction=True)
def test_truncated_dump_refuses_to_migrate(monkeypatch, settings, tmp_path, needs_upgrade):
    # Exit 0 with a dump cut to two thirds: the table of contents is intact, the data is not.
    _fake_pg_dump(tmp_path, monkeypatch, '\n'.join([
        '"$REAL" "$@" || exit $?',
        'for a; do f="$a"; done',
        'n=$(wc -c < "$f")',
        'head -c $((n * 2 / 3)) "$f" > "$f.cut" && mv "$f.cut" "$f"',
    ]))
    before = upgrade.row_counts()
    result = upgrade.run_upgrade()
    _assert_nothing_changed(result, needs_upgrade, settings, before)
    assert "could not be verified" in result.message
    assert list(settings.RESTORE_POINT_DIR.iterdir()) == []


@pytest.mark.django_db(transaction=True)
def test_missing_vault_file_refuses_to_migrate(settings, tmp_path, needs_upgrade):
    blob = _make_blob(tmp_path)
    blob.path.chmod(0o644)
    blob.path.unlink()
    before = upgrade.row_counts()
    result = upgrade.run_upgrade()
    _assert_nothing_changed(result, needs_upgrade, settings, before)
    assert "Vault check failed" in result.message
    assert list(settings.RESTORE_POINT_DIR.iterdir()) == []


@pytest.mark.django_db(transaction=True)
def test_backup_is_read_back_and_hashed_before_migrate(monkeypatch, settings, tmp_path):
    settings.RESTORE_POINT_DIR = tmp_path / "rp"
    get_user_model().objects.create_user("backup-owner", password="a-long-test-password")
    _pretend_upgrade_needed(monkeypatch)
    order = []
    real_verify = upgrade.verify_dump

    def tracked_verify(dump, expected=None):
        real_verify(dump, expected)
        order.append("verify_dump")

    def migrate():
        assert (upgrade.pending_restore_point() / "db.dump").is_file()
        order.append("migrate")
        return "synthetic migrate"

    monkeypatch.setattr(upgrade, "verify_dump", tracked_verify)
    monkeypatch.setattr(upgrade, "run_migrate", migrate)
    result = upgrade.run_upgrade()
    assert result.code == upgrade.OK, result.message
    assert order == ["verify_dump", "migrate"]
    folder = upgrade.Path(result.restore_point)
    manifest = json.loads((folder / "manifest.json").read_text())
    assert manifest["db_dump_sha256"] == upgrade._sha256(folder / "db.dump")
    assert upgrade.pending_restore_point() is None  # success clears the marker


def test_verify_dump_rejects_checksum_mismatch_and_garbage(tmp_path):
    dump = tmp_path / "db.dump"
    dump.write_bytes(b"PGDMP not really a dump")
    with pytest.raises(upgrade.UpgradeError, match="checksum"):
        upgrade.verify_dump(dump, "0" * 64)
    with pytest.raises(upgrade.UpgradeError, match="could not be verified"):
        upgrade.verify_dump(dump)
    dump.write_bytes(b"")
    with pytest.raises(upgrade.UpgradeError, match="missing or empty"):
        upgrade.verify_dump(dump)


def test_prune_never_removes_a_pending_restore_point(tmp_path):
    root = tmp_path / "rp"
    root.mkdir()
    for stamp in ("20260101", "20260102", "20260103", "20260104", "20260105"):
        d = root / f"{stamp}T000000Z_0.8.0_to_0.9.0"
        d.mkdir()
        (d / "manifest.json").write_text("{}")
    (root / "20260101T000000Z_0.8.0_to_0.9.0" / upgrade.PENDING).write_text("{}")
    upgrade.prune_restore_points(root)
    assert sorted(p.name[:8] for p in root.iterdir()) == ["20260101", "20260104", "20260105"]
    assert upgrade.pending_restore_point(root).name.startswith("20260101")


@pytest.mark.parametrize("server,tool,ok", [
    (160016, "pg_restore (PostgreSQL) 17.12 (Debian)", False),
    (160016, "pg_restore (PostgreSQL) 16.16 (Homebrew)", True),
    (170008, "pg_restore (PostgreSQL) 17.12", True),
    (160016, None, False),
])
def test_restore_tool_preflight_before_schema_change(monkeypatch, server, tool, ok):
    monkeypatch.setattr(tools, "run_version", lambda key: tool)
    if ok:
        upgrade.check_restore_tool(server)
    else:
        with pytest.raises(upgrade.UpgradeError, match="pg_restore"):
            upgrade.check_restore_tool(server)
