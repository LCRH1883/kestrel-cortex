import hashlib
import io
import uuid

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from rest_framework.test import APIClient

from caseorg_core.documents import fixtures, vault
from caseorg_core.documents.models import Acquisition, Blob, EvidenceItem, UseGrant
from caseorg_core.extraction import jobs
from caseorg_core.extraction.models import ExtractionRun

PASSWORD = "a-long-test-password"


@pytest.fixture
def client(db, monkeypatch):
    monkeypatch.setenv("DEMO_USERNAME", "tester")
    monkeypatch.setenv("DEMO_PASSWORD", PASSWORD)
    call_command("seed_demo", "--no-files")
    c = APIClient()
    assert c.login(username="tester", password=PASSWORD)
    return c


def upload(client, data: bytes, proceeding="C1", name="letter.pdf", request_id=None, **extra):
    payload = {
        "file": SimpleUploadedFile(name, data, content_type="application/octet-stream"),
        "proceeding": proceeding,
        "request_id": request_id or uuid.uuid4().hex,
        **extra,
    }
    return client.post("/api/imports", payload, format="multipart")


def run_pending_jobs():
    """Run queued extraction synchronously (the worker is not running in tests)."""
    for run in ExtractionRun.objects.filter(status=ExtractionRun.Status.PENDING):
        jobs.run_extraction(run.id)


@pytest.fixture
def simple_pdf():
    return fixtures.text_pdf([["Invoice 1001 for balcony repairs", "Amount due: $4,200"]])


# ---------------------------------------------------------------- intake


@pytest.mark.django_db(transaction=True)
def test_import_stores_immutable_blob_and_records_acquisition(client, simple_pdf, isolated_vault):
    resp = upload(client, simple_pdf, received_from="Northgate counsel", method="disclosure")
    assert resp.status_code == 201, resp.content
    body = resp.json()
    assert body["label"].startswith("EV-")
    assert body["version"]["sha256"] == hashlib.sha256(simple_pdf).hexdigest()

    blob = Blob.objects.get()
    assert blob.path.read_bytes() == simple_pdf
    assert blob.path.stat().st_mode & 0o222 == 0, "vault file must be read-only"
    acq = Acquisition.objects.get()
    assert (acq.received_from, acq.method) == ("Northgate counsel", "disclosure")
    assert UseGrant.objects.get().status == UseGrant.Status.APPROVED


@pytest.mark.django_db(transaction=True)
def test_retried_upload_with_same_request_id_creates_nothing_new(client, simple_pdf):
    rid = uuid.uuid4().hex
    first = upload(client, simple_pdf, request_id=rid)
    again = upload(client, simple_pdf, request_id=rid)
    assert first.status_code == 201 and again.status_code == 200
    assert again.json()["replayed"] is True
    assert again.json()["label"] == first.json()["label"]
    assert Acquisition.objects.count() == 1
    assert EvidenceItem.objects.count() == 1


def test_spreadsheet_switch_refuses_new_uploads_without_blocking_existing_readings(client, settings):
    from caseorg_core.extraction.fixtures import statement_xlsx
    from caseorg_core.extraction.test_opendocument_layout import ledger

    csv = b"Date,Amount\n2025-01-12,10.25\n"
    first = upload(client, csv, name="prior.csv", request_id="prior-import")
    assert first.status_code == 201
    run_pending_jobs()
    label = first.json()["label"]
    settings.CASEORG_DOCUMENT_INTELLIGENCE_DISABLED = {"spreadsheet-import"}

    for data, name in ((csv + b"2025-01-13,12.25\n", "new.csv"), (statement_xlsx(), "new.xlsx"), (ledger(), "new.ods")):
        rejected = upload(client, data, name=name)
        assert rejected.status_code == 400
        assert "spreadsheet imports are disabled" in rejected.json()["detail"]
        assert not Blob.objects.filter(sha256=hashlib.sha256(data).hexdigest()).exists()
    replay = upload(client, csv, name="prior.csv", request_id="prior-import")
    assert replay.status_code == 200 and replay.json()["label"] == label
    reader = client.get(f"/api/proceedings/C1/evidence/{label}/versions/1/text")
    assert reader.status_code == 200 and any("10.25" in block["text"] for block in reader.json()["blocks"])
    assert upload(client, b"# Synthetic note\n", name="note.md").status_code == 201


