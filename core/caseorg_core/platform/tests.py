"""verify_vault, Inbox import from the import drawer, evidence badges and health coverage."""

import json
import os
import uuid

import pytest
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from rest_framework.test import APIClient

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import fixtures, scope, vault
from caseorg_core.documents.models import Acquisition, Blob, EvidenceItem, UseGrant
from caseorg_core.extraction.models import ExtractionRun
from caseorg_core.review.models import InboxEntry, Restriction

PASSWORD = "a-long-test-password"


# ---------------------------------------------------------------- verify_vault


def store(data: bytes) -> Blob:
    import io

    blob, _ = vault.commit(vault.receive(io.BytesIO(data)), "application/octet-stream")
    return blob


def run_verify(*args) -> tuple[int, str, str]:
    from io import StringIO

    out, err = StringIO(), StringIO()
    try:
        call_command("verify_vault", *args, stdout=out, stderr=err)
        code = 0
    except SystemExit as exc:
        code = exc.code
    return code, out.getvalue(), err.getvalue()


@pytest.mark.django_db
def test_verify_vault_passes_for_intact_blobs():
    store(b"first synthetic exhibit")
    store(b"second synthetic exhibit")
    code, out, _ = run_verify()
    assert code == 0
    assert "2 blob(s) checked" in out and "all intact" in out

    code, out, _ = run_verify("--json")
    report = json.loads(out)
    assert code == 0 and report["passed"] is True
    assert report["checked"] == 2 and report["ok"] == 2 and report["problems"] == []


@pytest.mark.django_db
def test_verify_vault_reports_missing_blob():
    good = store(b"kept")
    gone = store(b"deleted behind the app's back")
    os.chmod(gone.path, 0o644)
    gone.path.unlink()

    code, out, err = run_verify()
    assert code == 1
    assert f"blob {gone.id}" in out and "missing" in out
    assert "FAILED: missing 1" in err

    code, out, _ = run_verify("--json")
    report = json.loads(out)
    assert code == 1 and report["passed"] is False
    assert [p["blob_id"] for p in report["problems"]] == [gone.id]
    assert report["problems"][0]["problems"] == ["missing"]
    assert report["ok"] == 1 and good.id not in [p["blob_id"] for p in report["problems"]]


@pytest.mark.django_db
def test_verify_vault_reports_tampered_and_writable_blob():
    blob = store(b"Invoice 1001: $4,200")
    os.chmod(blob.path, 0o644)
    blob.path.write_bytes(b"Invoice 1001: $9,200")  # same size, different bytes; left writable

    code, out, _ = run_verify("--json")
    report = json.loads(out)
    assert code == 1
    assert report["problems"][0]["problems"] == ["writable", "hash_mismatch"]
    assert report["counts"]["hash_mismatch"] == 1 and report["counts"]["writable"] == 1


@pytest.mark.django_db
def test_verify_vault_reports_size_change_and_ignores_tmp():
    blob = store(b"short")
    os.chmod(blob.path, 0o644)
    blob.path.write_bytes(b"much longer than before")
    os.chmod(blob.path, 0o444)
    (blob.path.parents[3] / "tmp").mkdir(exist_ok=True)
    (blob.path.parents[3] / "tmp" / "abandoned.part").write_bytes(b"partial upload")

    code, out, _ = run_verify("--json")
    report = json.loads(out)
    assert code == 1
    assert report["problems"][0]["problems"] == ["size_mismatch", "hash_mismatch"]
    assert report["unreferenced_files"] == 0  # tmp/ is not part of the vault proper


# ---------------------------------------------------------------- API


@pytest.fixture
def client(db, monkeypatch):
    monkeypatch.setenv("DEMO_USERNAME", "tester")
    monkeypatch.setenv("DEMO_PASSWORD", PASSWORD)
    call_command("seed_demo", "--no-files")
    c = APIClient()
    assert c.login(username="tester", password=PASSWORD)
    return c


@pytest.fixture
def pdf():
    return fixtures.text_pdf([["Synthetic letter about balcony repairs"]])


def upload(client, data, proceeding, request_id=None, name="letter.pdf", **extra):
    payload = {
        "file": SimpleUploadedFile(name, data, content_type="application/pdf"),
        "request_id": request_id or uuid.uuid4().hex,
        **extra,
    }
    if proceeding is not None:
        payload["proceeding"] = proceeding
    return client.post("/api/imports", payload, format="multipart")


