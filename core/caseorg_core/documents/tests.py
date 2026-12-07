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

    assert Blob.objects.count() == 1, "bytes are stored once"
    assert Acquisition.objects.count() == 2
    # C2's import is told an identical file exists elsewhere, but not its label.
    assert c2["duplicate_of"] == [] and c2["duplicate_elsewhere"] is True

    c3 = client.get("/api/proceedings/C3/evidence").json()
    assert c3 == [], "no grant for C3: nothing is visible"

    detail = client.get(f"/api/proceedings/C2/evidence/{c2['label']}").json()
    assert [a["received_from"] for a in detail["acquisitions"]] == ["Our own records"]
    # C1's item cannot be opened from C2, even by guessing its label.
    assert client.get(f"/api/proceedings/C2/evidence/{c1['label']}").status_code == 404
    assert client.get(f"/api/proceedings/C2/evidence/{c1['label']}/versions/1/file").status_code == 404
    assert client.get(f"/api/proceedings/C2/evidence/{c1['label']}/versions/1/text").status_code == 404


@pytest.mark.django_db(transaction=True)
def test_attaching_a_copy_only_exposes_its_own_acquisition(client, simple_pdf):
    c1 = upload(client, simple_pdf, proceeding="C1", received_from="Disclosed in C1",
                conditions="Implied undertaking").json()
    upload(client, simple_pdf, proceeding="C2", received_from="Our own records", attach_to=c1["label"])
    assert EvidenceItem.objects.count() == 1
    detail = client.get(f"/api/proceedings/C2/evidence/{c1['label']}").json()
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

    def fake_ocr(src, dest, languages, extra=None):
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
    assert Blob.objects.filter(versions__evidence_item__label="EV-0042").distinct().count() == 1
    assert ExtractionRun.objects.filter(version__evidence_item__label="EV-0042").count() == 1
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
    # Other feature seeders add their own synthetic items; check ours exactly once each.
    for label in ("EV-0042", "EV-0043", "EV-0901"):
        assert EvidenceItem.objects.filter(label=label, is_synthetic=True).count() == 1
    assert Acquisition.objects.filter(evidence_item__label="EV-0042").count() == 3