@pytest.mark.django_db(transaction=True)
def test_checked_import_pauses_before_creating_a_second_item(client, simple_pdf):
    rid = uuid.uuid4().hex
    first = upload(client, simple_pdf, request_id=rid, check_duplicate=True)
    replay = upload(client, simple_pdf, request_id=rid, check_duplicate=True)
    assert first.status_code == 201 and replay.status_code == 200 and replay.json()["replayed"]

    second_id = uuid.uuid4().hex
    duplicate = upload(client, simple_pdf, name="renamed.pdf", request_id=second_id, check_duplicate=True)
    assert duplicate.status_code == 409
    assert duplicate.json()["code"] == "duplicate_evidence"
    assert duplicate.json()["duplicate_of"] == [first.json()["label"]]
    assert EvidenceItem.objects.count() == Acquisition.objects.count() == UseGrant.objects.count() == 1

    # The reviewer can still record an independent acquisition with its own source.
    confirmed = upload(client, simple_pdf, request_id=second_id, received_from="Another source")
    assert confirmed.status_code == 201
    assert confirmed.json()["label"] != first.json()["label"]
    assert confirmed.json()["duplicate_of"] == [first.json()["label"]]
    assert Blob.objects.count() == 1 and Acquisition.objects.count() == 2


@pytest.mark.django_db(transaction=True)
def test_duplicate_check_requires_access_to_matching_version_in_same_area(client, simple_pdf):
    first = upload(client, simple_pdf).json()
    other = fixtures.text_pdf([["Another file"]])
    # Same bytes exist in another case (C2), not visible in C1.
    assert upload(client, other, proceeding="C2").status_code == 201
    response = upload(client, other, check_duplicate=True)
    assert response.status_code == 201
    assert response.json()["duplicate_of"] == [] and response.json()["duplicate_elsewhere"]

    letter = upload(client, simple_pdf, placed_in="correspondence", check_duplicate=True)
    assert letter.status_code == 201 and letter.json()["duplicate_of"] == []
    inbox = upload(client, simple_pdf, proceeding="inbox", check_duplicate=True)
    assert inbox.status_code == 201 and inbox.json()["duplicate_of"] == []
    again = upload(client, simple_pdf, check_duplicate=True)
    assert again.json()["duplicate_of"] == [first["label"]]


@pytest.mark.django_db(transaction=True)
def test_unsupported_and_fake_docx_are_rejected(client):
    assert upload(client, b"MZ\x90\x00binary", name="tool.exe").status_code == 400
    assert upload(client, b"not a zip", name="pleading.docx").status_code == 400
    assert Blob.objects.count() == 0
    assert not any((vault.tmp_dir()).glob("*.part"))


# ---------------------------------------------------------------- scope