@pytest.mark.django_db(transaction=True)
@pytest.mark.parametrize("choice", ["inbox", "", None])
def test_import_to_inbox_is_visible_in_no_proceeding(client, pdf, choice):
    rid = uuid.uuid4().hex
    resp = upload(client, pdf, choice, request_id=rid)
    assert resp.status_code == 201, resp.content
    body = resp.json()
    assert body["inbox"] is True and body["proceeding"] is None

    acq = Acquisition.objects.get(request_id=rid)
    assert not UseGrant.objects.filter(acquisition=acq).exists()
    assert acq.inbox_entry.intake_status == InboxEntry.Status.UNREVIEWED
    for p in Proceeding.objects.all():
        assert not scope.visible_items(p).filter(pk=acq.evidence_item_id).exists()
        assert client.get(f"/api/proceedings/{p.code}/evidence/{body['label']}").status_code == 404

    # Retrying the same upload is idempotent.
    again = upload(client, pdf, choice, request_id=rid)
    assert again.status_code == 200 and again.json()["replayed"] is True
    assert Acquisition.objects.filter(request_id=rid).count() == 1

    inbox = client.get("/api/inbox").json()["results"]
    assert body["label"] in [r["label"] for r in inbox]


@pytest.mark.django_db(transaction=True)
def test_evidence_list_badges_and_flag_filter(client, pdf):
    label = upload(client, pdf, "C1").json()["label"]
    item = EvidenceItem.objects.get(label=label)
    Restriction.objects.create(
        item=item, category=Restriction.Category.PERSONAL_SENSITIVE, created_by=get_user_model().objects.first()
    )

    rows = {r["label"]: r for r in client.get("/api/proceedings/C1/evidence").json()}
    assert "restricted" in [f["code"] for f in rows[label]["flags"]]
    assert all("flags" in r for r in rows.values())

    flagged = client.get("/api/proceedings/C1/evidence?flag=restricted").json()
    assert label in [r["label"] for r in flagged]
    assert all(any(f["code"] == "restricted" for f in r["flags"]) for r in flagged)
    unflagged = client.get("/api/proceedings/C1/evidence?flag=none").json()
    assert label not in [r["label"] for r in unflagged]

    # Not visible in C2, so no row and no badge there.
    assert label not in [r["label"] for r in client.get("/api/proceedings/C2/evidence").json()]


@pytest.mark.django_db(transaction=True)
def test_health_coverage_counts_and_scoped_gaps(client, pdf):
    c1 = upload(client, pdf, "C1").json()["label"]
    # Give C2 a distinct label from C1 (since numbering is per-case) so label-leak checks stay meaningful.
    upload(client, fixtures.text_pdf([["C2 filler"]]), "C2")
    hidden = upload(client, fixtures.text_pdf([["Only for C2"]]), "C2").json()["label"]
    assert hidden != c1
    for code, label in (("C1", c1), ("C2", hidden)):
        run = ExtractionRun.objects.get(
            version__evidence_item__proceeding__code=code,
            version__evidence_item__label=label,
        )
        run.status = ExtractionRun.Status.FAILED
        run.failed_step = "ocr"
        run.error = "Synthetic failure"
        run.save()

    body = client.get("/api/health?proceeding=C1").json()
    totals = body["coverage"]["totals"]
    assert totals["failed"] >= 2
    assert body["checks"]["search_index"]["ok"] is False
    gaps = body["coverage"]["proceeding"]
    assert gaps["proceeding"] == "C1"
    labels = [s["label"] for s in gaps["sources"]]
    assert c1 in labels and hidden not in labels
    assert gaps["sources"][labels.index(c1)]["extraction"]["failed_step"] == "ocr"
    # Totals are numbers only: no labels or titles from any proceeding.
    assert hidden not in json.dumps(body["coverage"]["totals"])

    # A restriction that seals the item hides it from the C1 gap list too.
    Restriction.objects.create(
        item=EvidenceItem.objects.get(proceeding__code="C1", label=c1),
        category=Restriction.Category.SEALED,
        created_by=get_user_model().objects.first(),
    )
    gaps = client.get("/api/health?proceeding=C1").json()["coverage"]["proceeding"]
    assert c1 not in [s["label"] for s in gaps["sources"]]


