"""Record counts in backups, and Settings → Backups → Check this backup. Made-up data; real pg_dump and pg_restore."""

from __future__ import annotations

import hashlib
import json
import shutil
import tarfile
from pathlib import Path

import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from rest_framework.test import APIClient

from caseorg_core.audit import actions
from caseorg_core.audit.models import AuditEvent
from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import vault
from caseorg_core.documents.models import Blob, StorageVolume
from caseorg_core.platform import backup_check, backups, upgrade, version
from caseorg_core.platform.models import BackupRecord

pytestmark = pytest.mark.django_db(transaction=True)
CONTENT = b"synthetic evidence bytes"
SHA = hashlib.sha256(CONTENT).hexdigest()


@pytest.fixture
def world(tmp_path, settings):
    settings.VAULT_DIR = tmp_path / "vault"
    settings.BACKUP_DIR = tmp_path / "backups"
    rel = f"inbox/blobs/{SHA[:2]}/{SHA[2:4]}/{SHA}"
    path = settings.VAULT_DIR / rel
    path.parent.mkdir(parents=True)
    path.write_bytes(CONTENT)
    Blob.objects.create(sha256=SHA, size=len(CONTENT), relative_path=rel, media_type="text/plain")
    return get_user_model().objects.create_user("line\nbreak\\.", password="x", is_staff=True)


def _manifest(record) -> dict:
    with tarfile.open(backups.resolve_archive_path(record)) as gz:
        return json.loads(gz.extractfile("manifest.json").read())


def _rebuilt(record, work: Path, change, *, prints=True) -> BackupRecord:
    """The same backup with ``change(folder, manifest)`` applied, its fingerprints made to fit again."""
    shutil.rmtree(work, ignore_errors=True)
    path = backups.resolve_archive_path(record)
    with tarfile.open(path) as gz:
        gz.extractall(work, filter="data")
    manifest = json.loads((work / "manifest.json").read_text())
    change(work, manifest)
    if prints:
        for name in ("db.dump", "vault.tar"):
            manifest["files"][name]["sha256"] = hashlib.sha256((work / name).read_bytes()).hexdigest()
    (work / "manifest.json").write_text(json.dumps(manifest))
    with tarfile.open(path, "w:gz") as gz:
        for name in ("db.dump", "vault.tar", "manifest.json"):
            gz.add(work / name, arcname=name)
    record.sha256 = hashlib.sha256(path.read_bytes()).hexdigest()
    record.save(update_fields=["sha256"])
    return record


def test_a_backup_counts_its_records_and_a_check_finds_it_good(world):
    record = backups.create_backup(user=world)
    counts = _manifest(record)["row_counts"]
    assert counts["auth_user"] == 1 and counts["documents_blob"] == 1
    assert counts["core_backuprecord"] == 0  # counted in the copy itself, not in the database afterwards
    before = upgrade.row_counts()

    api = APIClient()
    api.force_authenticate(world)
    result = api.post(f"/api/settings/backups/{record.pk}/check").json()
    assert result == {"ok": True, "problem": None, "part": "", "detail": "", "made_at": result["made_at"],
                      "version": version.APP_VERSION, "records": sum(counts.values()), "files": 1,
                      "counts_compared": True, "files_away": 0, "files_missing": 0}
    after = upgrade.row_counts()
    assert {t for t in after if after[t] != before[t]} <= {"audit_auditevent", "sync_identity", "sync_syncchange"}
    assert AuditEvent.objects.filter(action=actions.BACKUP_CHECKED).count() == 1
    assert (Path(record.directory) / record.filename).is_file()


def test_a_backup_holds_every_place_the_vault_keeps_files(world, settings):
    case = Proceeding.objects.create(code="C1", title="Made up")
    places = {}
    for name, rel in (("case", lambda sha: vault.blob_relative_path(sha, proceeding=case)),
                      ("older", vault.legacy_blob_relative_path)):
        content = f"synthetic {name}".encode()
        sha = hashlib.sha256(content).hexdigest()
        path = settings.VAULT_DIR / rel(sha)
        path.parent.mkdir(parents=True)
        path.write_bytes(content)
        Blob.objects.create(sha256=sha, size=len(content), relative_path=rel(sha), media_type="text/plain",
                            proceeding=case if name == "case" else None)
        places[rel(sha)] = content
    places[f"inbox/blobs/{SHA[:2]}/{SHA[2:4]}/{SHA}"] = CONTENT
    (settings.VAULT_DIR / "tmp").mkdir(exist_ok=True)
    (settings.VAULT_DIR / "tmp" / "half.part").write_bytes(b"not evidence")

    record = backups.create_backup()
    with tarfile.open(backups.resolve_archive_path(record)) as gz, tarfile.open(fileobj=gz.extractfile("vault.tar")) as tf:
        assert {m.name: tf.extractfile(m).read() for m in tf if m.isfile()} == places
    result = backups.check_backup(record)
    assert result["ok"] and result["files"] == 3 and result["files_missing"] == 0