@pytest.mark.django_db(transaction=True)
def test_identical_bytes_from_two_acquisitions_keep_separate_scope(client, simple_pdf):
    c1 = upload(client, simple_pdf, proceeding="C1", received_from="Disclosed in C1").json()
    c2 = upload(client, simple_pdf, proceeding="C2", received_from="Our own records").json()

    # Each case stores its own isolated vault copy on disk; numbers are per-case too.
    assert Blob.objects.count() == 2
    blobs = list(Blob.objects.order_by("id"))
    assert blobs[0].sha256 == blobs[1].sha256
    assert blobs[0].relative_path != blobs[1].relative_path
    assert blobs[0].relative_path.startswith("cases/") and blobs[1].relative_path.startswith("cases/")
    assert Acquisition.objects.count() == 2
    # C2's import is told an identical file exists elsewhere, but not its label.
    assert c2["duplicate_of"] == [] and c2["duplicate_elsewhere"] is True

    c3 = client.get("/api/proceedings/C3/evidence").json()
    assert c3 == [], "no grant for C3: nothing is visible"

    detail = client.get(f"/api/proceedings/C2/evidence/{c2['label']}").json()
    assert [a["received_from"] for a in detail["acquisitions"]] == ["Our own records"]
    # A label that exists only in C1 cannot be opened from C2.
    c1_second = upload(client, fixtures.text_pdf([["Only in C1"]]), proceeding="C1").json()
    assert client.get(f"/api/proceedings/C2/evidence/{c1_second['label']}").status_code == 404
    assert client.get(f"/api/proceedings/C2/evidence/{c1_second['label']}/versions/1/file").status_code == 404
    assert client.get(f"/api/proceedings/C2/evidence/{c1_second['label']}/versions/1/text").status_code == 404


@pytest.mark.django_db(transaction=True)
def test_attaching_a_copy_only_exposes_its_own_acquisition(client, simple_pdf):
    c1 = upload(client, simple_pdf, proceeding="C1", received_from="Disclosed in C1",
                conditions="Implied undertaking").json()
    # Evidence items are per-case: attaching from C2 to C1's item is refused.
    assert upload(client, simple_pdf, proceeding="C2", received_from="Our own records",
                  attach_to=c1["label"]).status_code == 404
    # Within C1, revoking the first acquisition hides its provenance when a second approved acquisition exists.
    UseGrant.objects.filter(acquisition_id=c1["acquisition_id"]).update(status=UseGrant.Status.REVOKED)
    attached = upload(client, simple_pdf, proceeding="C1", received_from="Our own records", attach_to=c1["label"])
    assert attached.status_code == 201
    assert EvidenceItem.objects.count() == 1
    detail = client.get(f"/api/proceedings/C1/evidence/{c1['label']}").json()
    assert [a["received_from"] for a in detail["acquisitions"]] == ["Our own records"]
    assert all("undertaking" not in a["conditions"] for a in detail["acquisitions"])


@pytest.mark.django_db(transaction=True)
def test_revoked_grant_hides_item_immediately(client, simple_pdf):
    label = upload(client, simple_pdf, proceeding="C1").json()["label"]
    assert client.get(f"/api/proceedings/C1/evidence/{label}/versions/1/file").status_code == 200
    UseGrant.objects.update(status=UseGrant.Status.REVOKED)
    assert client.get("/api/proceedings/C1/evidence").json() == []
    assert client.get(f"/api/proceedings/C1/evidence/{label}/versions/1/file").status_code == 404


@pytest.mark.django_db(transaction=True)
def test_file_endpoint_supports_byte_ranges(client, simple_pdf):
    label = upload(client, simple_pdf).json()["label"]
    url = f"/api/proceedings/C1/evidence/{label}/versions/1/file"
    resp = client.get(url, HTTP_RANGE="bytes=0-9")
    assert resp.status_code == 206
    assert b"".join(resp.streaming_content) == simple_pdf[:10]
    assert resp["Content-Range"] == f"bytes 0-9/{len(simple_pdf)}"
    assert client.get(url, HTTP_RANGE=f"bytes={len(simple_pdf) + 5}-").status_code == 416


# ---------------------------------------------------------------- extraction


