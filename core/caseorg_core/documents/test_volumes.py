"""Evidence drives: moving blobs, the resolver, offline drives, finding drives again, verify_vault, settings API.

Temp folders stand in for drives. Synthetic data only. on_commit callbacks never fire inside a test
transaction, so tests run the move job (``moves.run``) themselves.
"""

import hashlib
import io
import tarfile
import uuid
from pathlib import Path

import pytest
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from rest_framework.test import APIClient

from caseorg_core.chats.models import ChatSource
from caseorg_core.chats.tests import samples as chat_samples
from caseorg_core.documents import fixtures, moves, vault, volumes
from caseorg_core.documents.models import Blob, BlobMove, StorageVolume, VolumeMoveJob
from caseorg_core.extraction import jobs
from caseorg_core.extraction.models import ExtractionRun
from caseorg_core.platform.backup_index import BackupCover
from caseorg_core.platform.models import BackupRecord

PASSWORD = "a-long-test-password"
S = "/api/settings/storage"


@pytest.fixture
def client(db, monkeypatch):
    monkeypatch.setenv("DEMO_USERNAME", "tester")
    monkeypatch.setenv("DEMO_PASSWORD", PASSWORD)
    call_command("seed_demo", "--no-files")
    c = APIClient()
    assert c.login(username="tester", password=PASSWORD)
    return c


@pytest.fixture(autouse=True)
def mounts(tmp_path, monkeypatch):
    """The only place drives are looked for in tests: a temp folder, never the machine's real mount points."""
    root = tmp_path / "mounts"
    root.mkdir()
    monkeypatch.setattr(volumes, "mount_roots", lambda: [(root, 2)])
    return root


@pytest.fixture
def drive(db, mounts):
    return volumes.add_volume("Evidence-02", str(mounts / "disk2" / "cortex"))


def make_blob(data: bytes) -> Blob:
    blob, _ = vault.commit(vault.receive(io.BytesIO(data)), "application/octet-stream")
    return blob


def make_backup(settings, tmp_path, tamper: bool = False) -> BackupRecord:
    """A backup archive of the main vault as create_backup lays it out (db.dump left out: no pg_dump here)."""
    folder = tmp_path / "backups"
    folder.mkdir(exist_ok=True)
    stamp = uuid.uuid4().hex[:12]
    inner = tmp_path / f"vault-{stamp}.tar"
    with tarfile.open(inner, "w") as tf:
        for rel in ("blobs", "inbox/blobs", "cases"):
            target = settings.VAULT_DIR / rel
            if target.exists():
                tf.add(target, arcname=rel)
    archive = folder / f"cortex-case-backup-{stamp}.tar.gz"
    with tarfile.open(archive, "w:gz") as gz:
        gz.add(inner, arcname="vault.tar")
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    if tamper:
        archive.write_bytes(archive.read_bytes() + b"x")
    return BackupRecord.objects.create(stamp=stamp, include_vault=True, size_bytes=archive.stat().st_size,
                                       sha256=digest, filename=archive.name, directory=str(folder))


def upload(client, data: bytes, proceeding="C1", name="letter.pdf"):
    payload = {"file": SimpleUploadedFile(name, data, content_type="application/octet-stream"),
               "proceeding": proceeding, "request_id": uuid.uuid4().hex}
    resp = client.post("/api/imports", payload, format="multipart")
    assert resp.status_code == 201, resp.content
    for run in ExtractionRun.objects.filter(status=ExtractionRun.Status.PENDING):
        jobs.run_extraction(run.id)
    return resp.json()


def unplug(drive: StorageVolume, tmp_path):
    """Take the drive's disk away from every place the app looks."""
    away = tmp_path / "unplugged"
    away.mkdir(exist_ok=True)
    disk = Path(drive.mount_path).parent
    return disk.rename(away / disk.name)


# ---------------------------------------------------------------- moving