@pytest.mark.django_db
def test_settings_account_change_username_and_password():
    User = get_user_model()
    User.objects.create_user(username="alice", password=PASSWORD)
    User.objects.create_user(username="taken", password=PASSWORD)

    client = APIClient()
    # Unauthenticated requests are rejected.
    assert client.get("/api/settings/account").status_code in (401, 403)

    assert client.post("/api/auth/login", {"username": "alice", "password": PASSWORD}, format="json").status_code == 200
    r = client.get("/api/settings/account")
    assert r.status_code == 200
    assert r.json()["username"] == "alice"

    # Wrong current password rejected for username change.
    r = client.post(
        "/api/settings/account/username",
        {"username": "alice_new", "current_password": "wrong"},
        format="json",
    )
    assert r.status_code == 400

    # Duplicate username rejected.
    r = client.post(
        "/api/settings/account/username",
        {"username": "TAKEN", "current_password": PASSWORD},
        format="json",
    )
    assert r.status_code == 400

    # Invalid characters rejected.
    r = client.post(
        "/api/settings/account/username",
        {"username": "bad name!", "current_password": PASSWORD},
        format="json",
    )
    assert r.status_code == 400

    # Valid username change succeeds and session stays authenticated.
    r = client.post(
        "/api/settings/account/username",
        {"username": "alice_new", "current_password": PASSWORD},
        format="json",
    )
    assert r.status_code == 200
    assert r.json()["username"] == "alice_new"
    after = client.get("/api/auth/session").json()
    after.pop("limits")  # when this sign-in ends: test_session_limits.py
    assert after == {
        "authenticated": True,
        "username": "alice_new",
        "needs_setup": False,
        "server_owner": False,
    }

    # Password change rejects wrong current password, mismatch, and identical password.
    assert client.post(
        "/api/settings/account/password",
        {"current_password": "wrong", "new_password": "a-brand-new-strong-password", "confirm_password": "a-brand-new-strong-password"},
        format="json",
    ).status_code == 400
    assert client.post(
        "/api/settings/account/password",
        {"current_password": PASSWORD, "new_password": "a-brand-new-strong-password", "confirm_password": "other"},
        format="json",
    ).status_code == 400
    assert client.post(
        "/api/settings/account/password",
        {"current_password": PASSWORD, "new_password": PASSWORD, "confirm_password": PASSWORD},
        format="json",
    ).status_code == 400

    # Valid password change succeeds and preserves active session.
    new_pw = "a-brand-new-strong-password"
    r = client.post(
        "/api/settings/account/password",
        {"current_password": PASSWORD, "new_password": new_pw, "confirm_password": new_pw},
        format="json",
    )
    assert r.status_code == 200
    after = client.get("/api/auth/session").json()
    after.pop("limits")  # when this sign-in ends: test_session_limits.py
    assert after == {
        "authenticated": True,
        "username": "alice_new",
        "needs_setup": False,
        "server_owner": False,
    }

    # Old credentials fail; new credentials sign in cleanly.
    client.post("/api/auth/logout")
    assert client.post("/api/auth/login", {"username": "alice_new", "password": PASSWORD}, format="json").status_code == 400
    assert client.post("/api/auth/login", {"username": "alice_new", "password": new_pw}, format="json").status_code == 200