@pytest.mark.django_db(transaction=True)
def test_text_pdf_extracts_words_with_offsets_and_geometry(client):
    data = fixtures.ev0042_email_pdf()
    label = upload(client, data, name="ev42.pdf").json()["label"]
    run_pending_jobs()

    run = ExtractionRun.objects.get()
    assert run.status == ExtractionRun.Status.READY
    assert run.page_count == 5 and run.ocr_pages == [] and run.rendition is None

    text = client.get(f"/api/proceedings/C1/evidence/{label}/versions/1/text?page=5&words=1").json()
    block = text["blocks"][0]
    assert "The approval request is still pending." in block["text"]
    for start, end, x0, top, x1, bottom in block["words"]:
        assert 0 <= x0 < x1 <= 1 and 0 <= top < bottom <= 1
        assert block["text"][start:end].strip() == block["text"][start:end]
    word = next(w for w in block["words"] if block["text"][w[0]:w[1]] == "pending.")
    assert word[2] > 0.1, "word box is inside the page, right of the margin"


@pytest.mark.django_db(transaction=True)
def test_mixed_pdf_ocrs_scanned_page_and_keeps_native_text(client):
    data = fixtures.mixed_pdf(
        ["Native page with embedded text about balcony repairs."],
        ["SCANNED PAGE", "Delivered 215 widgets on May 8"],
    )
    label = upload(client, data, name="mixed.pdf").json()["label"]
    run_pending_jobs()

    run = ExtractionRun.objects.get()
    assert run.status == ExtractionRun.Status.READY, run.error
    assert run.ocr_pages == [2]
    assert run.rendition is not None
    pages = {b.page: b for b in run.blocks.all()}
    assert "embedded text about balcony repairs" in pages[1].text
    assert pages[1].origin == "embedded"
    assert "215" in pages[2].text and "widgets" in pages[2].text.lower()
    assert pages[2].origin == "ocr"

    # Original bytes are unchanged; the reading copy is a separate blob.
    version = run.version
    assert version.blob.path.read_bytes() == data
    assert run.rendition.blob.sha256 != version.blob.sha256
    reading = client.get(f"/api/proceedings/C1/evidence/{label}/versions/1/file?copy=reading")
    assert reading.status_code == 200
    assert hashlib.sha256(b"".join(reading.streaming_content)).hexdigest() == run.rendition.blob.sha256


@pytest.mark.django_db(transaction=True)
def test_failure_is_recorded_and_retry_creates_new_generation(client, simple_pdf, isolated_vault):
    label = upload(client, simple_pdf).json()["label"]
    blob = Blob.objects.get()
    # Simulate vault damage: the hash check must refuse to process it.
    blob.path.chmod(0o644)
    blob.path.write_bytes(simple_pdf + b"tampered")
    run_pending_jobs()
    run = ExtractionRun.objects.get()
    assert run.status == ExtractionRun.Status.NEEDS_REVIEW
    assert run.failed_step == "verify"

    blob.path.write_bytes(simple_pdf)
    resp = client.post(f"/api/proceedings/C1/evidence/{label}/versions/1/retry")
    assert resp.status_code == 202
    run_pending_jobs()
    latest = ExtractionRun.objects.order_by("-generation").first()
    assert latest.generation == 2 and latest.status == ExtractionRun.Status.READY
    assert ExtractionRun.objects.count() == 2, "earlier generation is kept"



@pytest.mark.django_db(transaction=True)
def test_run_ocr_forces_ocr_on_every_page_as_new_generation(client, simple_pdf, isolated_vault, monkeypatch):
    from caseorg_core.extraction import pdf as pdf_mod

    calls = []

    def fake_ocr(src, dest, languages, extra=None, deskew=False):
        calls.append(extra)
        dest.write_bytes(src.read_bytes())

    monkeypatch.setattr(pdf_mod, "run_ocr", fake_ocr)
    label = upload(client, simple_pdf).json()["label"]
    url = f"/api/proceedings/C1/evidence/{label}/versions/1/ocr"
    assert client.post(url).status_code == 409, "refused while the first run is still pending"

    run_pending_jobs()
    first = ExtractionRun.objects.get()
    assert first.ocr_pages == [] and calls == [], "a text PDF is not OCR'd on its own"

    resp = client.post(url)
    assert resp.status_code == 202, resp.content
    assert resp.json()["forced_ocr"] is True
    run_pending_jobs()
    latest = ExtractionRun.objects.order_by("-generation").first()
    assert latest.generation == 2 and latest.status == ExtractionRun.Status.READY
    assert latest.ocr_pages == [1]
    assert latest.details.get("force_ocr") is True
    assert calls == [["--mode", "force"]]
    assert latest.rendition is not None, "OCR text comes with a reading copy"
    assert Blob.objects.get(sha256=hashlib.sha256(simple_pdf).hexdigest()).path.read_bytes() == simple_pdf