def test_damage_is_found_wherever_it_is(world, tmp_path):
    record = backups.create_backup()
    path = backups.resolve_archive_path(record)
    good = path.read_bytes()

    def problem():
        result = backups.check_backup(record)
        assert result["ok"] is False and "Nothing was changed" in result["detail"]
        return result["problem"], result["part"]

    path.write_bytes(good[:len(good) // 2])
    assert problem() == ("damaged", "archive")
    path.write_bytes(good[:-200] + bytes([good[-200] ^ 1]) + good[-199:])
    assert problem()[0] == "damaged"
    path.write_bytes(good)

    def other_file(work, manifest):
        with tarfile.open(work / "vault.tar", "w") as tf:
            (work / SHA).write_bytes(CONTENT + b"!")
            tf.add(work / SHA, arcname=f"inbox/blobs/{SHA[:2]}/{SHA[2:4]}/{SHA}")

    _rebuilt(record, tmp_path / "w", other_file)
    assert problem() == ("damaged", "files")
    path.write_bytes(good)

    _rebuilt(record, tmp_path / "w", lambda work, m: (work / "db.dump").write_bytes((work / "db.dump").read_bytes()[:-900]))
    assert problem() == ("damaged", "database")
    path.write_bytes(good)

    _rebuilt(record, tmp_path / "w", lambda work, m: m["row_counts"].update(auth_user=7))
    assert problem() == ("damaged", "counts")
    path.write_bytes(good)

    _rebuilt(record, tmp_path / "w", lambda work, m: m["files"]["db.dump"].update(sha256="0" * 64), prints=False)
    assert problem() == ("damaged", "database")
    path.unlink()
    assert backups.check_backup(record)["problem"] == "missing"


def test_a_good_backup_is_good_when_the_temporary_folder_is_a_link(world, tmp_path, monkeypatch):
    """As on every Mac, where /var is a link to /private/var."""
    (tmp_path / "real").mkdir()
    (tmp_path / "link").symlink_to(tmp_path / "real")
    record = backups.create_backup()
    monkeypatch.setattr(backup_check.tempfile, "tempdir", str(tmp_path / "link"))
    result = backups.check_backup(record)
    assert result["ok"] is True, result


def test_an_older_backup_without_counts_is_still_read_to_the_end(world, tmp_path):
    record = _rebuilt(backups.create_backup(), tmp_path / "w", lambda work, m: m.pop("row_counts"))
    result = backups.check_backup(record)
    assert result["ok"] is True and result["counts_compared"] is False and result["records"] > 0


def test_a_backup_from_a_newer_app_is_refused_before_anything_changes(world, tmp_path):
    record = _rebuilt(backups.create_backup(), tmp_path / "w", lambda work, m: m.update(version="99.0.0"))
    assert backups.check_backup(record)["problem"] == "newer"
    before = upgrade.row_counts()
    with pytest.raises(CommandError, match="newer version"):
        call_command("restore", str(backups.resolve_archive_path(record)), "--yes", "--force")
    assert upgrade.row_counts() == before
    known = {"django_migrations": [("sync", "0001_initial")]}
    assert not backup_check.newer_than_this_app({"version": version.APP_VERSION}, known)
    assert not backup_check.newer_than_this_app({}, known)  # scripts/backup.sh names no version
    assert backup_check.newer_than_this_app({}, {"django_migrations": [("sync", "9999_from_later")]})


def test_files_that_are_not_in_the_backup_are_counted(world):
    drive = StorageVolume.objects.create(label="Evidence-02")
    for n, volume in ((1, drive), (2, None)):
        Blob.objects.create(sha256=str(n) * 64, size=1, relative_path=f"blobs/{n}", media_type="text/plain", volume=volume)
    result = backups.check_backup(backups.create_backup())
    assert result["ok"] is True and (result["files_away"], result["files_missing"]) == (1, 1)


def test_too_little_space_and_who_may_check(world, monkeypatch):
    record = backups.create_backup()
    plain = APIClient()
    plain.force_authenticate(get_user_model().objects.create_user("plain"))
    assert plain.post(f"/api/settings/backups/{record.pk}/check").status_code == 403
    staff = APIClient()
    staff.force_authenticate(world)
    assert staff.post("/api/settings/backups/999999/check").status_code == 404
    monkeypatch.setattr(backup_check.shutil, "disk_usage", lambda path: shutil._ntuple_diskusage(1, 1, 0))
    assert staff.post(f"/api/settings/backups/{record.pk}/check").json()["problem"] == "no_space"
    failed = BackupRecord.objects.create(stamp="f", status="failed")
    assert staff.post(f"/api/settings/backups/{failed.pk}/check").json()["problem"] == "failed"