@pytest.mark.django_db
def test_move_copies_verifies_switches_pointer_and_removes_old_copy_when_backed_up(drive, settings, tmp_path):
    blob = make_blob(b"synthetic evidence bytes " * 100)
    old = blob.path
    record = make_backup(settings, tmp_path)

    outcome = moves.move_blob(blob, drive)

    blob.refresh_from_db()
    assert outcome.result == BlobMove.Result.MOVED and outcome.old_copy == BlobMove.OldCopy.REMOVED
    assert blob.volume == drive
    assert blob.path == Path(drive.mount_path) / blob.relative_path
    assert vault.sha256_of(blob.path) == blob.sha256 and vault.verify(blob)
    assert not old.exists()
    log = BlobMove.objects.get()
    assert (log.from_label, log.to_label, log.sha256, log.to_volume_id) == (
        "Main vault", "Evidence-02", blob.sha256, drive.volume_id)
    assert record.stamp in log.detail


@pytest.mark.django_db
def test_old_copy_is_kept_without_a_verified_backup_and_removed_once_one_exists(drive, settings, tmp_path):
    blob = make_blob(b"kept until backed up")
    old = blob.path
    make_backup(settings, tmp_path, tamper=True)  # its archive no longer matches its recorded SHA-256

    outcome = moves.move_blob(blob, drive)
    assert outcome.result == BlobMove.Result.MOVED and outcome.old_copy == BlobMove.OldCopy.KEPT
    assert "no verified backup" in outcome.detail
    assert old.exists() and Blob.objects.get(pk=blob.pk).volume == drive

    # Moving again without a backup changes nothing and logs nothing new.
    again = moves.move_blob(blob, drive)
    assert again.result == "unchanged" and again.old_copy == BlobMove.OldCopy.KEPT and old.exists()
    assert BlobMove.objects.count() == 1

    make_backup(settings, tmp_path)  # the kept copy is still in the main vault, so this backup includes it
    released = moves.move_blob(blob, drive)
    assert released.result == BlobMove.Result.RELEASED and not old.exists()
    assert vault.verify(Blob.objects.get(pk=blob.pk))
    assert [m.result for m in BlobMove.objects.order_by("id")] == ["moved", "released"]


@pytest.mark.django_db
def test_a_corrupted_copy_aborts_and_keeps_the_original(drive, settings, tmp_path, monkeypatch):
    data = b"the original must survive"
    blob = make_blob(data)
    old = blob.path
    make_backup(settings, tmp_path)

    def bad_copy(src, part):  # the drive stores something else than what was sent
        part.write_bytes(b"flipped bits")
        return hashlib.sha256(data).hexdigest()

    monkeypatch.setattr(moves, "_copy", bad_copy)
    outcome = moves.move_blob(blob, drive)

    blob.refresh_from_db()
    assert outcome.result == BlobMove.Result.FAILED and "did not match" in outcome.detail
    assert blob.volume is None and old.read_bytes() == data
    assert not (Path(drive.mount_path) / blob.relative_path).exists()
    assert BlobMove.objects.get().result == BlobMove.Result.FAILED


@pytest.mark.django_db
def test_move_back_to_the_main_vault(drive, settings, tmp_path):
    blob = make_blob(b"there and back")
    make_backup(settings, tmp_path)
    moves.move_blob(blob, drive)
    on_drive = Blob.objects.get(pk=blob.pk).path

    outcome = moves.move_blob(blob, None)
    blob.refresh_from_db()
    assert outcome.result == BlobMove.Result.MOVED and blob.volume is None
    assert blob.path == settings.VAULT_DIR / blob.relative_path and vault.verify(blob)
    assert not on_drive.exists()  # the backup made before the first move still includes the file
    assert [(m.from_label, m.to_label) for m in BlobMove.objects.order_by("id")] == [
        ("Main vault", "Evidence-02"), ("Evidence-02", "Main vault")]


@pytest.mark.django_db
def test_move_log_is_append_only(drive):
    moves.move_blob(make_blob(b"logged"), drive)
    row = BlobMove.objects.get()
    row.detail = "edited"
    with pytest.raises(ValueError):
        row.save()
    with pytest.raises(ValueError):
        row.delete()