@pytest.mark.django_db(transaction=True)
def test_run_ocr_only_for_pdfs_and_images(client, isolated_vault):
    label = upload(client, b"# Notes\n\nPlain text.\n", name="notes.md").json()["label"]
    run_pending_jobs()
    resp = client.post(f"/api/proceedings/C1/evidence/{label}/versions/1/ocr")
    assert resp.status_code == 400
    assert ExtractionRun.objects.count() == 1

@pytest.mark.django_db(transaction=True)
def test_handler_is_idempotent_and_reconciler_recovers_dead_worker(client, simple_pdf):
    upload(client, simple_pdf)
    run = ExtractionRun.objects.get()
    # A worker claimed the run and then died.
    ExtractionRun.objects.filter(id=run.id).update(
        status=ExtractionRun.Status.RUNNING, attempts=1, started_at="2000-01-01T00:00:00Z"
    )
    assert jobs.run_extraction(run.id) == "skipped", "a running job is not claimed twice"
    assert jobs.reconcile()["recovered"] == 1
    assert jobs.run_extraction(run.id) == "ready"
    assert jobs.run_extraction(run.id) == "skipped", "a finished job is not redone"
    run.refresh_from_db()
    assert run.blocks.count() == 1 and run.attempts == 2


@pytest.mark.django_db(transaction=True)
def test_reconciler_removes_stale_temp_files(client, isolated_vault):
    import os
    import time

    stale = vault.tmp_dir() / "old.part"
    stale.write_bytes(b"x")
    old = time.time() - 3 * 24 * 3600
    os.utime(stale, (old, old))
    fresh = vault.tmp_dir() / "new.part"
    fresh.write_bytes(b"y")
    assert jobs.reconcile()["temp_removed"] == 1
    assert not stale.exists() and fresh.exists()


def test_search_normalization():
    from caseorg_core.extraction.pdf import normalize_for_search

    assert normalize_for_search("  Approval—REQUEST  pending ") == "approval-request pending"
    assert normalize_for_search("승인 요청") == "승인 요청"


def test_vault_receive_hashes_stream(isolated_vault):
    data = b"abc" * 1000
    temp = vault.receive(io.BytesIO(data))
    assert temp.sha256 == hashlib.sha256(data).hexdigest() and temp.size == len(data)
    temp.discard()


@pytest.mark.django_db(transaction=True)
def test_seeded_ev0042_is_one_file_with_three_scoped_acquisitions(client):
    call_command("seed_demo", "--reset")
    ev42_blobs = Blob.objects.filter(versions__evidence_item__label="EV-0042").distinct()
    assert ev42_blobs.count() == 3
    assert len(set(ev42_blobs.values_list("sha256", flat=True))) == 1
    assert len(set(ev42_blobs.values_list("relative_path", flat=True))) == 3
    assert ExtractionRun.objects.filter(version__evidence_item__label="EV-0042").count() == 3
    assert Acquisition.objects.filter(evidence_item__label="EV-0042").count() == 3
    for code, source in [("C1", "Northgate, list of documents"), ("C2", "Jordan Lee's own mailbox")]:
        detail = client.get(f"/api/proceedings/{code}/evidence/EV-0042").json()
        assert [a["received_from"] for a in detail["acquisitions"]] == [source]
    # The restricted minutes exist only in C3.
    assert client.get("/api/proceedings/C3/evidence/EV-0901").status_code == 200
    for code in ("C1", "C2"):
        assert client.get(f"/api/proceedings/{code}/evidence/EV-0901").status_code == 404
        labels = [r["label"] for r in client.get(f"/api/proceedings/{code}/evidence").json()]
        assert "EV-0901" not in labels
    # Running the seed again is a no-op; --reset rebuilds cleanly.
    call_command("seed_demo")
    assert Acquisition.objects.filter(evidence_item__label="EV-0042").count() == 3
    call_command("seed_demo", "--reset")
    # EV-0042 has one per-case synthetic item in each of C1, C2, C3; EV-0043 in C1; EV-0901 in C3.
    assert EvidenceItem.objects.filter(label="EV-0042", is_synthetic=True).count() == 3
    for label in ("EV-0043", "EV-0901"):
        assert EvidenceItem.objects.filter(label=label, is_synthetic=True).count() == 1
    assert Acquisition.objects.filter(evidence_item__label="EV-0042").count() == 3


