"""Settings → Storage API: sign-in, adding drives, and moves chosen by label (through scope) or by size."""

import pytest
from rest_framework.test import APIClient

from caseorg_core.documents import fixtures, moves, volumes
from caseorg_core.documents.models import Blob, StorageVolume, VolumeMoveJob

from .test_volumes import S, client, drive, make_blob, mounts, unplug, upload  # noqa: F401 - fixtures and helpers


@pytest.mark.django_db
def test_settings_api_needs_a_signed_in_user(db):
    anon = APIClient()
    assert anon.get(S).status_code == 403
    assert anon.post(f"{S}/drives", {"label": "X", "path": "/tmp/x"}, format="json").status_code == 403
    assert anon.post(f"{S}/find").status_code == 403
    assert anon.get(f"{S}/evidence", {"proceeding": "C1"}).status_code == 403
    assert anon.post(f"{S}/moves", {"min_size_mb": 1}, format="json").status_code == 403
    assert not StorageVolume.objects.exists()


@pytest.mark.django_db
def test_add_drive_validates_the_folder_and_writes_the_id_file(client, mounts, settings):
    def add(label, path):
        return client.post(f"{S}/drives", {"label": label, "path": path}, format="json")

    assert "absolute path" in add("Evidence-02", "relative/folder").json()["detail"]
    assert "outside the main vault" in add("Evidence-02", str(settings.VAULT_DIR / "inside")).json()["detail"]
    blocked = mounts / "a-file"
    blocked.write_text("not a folder")
    assert "not writable" in add("Evidence-02", str(blocked / "sub")).json()["detail"]
    assert add("", str(mounts / "d1")).status_code == 400

    resp = add("Evidence-02", str(mounts / "d1" / "cortex"))
    assert resp.status_code == 201, resp.content
    (listed,) = resp.json()["drives"]
    volume = StorageVolume.objects.get()
    assert volumes.read_id(mounts / "d1" / "cortex") == volume.volume_id
    assert listed["status"] == "online" and listed["status_label"] == "Connected" and listed["free_bytes"] > 0

    assert "already added" in add("Evidence-03", str(mounts / "d1" / "cortex")).json()["detail"]
    assert "already exists" in add("evidence-02", str(mounts / "d3")).json()["detail"]
    assert client.delete(f"{S}/drives/{volume.id}").json()["drives"] == []
    assert volumes.read_id(mounts / "d1" / "cortex") == volume.volume_id  # the id file stays on the drive


@pytest.mark.django_db(transaction=True)
def test_moving_by_label_and_listing_evidence_go_through_scope(client, drive):
    item = upload(client, fixtures.text_pdf([["Only in C1"]]))
    label = item["label"]

    rows = client.get(f"{S}/evidence", {"proceeding": "C1"}).json()["items"]
    mine = next(r for r in rows if r["label"] == label)
    assert mine["stored"] == ["Main vault"] and mine["size"] == item["version"]["size"]
    assert label not in [r["label"] for r in client.get(f"{S}/evidence", {"proceeding": "C2"}).json()["items"]]
    assert client.get(f"{S}/evidence", {"proceeding": "NOPE"}).status_code == 404

    other = client.post(f"{S}/moves", {"target": drive.id, "proceeding": "C2", "labels": [label]}, format="json")
    assert other.status_code == 400 and "Not found in this proceeding" in other.json()["detail"]
    assert not VolumeMoveJob.objects.exists()

    preview = client.post(f"{S}/moves", {"target": drive.id, "proceeding": "C1", "labels": [label], "dry_run": True},
                          format="json").json()
    assert (preview["to_move"], preview["already_there"], preview["fits"]) == (1, 0, True)
    assert not VolumeMoveJob.objects.exists()

    started = client.post(f"{S}/moves", {"target": drive.id, "proceeding": "C1", "labels": [label]}, format="json")
    assert started.status_code == 202, started.content
    moves.run(started.json()["job"]["id"])
    assert Blob.objects.get(sha256=item["version"]["sha256"]).volume == drive
    rows = client.get(f"{S}/evidence", {"proceeding": "C1"}).json()["items"]
    assert next(r for r in rows if r["label"] == label)["stored"] == ["Evidence-02"]
    overview = client.get(S).json()
    assert overview["jobs"][0]["status_label"] == "Done" and overview["jobs"][0]["kept_old"] == 1
    assert overview["moves"][0]["by"] == "tester" and overview["moves"][0]["old_copy_label"] == "Kept"
    assert overview["drives"][0]["blob_count"] == 1

    in_use = client.delete(f"{S}/drives/{drive.id}")
    assert in_use.status_code == 409 and in_use.json()["code"] == "volume_in_use"


@pytest.mark.django_db
def test_move_by_size_and_requests_that_cannot_start(client, drive, tmp_path):
    big = make_blob(b"x" * (2 * 1024 * 1024))
    make_blob(b"small")

    def post(**body):
        return client.post(f"{S}/moves", body, format="json")

    assert post(target=drive.id).status_code == 400  # nothing chosen
    assert post(target=9999, min_size_mb=1).status_code == 400
    assert post(target=drive.id, min_size_mb="lots").status_code == 400
    assert post(target=drive.id, labels=["EV-0001"]).status_code == 400  # labels need a proceeding
    assert post(target=drive.id, min_size_mb=500).status_code == 400  # nothing matches

    started = post(target=drive.id, min_size_mb=1)
    assert started.status_code == 202 and started.json()["to_move"] == 1
    moves.run(started.json()["job"]["id"])
    assert Blob.objects.get(pk=big.pk).volume == drive
    assert not Blob.objects.exclude(pk=big.pk).filter(volume__isnull=False).exists()

    unplug(drive, tmp_path)
    offline = post(target=drive.id, min_size_mb=1)
    assert offline.status_code == 409 and offline.json()["code"] == "volume_offline"




@pytest.mark.django_db
def test_a_drive_emptied_again_can_be_removed_and_its_moves_stay_listed(client, drive):
    blob = make_blob(b"x" * (2 * 1024 * 1024))
    for target in (drive.id, None):
        started = client.post(f"{S}/moves", {"target": target, "min_size_mb": 1}, format="json")
        assert started.status_code == 202, started.content
        moves.run(started.json()["job"]["id"])
    assert Blob.objects.get(pk=blob.pk).volume is None

    removed = client.delete(f"{S}/drives/{drive.id}")
    assert removed.status_code == 200 and removed.json()["drives"] == []
    assert [j["target"] for j in removed.json()["jobs"]] == ["Main vault", "Evidence-02"]
    assert [(m["from"], m["to"]) for m in removed.json()["moves"]] == [
        ("Evidence-02", "Main vault"), ("Main vault", "Evidence-02")]