@pytest.mark.django_db
def test_job_continues_where_it_stopped_and_reports_offline_drive(client, drive, tmp_path):
    user = get_user_model().objects.get(username="tester")
    blobs = [make_blob(f"file {n}".encode()) for n in range(3)]
    job = moves.start_job([b.id for b in blobs], drive, user)
    moves.move_blob(blobs[0], drive, job_id=job.id)
    VolumeMoveJob.objects.filter(pk=job.pk).update(done=1, moved=1, status=VolumeMoveJob.Status.FAILED)

    resp = client.post(f"{S}/moves/{job.id}/resume")
    assert resp.status_code == 202, resp.content
    moves.run(job.id)
    job.refresh_from_db()
    assert (job.status, job.done, job.moved, job.kept_old, job.failed) == ("done", 3, 3, 2, 0)
    assert BlobMove.objects.filter(job_id=job.id).count() == 3
    assert client.post(f"{S}/moves/{job.id}/resume").status_code == 409

    unplug(drive, tmp_path)
    back = moves.start_job([blobs[0].id], None, user)
    moves.run(back.id)
    back.refresh_from_db()
    assert back.failed == 1 and "Evidence-02" in back.detail and "not connected" in back.detail
    assert Blob.objects.get(pk=blobs[0].id).volume == drive


# ---------------------------------------------------------------- offline drive


@pytest.mark.django_db(transaction=True)
def test_offline_drive_gives_a_clear_answer_and_parsed_data_still_loads(client, drive, tmp_path):
    item = upload(client, fixtures.text_pdf([["Invoice 1001 for balcony repairs"]]))
    label = item["label"]
    chat = client.post("/api/chats/import", {
        "files": [SimpleUploadedFile("WhatsApp Chat with Sam Lee.txt", chat_samples.WHATSAPP_ANDROID_CA.encode(),
                                     content_type="text/plain")],
        "proceeding": "C1", "timezone": "America/Vancouver", "self_name": "Sam Lee"}, format="multipart")
    chat_label = chat.json()["results"][0]["label"]
    for run in ExtractionRun.objects.filter(status=ExtractionRun.Status.PENDING):
        jobs.run_extraction(run.id)
    chat_blob = ChatSource.objects.get(version__evidence_item__label=chat_label).version.blob
    file_url = f"/api/proceedings/C1/evidence/{label}/versions/1/file"
    chat_url = f"/api/proceedings/C1/chats/{chat_label}"

    for blob in (Blob.objects.get(sha256=item["version"]["sha256"]), chat_blob):
        assert moves.move_blob(blob, drive).result == BlobMove.Result.MOVED
    assert client.get(file_url).status_code == 200  # served from the drive
    assert client.get(f"{chat_url}/original", {"from": 1, "to": 2}).status_code == 200

    unplug(drive, tmp_path)
    for url in (file_url, f"{chat_url}/original"):
        resp = client.get(url)
        assert resp.status_code == 409, resp.content
        body = resp.json()
        assert body["code"] == "volume_offline" and body["drive"] == "Evidence-02"
        assert "Evidence-02" in body["detail"] and "not connected" in body["detail"]
    assert client.get(file_url, HTTP_RANGE="bytes=0-9").status_code == 409

    # What was read from the files lives in the database and keeps working.
    text = client.get(f"/api/proceedings/C1/evidence/{label}/versions/1/text").json()
    assert "Invoice 1001" in " ".join(b["text"] for b in text["blocks"])
    detail = client.get(f"/api/proceedings/C1/evidence/{label}")
    assert detail.status_code == 200
    assert detail.json()["versions"][0]["storage"] == {
        "drive": "Evidence-02", "status": "offline", "status_label": "Not connected"}
    messages = client.get(f"{chat_url}/messages").json()["messages"]
    assert len(messages) == 8
    drive.refresh_from_db()
    assert drive.status == StorageVolume.Status.OFFLINE
    listed = client.get(S).json()["drives"][0]
    assert listed["status_label"] == "Not connected" and listed["free_bytes"] is None


@pytest.mark.django_db
def test_drive_is_found_again_at_a_new_path_by_its_id_file(client, drive, mounts):
    blob = make_blob(b"follows the drive")
    moves.move_blob(blob, drive)
    old_path = drive.mount_path
    (mounts / "disk2").rename(mounts / "Evidence 1")  # the same disk, mounted under another name

    with pytest.raises(volumes.VolumeOffline) as raised:
        Blob.objects.get(pk=blob.pk).path
    assert "Evidence-02" in str(raised.value)

    body = client.post(f"{S}/find").json()
    drive.refresh_from_db()
    assert drive.mount_path == str(mounts / "Evidence 1" / "cortex") != old_path
    assert drive.status == StorageVolume.Status.ONLINE and body["drives"][0]["status"] == "online"
    assert Blob.objects.get(pk=blob.pk).path.read_bytes() == b"follows the drive"