@pytest.mark.django_db(transaction=True)
def test_import_uses_provisional_label_when_spoke_has_no_label_block(client, simple_pdf, isolated_vault):
    from caseorg_core.sync.identity import current_replica
    from caseorg_core.sync.models import LabelBlock, Replica

    Replica.objects.filter(pk=1).update(role=Replica.Role.SPOKE)
    LabelBlock.objects.all().delete()
    tag = current_replica().uuid.hex[-6:].upper()

    first = upload(client, simple_pdf)
    assert first.status_code == 201, first.content
    assert first.json()["label"] == f"EV-{tag}-0001"

    second = upload(client, b"# Notes\n\nSecond file.\n", name="notes.md")
    assert second.status_code == 201, second.content
    assert second.json()["label"] == f"EV-{tag}-0002"

    # Once a block arrives from the server, subsequent imports resume normal EV-NNNN labels.
    LabelBlock.objects.create(series="evidence", start=500, end=549, next_value=500, replica=current_replica().uuid)
    third = upload(client, b"# Notes\n\nThird file.\n", name="notes2.md")
    assert third.status_code == 201, third.content
    assert third.json()["label"] == "EV-0500"



@pytest.mark.django_db(transaction=True)
def test_replacing_with_any_existing_version_leaves_sources_and_current_version_alone(client, simple_pdf):
    first = upload(client, simple_pdf).json()
    target = {"attach_to": first["label"], "replace_file": True}
    same = upload(client, simple_pdf, name="renamed.pdf", **target)
    assert same.status_code == 200 and same.json()["unchanged"]
    assert same.json()["acquisition_id"] == first["acquisition_id"]
    second = upload(client, fixtures.text_pdf([["Revised invoice"]]), **target)
    assert second.status_code == 201 and second.json()["version"]["number"] == 2
    older = upload(client, simple_pdf, **target)
    assert older.status_code == 200 and older.json()["unchanged"]
    assert EvidenceItem.objects.get().versions.count() == Acquisition.objects.count() == UseGrant.objects.count() == 2
    # Intentionally recording another source is still supported.
    assert upload(client, simple_pdf, attach_to=first["label"]).status_code == 201
    assert Acquisition.objects.count() == 3


@pytest.mark.django_db(transaction=True)
def test_replacement_and_retries_require_visible_destination(client, simple_pdf):
    request_id = uuid.uuid4().hex
    first = upload(client, simple_pdf, request_id=request_id).json()
    target = {"attach_to": first["label"], "replace_file": True}
    assert upload(client, simple_pdf, proceeding="C2", **target).status_code == 404
    assert upload(client, simple_pdf, proceeding="inbox", **target).status_code == 400
    assert upload(client, simple_pdf, replace_file=True).status_code == 400
    for code in ("C2", "inbox"):
        replay = upload(client, simple_pdf, proceeding=code, request_id=request_id)
        assert replay.status_code == 409 and "label" not in replay.json()
    assert Acquisition.objects.count() == 1