@pytest.mark.django_db(transaction=True)
def test_settings_backups_schedule_run_download_and_delete(tmp_path, settings):
    import tarfile
    from django_q.models import Schedule
    from caseorg_core.platform.backups import SCHEDULE_NAME

    settings.BACKUP_DIR = tmp_path / "backups"
    User = get_user_model()
    User.objects.create_user(username="backup_tester", password=PASSWORD)
    client = APIClient()
    assert client.get("/api/settings/backups").status_code in (401, 403)
    assert client.post("/api/auth/login", {"username": "backup_tester", "password": PASSWORD}, format="json").status_code == 200

    # Default schedule is disabled.
    ov = client.get("/api/settings/backups").json()
    assert ov["schedule"]["enabled"] is False
    assert ov["schedule"]["retention_count"] == 1
    for invalid in (0, 3, 1.5, True):
        assert client.patch("/api/settings/backups/schedule", {"retention_count": invalid}, format="json").status_code == 400
    assert ov["backups"] == []
    assert not Schedule.objects.filter(name=SCHEDULE_NAME).exists()

    # Custom backup directory validation (relative path rejected, writable absolute path accepted).
    custom_dir = tmp_path / "external_disk_backups"
    assert client.patch(
        "/api/settings/backups/schedule",
        {"backup_dir": "relative/not-allowed"},
        format="json",
    ).status_code == 400
    r = client.patch(
        "/api/settings/backups/schedule",
        {"enabled": True, "frequency": "daily", "retention_count": 2, "backup_dir": str(custom_dir)},
        format="json",
    )
    assert r.status_code == 200
    assert r.json()["schedule"]["enabled"] is True
    assert r.json()["storage_dir"] == str(custom_dir)
    assert Schedule.objects.filter(name=SCHEDULE_NAME).exists()

    # Run manual backup -> creates valid .tar.gz inside custom_dir.
    r = client.post("/api/settings/backups/run")
    assert r.status_code == 201
    rec = r.json()["backup"]
    assert rec["include_vault"] is True
    assert rec["status"] == "ok" and rec["available"] is True and rec["size_bytes"] > 0
    assert (custom_dir / rec["filename"]).is_file()

    # Download endpoint streams the gzipped tar archive.
    dl = client.get(f"/api/settings/backups/{rec['id']}/download")
    assert dl.status_code == 200
    archive_path = tmp_path / "downloaded.tar.gz"
    archive_path.write_bytes(b"".join(dl.streaming_content))
    with tarfile.open(archive_path, "r:gz") as tf:
        names = set(tf.getnames())
        assert {"db.dump", "vault.tar", "manifest.json"} <= names

    # Delete removes archive and record.
    r = client.delete(f"/api/settings/backups/{rec['id']}")
    assert r.status_code == 200
    assert r.json()["backups"] == []

    # Disabling schedule removes the Django Q2 Schedule row.
    r = client.patch("/api/settings/backups/schedule", {"enabled": False}, format="json")
    assert r.status_code == 200
    assert not Schedule.objects.filter(name=SCHEDULE_NAME).exists()

    # Updates status endpoint returns version, schema status, and history list.
    u = client.get("/api/settings/updates")
    assert u.status_code == 200
    body = u.json()
    assert body["version"] and body["schema"]["status"] == "up_to_date"
    assert isinstance(body["history"], list)


@pytest.mark.django_db(transaction=True)
def test_backups_include_connected_drive_files_and_warn_when_offline(tmp_path, settings, monkeypatch):
    import tarfile
    from pathlib import Path
    from caseorg_core.documents import moves, volumes
    from caseorg_core.platform import backups

    settings.BACKUP_DIR = tmp_path / "backups"
    mounts = tmp_path / "mounts"
    mounts.mkdir()
    monkeypatch.setattr(volumes, "mount_roots", lambda: [(mounts, 2)])

    drive = volumes.add_volume("Evidence-02", str(mounts / "disk2" / "cortex"))
    main_blob = store(b"main vault exhibit bytes")
    drive_blob = store(b"moved drive exhibit bytes")

    # Initial backup covers both blobs so move_blob removes the old copy from main vault.
    rec0 = backups.create_backup(include_vault=False)  # include_vault is always enforced True
    assert rec0.include_vault is True
    outcome = moves.move_blob(drive_blob, drive)
    assert outcome.old_copy == "removed"
    assert not (Path(settings.VAULT_DIR) / drive_blob.relative_path).exists()

    # Backup while drive is connected: vault.tar holds both main and drive blobs; manifest records drive.
    rec1 = backups.create_backup()
    assert rec1.detail == ""
    with tarfile.open(backups.resolve_archive_path(rec1), "r:gz") as gz:
        manifest = json.loads(gz.extractfile("manifest.json").read().decode("utf-8"))
        assert manifest["include_vault"] is True
        assert [d["label"] for d in manifest["drives"]["included"]] == ["Evidence-02"]
        assert manifest["drives"]["offline"] == []
        with tarfile.open(fileobj=gz.extractfile("vault.tar"), mode="r:") as vt:
            names = {m.name for m in vt.getmembers() if m.isfile()}
            assert main_blob.relative_path in names
            assert drive_blob.relative_path in names

    # Unplug drive and run backup: succeeds with offline warning in detail and manifest.
    away = tmp_path / "unplugged"
    away.mkdir()
    disk = Path(drive.mount_path).parent
    moved_disk = disk.rename(away / disk.name)

    rec2 = backups.create_backup()
    assert rec2.status == "ok"
    assert "Evidence-02" in rec2.detail
    with tarfile.open(backups.resolve_archive_path(rec2), "r:gz") as gz:
        manifest = json.loads(gz.extractfile("manifest.json").read().decode("utf-8"))
        assert manifest["drives"]["offline"] == [
            {"label": "Evidence-02", "volume_id": drive.volume_id, "blob_count": 1}
        ]
        with tarfile.open(fileobj=gz.extractfile("vault.tar"), mode="r:") as vt:
            names = {m.name for m in vt.getmembers() if m.isfile()}
            assert main_blob.relative_path in names
            assert drive_blob.relative_path not in names

    # Overview reports offline drive status and blob count.
    ov = backups.backups_overview()
    assert len(ov["drives"]) == 1
    assert ov["drives"][0]["label"] == "Evidence-02"
    assert ov["drives"][0]["status"] == "offline"
    assert ov["drives"][0]["blob_count"] == 1

    # Reconnect drive at a DIFFERENT mount path: create_backup rediscovers and archives it.
    moved_disk.rename(mounts / "disk2-remounted")
    rec3 = backups.create_backup()
    assert rec3.detail == ""
    with tarfile.open(backups.resolve_archive_path(rec3), "r:gz") as gz:
        manifest = json.loads(gz.extractfile("manifest.json").read().decode("utf-8"))
        assert [d["label"] for d in manifest["drives"]["included"]] == ["Evidence-02"]
        with tarfile.open(fileobj=gz.extractfile("vault.tar"), mode="r:") as vt:
            names = {m.name for m in vt.getmembers() if m.isfile()}
            assert drive_blob.relative_path in names