@pytest.mark.django_db
def test_another_disk_at_the_same_path_is_not_taken_for_the_drive(drive, mounts):
    blob = make_blob(b"not on the impostor")
    moves.move_blob(blob, drive)
    (mounts / "disk2").rename(mounts / "elsewhere-hidden")
    Path(drive.mount_path).mkdir(parents=True)  # a different disk now sits at the old path
    (Path(drive.mount_path) / volumes.ID_FILE).write_text('{"volume_id": "someone-else"}')
    with pytest.raises(volumes.VolumeOffline):
        Blob.objects.get(pk=blob.pk).path


# ---------------------------------------------------------------- verify_vault


def _verify(*args) -> int:
    try:
        call_command("verify_vault", "--quiet", *args, stdout=io.StringIO(), stderr=io.StringIO())
    except SystemExit as exc:
        return int(exc.code or 0)
    return 0


@pytest.mark.django_db
def test_verify_vault_checks_a_connected_drive_and_skips_one_that_is_not(drive, tmp_path):
    from caseorg_core.platform.management.commands.verify_vault import verify

    make_blob(b"stays in the main vault")
    blob = make_blob(b"0123456789")
    moves.move_blob(blob, drive)
    blob.refresh_from_db()

    report = verify()
    assert report["passed"] and report["checked"] == 1  # main vault: only the file that still lives there
    assert report["unreferenced_files"] == 0  # the kept old copy of the moved file is not an orphan
    assert report["drives"] == [{"label": "Evidence-02", "volume_id": drive.volume_id, "blobs": 1, "connected": True,
                                 "checked": 1, "hashed": 1, "problems": [], "mount_path": drive.mount_path}]
    drive.refresh_from_db()
    assert drive.last_verified_ok is True and drive.last_verified_at is not None

    on_drive = blob.path
    on_drive.chmod(0o644)
    on_drive.write_bytes(b"9876543210")  # same size, different bytes
    assert _verify("--quick") == 0  # no hashing
    assert _verify() == 1 and _verify("--full-drives") == 1
    drive.refresh_from_db()
    assert drive.last_verified_ok is False

    unplug(drive, tmp_path)
    report = verify()
    assert report["passed"] and report["drives"][0]["connected"] is False and report["drives"][0]["checked"] == 0


@pytest.mark.django_db
def test_backup_cover_needs_an_intact_archive_that_holds_the_file(settings, tmp_path):
    blob = make_blob(b"covered")
    assert BackupCover().covering(blob.relative_path, blob.size) is None
    make_backup(settings, tmp_path, tamper=True)
    assert BackupCover().covering(blob.relative_path, blob.size) is None
    record = make_backup(settings, tmp_path)
    late = make_blob(b"imported after the backup")
    cover = BackupCover()
    assert cover.covering(blob.relative_path, blob.size) == record
    assert cover.covering(blob.relative_path, blob.size + 1) is None
    assert cover.covering(late.relative_path, late.size) is None


@pytest.mark.django_db
def test_storage_settings_open_when_the_backup_drive_is_not_plugged_in(client, tmp_path):
    """A backup folder on a drive that is not there (or can't be created) never breaks Settings → Storage."""
    from caseorg_core.platform.models import BackupSchedule

    blocker = tmp_path / "not-a-folder"
    blocker.write_text("x")  # a file where the folder's parent should be: mkdir fails like an unplugged drive
    cfg = BackupSchedule.load()
    cfg.backup_dir = str(blocker / "backups")
    cfg.save()
    BackupRecord.objects.create(stamp="20261201T000000Z", filename="cortex-backup-20261201T000000Z.tar.gz",
                                directory=str(blocker / "backups"))
    r = client.get(S)
    assert r.status_code == 200, r.content
    assert r.json()["latest_backup"]["available"] is False
    assert not (blocker / "backups").exists()