@pytest.mark.django_db(transaction=True)
def test_backups_protect_sole_drive_backup_from_prune_and_delete(tmp_path, settings, monkeypatch):
    from pathlib import Path
    from caseorg_core.documents import moves, volumes
    from caseorg_core.platform import backups
    from caseorg_core.platform.models import BackupRecord

    settings.BACKUP_DIR = tmp_path / "backups"
    mounts = tmp_path / "mounts"
    mounts.mkdir()
    monkeypatch.setattr(volumes, "mount_roots", lambda: [(mounts, 2)])

    User = get_user_model()
    User.objects.create_user(username="backup_guard", password=PASSWORD)
    client = APIClient()
    assert client.post("/api/auth/login", {"username": "backup_guard", "password": PASSWORD}, format="json").status_code == 200

    # Retention count is configurable and include_vault cannot be turned off.
    r = client.patch(
        "/api/settings/backups/schedule",
        {"retention_count": 1, "include_vault": False},
        format="json",
    )
    assert r.status_code == 200
    assert r.json()["schedule"]["retention_count"] == 1
    assert r.json()["schedule"]["include_vault"] is True

    drive = volumes.add_volume("Evidence-02", str(mounts / "disk2" / "cortex"))
    drive_blob = store(b"drive-only evidence file")

    # Backup 1 covers drive_blob; move it to the drive (old copy removed).
    b1 = backups.create_backup()
    outcome = moves.move_blob(drive_blob, drive)
    assert outcome.old_copy == "removed"

    # Unplug drive, then create Backup 2 (does NOT cover drive_blob).
    away = tmp_path / "unplugged"
    away.mkdir()
    disk = Path(drive.mount_path).parent
    moved_disk = disk.rename(away / disk.name)

    b2 = backups.create_backup()
    # Even though retention_count is 1, Backup 1 is NOT pruned because it is the sole backup covering drive_blob.
    assert set(BackupRecord.objects.values_list("id", flat=True)) == {b1.id, b2.id}

    # Manual delete of Backup 1 is blocked with 409 sole_drive_backup unless forced.
    resp = client.delete(f"/api/settings/backups/{b1.id}")
    assert resp.status_code == 409
    body = resp.json()
    assert body["code"] == "sole_drive_backup"
    assert body["uncovered_count"] == 1
    assert body["drives"] == ["Evidence-02"]
    assert BackupRecord.objects.filter(id=b1.id).exists()

    # Reconnect drive and create Backup 3: now Backup 3 covers drive_blob, so Backup 1 & 2 are pruned.
    moved_disk.rename(disk)
    b3 = backups.create_backup()
    assert list(BackupRecord.objects.values_list("id", flat=True)) == [b3.id]

    # Deleting Backup 3 (now the sole backup) is blocked without force, and succeeds with ?force=1.
    assert client.delete(f"/api/settings/backups/{b3.id}").status_code == 409
    forced = client.delete(f"/api/settings/backups/{b3.id}?force=1")
    assert forced.status_code == 200
    assert forced.json()["backups"] == []
