import io
import re
from datetime import timedelta
from types import SimpleNamespace

import pikepdf
import pdfplumber
import pytest
from django.contrib.auth import get_user_model
from django.utils import timezone
from fpdf import FPDF
from rest_framework.test import APIClient

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents.models import UseGrant
from caseorg_core.search.tests import find, passages

from . import fixtures, pdf, pdf_review, pdf_review_geometry, pdf_review_runtime
from .models import ExtractionRun, PdfReadingPreview, Rendition, SourceBlock
from .tests import anchor, base, client, ingest, process, user  # noqa: F401

LINE = "승인 CAD 701.25"
POLYGON = [[.1, .2], [.6, .21], [.59, .27], [.11, .26]]


@pytest.fixture
def reading(user):
    original = fixtures.statement_pdf(pages=2)
    version = ingest(user, original, "reading-review.pdf")
    run = version.extraction_runs.get()
    run.status, run.page_count = ExtractionRun.Status.READY, 2
    run.save(update_fields=["status", "page_count"])
    for page, text in enumerate(("Stored quote", "Unchanged page"), 1):
        SourceBlock.objects.create(run=run, order=page, page=page, block_type="page",
                                   origin=SourceBlock.Origin.EMBEDDED, text=text, search_text=text.lower(),
                                   words=[[0, len(text), .2, .1, .6, .15]], page_width=595.28, page_height=841.89)
    return version, run, original


@pytest.fixture
def ocr(monkeypatch, tmp_path):
    monkeypatch.setattr(pdf_review_runtime, "pack_for", lambda engine: tmp_path if engine == "ocr" else None)

    def recognize(engine, data):
        assert engine == "ocr"
        with pikepdf.open(io.BytesIO(data)) as document:
            assert len(document.pages) == 1
        return {"width": 595.28, "height": 841.89, "lines": [{"text": LINE, "polygon": POLYGON, "confidence": .89}]}

    monkeypatch.setattr(pdf_review_runtime, "infer", recognize)
    return recognize


def submit(client, version, run):
    endpoint = f"{base(version)}/pdf-reviews"
    response = client.post(endpoint, {"engine": "ocr", "page": 1, "parent": run.pk}, format="json")
    assert response.status_code == 202, response.content
    pk = response.json()["id"]
    return pk, f"{endpoint}/{pk}"


def test_unpublished_then_publish_and_restore(
    user, client, reading, ocr, django_capture_on_commit_callbacks, monkeypatch, settings,
):
    version, run, original = reading
    copy = fixtures.statement_pdf(ruled=False, pages=2)
    alternate = ingest(user, copy, "reading-copy.pdf")
    run.rendition = Rendition.objects.create(source_version=version, blob=alternate.blob,
                                             kind=Rendition.Kind.OCR_PDF, pipeline_version="fixture")
    run.save(update_fields=["rendition"])
    old = anchor(client, version, run_id=run.pk, page=1, start=0, end=12).json()
    assert old["quote"] == "Stored quote"
    jobs = []
    monkeypatch.setattr(pdf_review, "async_task", lambda name, pk, **kwargs: jobs.append((name, pk)))
    with django_capture_on_commit_callbacks(execute=True):
        pk, endpoint = submit(client, version, run)
        assert submit(client, version, run)[0] == pk
    assert jobs == [("caseorg_core.extraction.pdf_review.run_preview", pk)]
    assert pdf_review.run_preview(pk) == "ready"
    preview = client.get(endpoint)
    assert preview.status_code == 200 and "no-store" in preview["Cache-Control"]
    assert preview.json()["stored"]["text"] == "Stored quote"
    assert preview.json()["proposed"]["lines"][0]["uncertain"]
    assert preview.json()["proposed"]["lines"][0]["polygon"] == POLYGON
    assert client.get(f"{base(version)}/text?page=1").json()["blocks"][0]["text"] == "Stored quote"
    assert not passages(find(client, "C1", "701.25"))
    settings.CASEORG_DOCUMENT_INTELLIGENCE_DISABLED = {"alternate-ocr"}
    assert client.post(endpoint, {"confirmed": True}, format="json").status_code == 422
    assert client.get(endpoint).json()["proposed"]["text"] == LINE
    settings.CASEORG_DOCUMENT_INTELLIGENCE_DISABLED = set()
    assert client.post(endpoint, {"confirmed": "true"}, format="json").status_code == 400
    assert client.post(endpoint, {"confirmed": True}, format="json").status_code == 200
    new = pdf_review.parent_for(version)
    assert new.generation == run.generation + 1 and new.ocr_pages == [1]
    assert new.rendition_id == run.rendition_id
    assert new.tool_versions["paddleocr"] == "3.8.0"
    assert new.blocks.get(page=2).text == run.blocks.get(page=2).text
    assert new.blocks.get(page=2).words == run.blocks.get(page=2).words
    assert not PdfReadingPreview.objects.filter(pk=pk).exists()
    assert passages(find(client, "C1", "701.25")) == [(version.evidence_item.label, 1)]
    current = client.get(f"{base(version)}/text?page=1&words=1").json()["blocks"][0]
    assert current["line_geometry"] and current["text"] == LINE
    # The Passages selector cites the stored code-point range of the detected line.
    created = anchor(client, version, run_id=new.pk, page=1, start=0, end=len(LINE))
    assert created.status_code == 201, created.content
    new_pin = created.json()
    assert new_pin["quote"] == LINE and new_pin["origin"] == "ocr"
    assert new_pin["segments"][0]["rects"] == [[.1, .2, .6, .27]]
    historical = client.get(f"{base(version)}/text", {"anchor": old["id"], "page": 1}).json()
    assert historical["historical"] and historical["run"]["id"] == run.pk
    assert historical["blocks"][0]["text"] == old["quote"]
    response = client.get(f"{base(version)}/file?copy=reading")
    assert b"".join(response.streaming_content) == copy
    response = client.get(f"{base(version)}/file?copy=original")
    assert b"".join(response.streaming_content) == original

    settings.CASEORG_DOCUMENT_INTELLIGENCE_DISABLED = {"alternate-ocr"}
    restore = client.post(f"{base(version)}/pdf-reviews/restore",
                          {"parent": new.pk, "prior": run.pk, "confirmed": True}, format="json")
    assert restore.status_code == 200, restore.content
    restored = pdf_review.parent_for(version)
    assert restored.pk not in (new.pk, run.pk) and restored.generation == new.generation + 1
    assert restored.blocks.get(page=1).text == "Stored quote"
    assert not passages(find(client, "C1", "701.25"))
    pinned = client.get(f"{base(version)}/text", {"anchor": new_pin["id"], "page": 1}).json()
    assert pinned["historical"] and pinned["blocks"][0]["text"] == LINE


def test_confirmed_vision_preview_keeps_the_digest_used_for_inference(client, reading, ocr, monkeypatch, settings):
    version, run, original = reading
    digest = "a" * 64

    def recognize(engine, data):
        output = ocr(engine, data)
        output["vision_sha256"] = digest
        output["note_model"] = "c" * 64
        output["lines"][0].update(confidence=1, disagreement=True, alternative="승인 CAD 707.25")
        return output

    monkeypatch.setattr(pdf_review_runtime, "infer", recognize)
    pk, endpoint = submit(client, version, run)
    assert pdf_review.run_preview(pk) == "ready"
    proposed = client.get(endpoint).json()["proposed"]
    assert proposed["lines"][0]["uncertain"]
    assert proposed["alternatives"] == {"0": "승인 CAD 707.25"}
    assert pdf_review.parent_for(version).pk == run.pk
    settings.CASEORG_PDF_VISION_SHA256 = "b" * 64
    assert client.post(endpoint, {"confirmed": True}, format="json").status_code == 200
    published = pdf_review.parent_for(version)
    assert published.tool_versions["vision_ocr"] == digest
    assert "paddleocr" not in published.tool_versions
    block = published.blocks.get(page=1)
    assert block.text == LINE
    assert "707.25" not in block.search_text
    assert "707.25" not in str(block.geometry)
    assert version.blob.path.read_bytes() == original


def test_optional_pack_unavailable(client, reading, monkeypatch):
    version, run, _ = reading
    monkeypatch.setattr(pdf_review_runtime, "pack_for", lambda engine: None)
    endpoint = f"{base(version)}/pdf-reviews"
    assert client.get(endpoint).json()["engines"] == []
    response = client.post(endpoint, {"engine": "ocr", "page": 1, "parent": run.pk}, format="json")
    assert response.status_code == 422 and not PdfReadingPreview.objects.exists()


@pytest.mark.parametrize(("engine", "feature"), [("layout", "pdf-layout"), ("ocr", "alternate-ocr")])
def test_disabled_pdf_engine_refuses_new_and_queued_previews(client, reading, monkeypatch, settings, engine, feature):
    version, run, _ = reading
    endpoint = f"{base(version)}/pdf-reviews"
    payload = {"engine": engine, "page": 1, "parent": run.pk}
    with monkeypatch.context() as patch:
        patch.setattr(pdf_review_runtime, "pack_for", lambda _: version.blob.path.parent)
        response = client.post(endpoint, payload, format="json")
    assert response.status_code == 202
    pk = response.json()["id"]
    settings.CASEORG_DOCUMENT_INTELLIGENCE_DISABLED = {feature}
    monkeypatch.setattr(pdf_review_runtime, "read_page", lambda *_: pytest.fail("disabled preview opened PDF"))
    assert engine not in client.get(endpoint).json()["engines"]
    assert client.post(endpoint, payload, format="json").status_code == 422
    assert pdf_review.run_preview(pk) == "failed"
    draft = f"{endpoint}/{pk}"
    assert "disabled" in client.get(draft).json()["error"]
    assert client.post(endpoint, {**payload, "retry": pk}, format="json").status_code == 422
    assert client.delete(draft).status_code == 204
    assert pdf_review.parent_for(version).pk == run.pk


def test_preview_source_serves_only_the_verified_cropped_page(user, client, reading, ocr, monkeypatch, tmp_path):
    version, run, _ = reading
    doc = FPDF(unit="pt", format=(400, 600))
    doc.set_font("Helvetica", size=18)
    for text in ("Not in preview", "Second page total"):
        doc.add_page()
        doc.text(60, 150, text)
    stream = io.BytesIO()
    with pikepdf.open(io.BytesIO(bytes(doc.output()))) as original:
        original.pages[1].obj.CropBox = pikepdf.Array([20, 30, 380, 560])
        original.pages[1].obj.Rotate = 90
        original.save(stream)
    copy = ingest(user, stream.getvalue(), "crop-reading-copy.pdf")
    run.rendition = Rendition.objects.create(source_version=version, blob=copy.blob,
                                             kind=Rendition.Kind.OCR_PDF, pipeline_version="fixture")
    run.save(update_fields=["rendition"])
    run.blocks.filter(page=2).update(page_width=530, page_height=360, rotation=90)
    endpoint = f"{base(version)}/pdf-reviews"
    response = client.post(endpoint, {"engine": "ocr", "page": 2, "parent": run.pk}, format="json")
    assert response.status_code == 202, response.content
    pk = response.json()["id"]
    source = f"{endpoint}/{pk}/source"
    assert client.get(source).status_code == 409
    worker_input = []

    def recognize(engine, data):
        worker_input.append(data)
        return {**ocr(engine, data), "width": 530, "height": 360}

    monkeypatch.setattr(pdf_review_runtime, "infer", recognize)
    assert pdf_review.run_preview(pk) == "ready"
    response = client.get(source)
    assert response.status_code == 200 and response["Content-Type"] == "application/pdf"
    assert "no-store" in response["Cache-Control"]
    for data in (response.content, worker_input[0]):
        with pdfplumber.open(io.BytesIO(data)) as preview:
            assert len(preview.pages) == 1
            page = preview.pages[0]
            assert page.rotation == 90 and page.cropbox == (30, 20, 560, 380)
            assert page.extract_text().replace("\n", " ") == "Second page total"

    second = APIClient()
    second.force_authenticate(get_user_model().objects.create_user(username="other-reviewer"))
    assert second.get(source).status_code == 404
    assert client.get(source.replace("/C1/", "/C2/")).status_code == 404
    altered = tmp_path / "altered.pdf"
    altered.write_bytes(b"Not the verified rendition")
    with monkeypatch.context() as patch:
        patch.setattr(type(copy.blob), "path", property(lambda _: altered))
        failure = client.get(source)
        assert failure.status_code == 422 and failure["Content-Type"] != "application/pdf"
    version.extraction_runs.create(generation=run.generation + 1, status="ready")
    assert client.get(source).status_code == 409


def test_image_only_baseline_can_be_reviewed_and_restored(client, reading, ocr):
    version, run, _ = reading
    run.status = ExtractionRun.Status.NEEDS_REVIEW
    run.save(update_fields=["status"])
    run.blocks.filter(page=1).update(text="", search_text="", words=[])
    endpoint = f"{base(version)}/pdf-reviews"
    assert client.get(f"{base(version)}/text?page=1").json()["blocks"] == []
    assert client.get(endpoint).json()["parent"] == run.pk
    pk, draft = submit(client, version, run)
    assert pdf_review.run_preview(pk) == "ready"
    assert client.post(draft, {"confirmed": True}, format="json").status_code == 200
    new = pdf_review.parent_for(version)
    assert client.get(endpoint).json()["history"] == [
        {"id": run.pk, "generation": run.generation, "status": "needs_review"},
    ]
    response = client.post(f"{endpoint}/restore", {"parent": new.pk, "prior": run.pk, "confirmed": True}, format="json")
    assert response.status_code == 200, response.content
    assert not pdf_review.parent_for(version).blocks.get(page=1).text


@pytest.mark.parametrize("engine", ["ocr", "scan"])
def test_opted_in_failed_standard_ocr_leaves_original_geometry(user, ocr, settings, monkeypatch, engine):
    settings.CASEORG_PDF_OCR_PACK = "/synthetic-pack" if engine == "ocr" else ""
    if engine == "scan":
        monkeypatch.setenv("CASEORG_PAGE_OCR", "/synthetic-reader")
        monkeypatch.setattr(pdf_review_runtime, "pack_for", lambda name: True if name == "scan" else None)
    monkeypatch.setattr(pdf, "scanned_pages", lambda _: [1])

    def fail(*args, **kwargs):
        raise pdf.StepFailed("ocr", "Synthetic standard OCR failure")

    monkeypatch.setattr(pdf, "run_ocr", fail)
    version = ingest(user, fixtures.statement_pdf(), "failed-baseline.pdf")
    run = process(version)
    assert run.status == ExtractionRun.Status.NEEDS_REVIEW and "Standard OCR failed" in run.error
    assert run.rendition_id is None and run.blocks.get(page=1).words
    assert pdf_review.parent_for(version).pk == run.pk


def test_scope_and_revoke_during_inference(client, reading, ocr, monkeypatch):
    version, run, _ = reading
    pk, endpoint = submit(client, version, run)
    second = APIClient()
    second.force_authenticate(get_user_model().objects.create_user(username="second-reviewer"))
    assert second.get(endpoint).status_code == 404
    assert client.get(endpoint.replace("/C1/", "/C2/")).status_code == 404

    def revoke_after_read(*args):
        result = ocr(*args)
        UseGrant.objects.filter(proceeding=Proceeding.objects.get(code="C1")).update(status=UseGrant.Status.REVOKED)
        return result

    monkeypatch.setattr(pdf_review_runtime, "infer", revoke_after_read)
    assert pdf_review.run_preview(pk) == "unavailable"
    row = PdfReadingPreview.objects.get(pk=pk)
    assert row.result == {} and row.state == PdfReadingPreview.State.FAILED
    assert client.get(endpoint).status_code == 404
    assert pdf_review.parent_for(version).pk == run.pk


def test_promotion_rejects_changed_generation_and_corrupt_bytes(client, reading, ocr, monkeypatch, tmp_path):
    version, run, _ = reading
    pk, endpoint = submit(client, version, run)
    assert pdf_review.run_preview(pk) == "ready"
    # Change only what the verified vault stream returns, not the write-once fixture.
    bad_file = tmp_path / "changed.pdf"
    bad_file.write_bytes(b"Not the recorded PDF.")
    with monkeypatch.context() as patch:
        patch.setattr(type(version.blob), "path", property(lambda _: bad_file))
        assert client.post(endpoint, {"confirmed": True}, format="json").status_code == 422
    assert pdf_review.parent_for(version).pk == run.pk
    newer = version.extraction_runs.create(generation=run.generation + 1, profile="test", status="ready")
    assert client.post(endpoint, {"confirmed": True}, format="json").status_code == 409
    assert client.get(endpoint).status_code == 409
    assert pdf_review.parent_for(version).pk == newer.pk


def test_audit_failure_rolls_back_publication(client, reading, ocr, monkeypatch):
    version, run, _ = reading
    pk, endpoint = submit(client, version, run)
    assert pdf_review.run_preview(pk) == "ready"
    monkeypatch.setattr(pdf_review.audit, "record", lambda *args, **kwargs: None)
    response = client.post(endpoint, {"confirmed": True}, format="json")
    assert response.status_code == 422 and "recorded" in response.json()["detail"]
    assert list(version.extraction_runs.values_list("pk", flat=True)) == [run.pk]
    assert client.get(endpoint).json()["state"] == "ready"


def test_retry_failed_preview_queues_new_job_without_changing_reading(
    client, reading, ocr, monkeypatch, django_capture_on_commit_callbacks,
):
    version, run, _ = reading
    pk, previous = submit(client, version, run)
    endpoint = f"{base(version)}/pdf-reviews"
    request = {"engine": "ocr", "page": 1, "parent": run.pk, "retry": pk}
    jobs = []
    monkeypatch.setattr(pdf_review, "async_task", lambda name, pk, **kwargs: jobs.append(pk))
    with django_capture_on_commit_callbacks(execute=True):
        assert client.post(endpoint, request, format="json").status_code == 409
    assert jobs == []
    with monkeypatch.context() as patch:
        def fail(*args):
            raise pdf_review_runtime.ReviewUnavailable("Synthetic engine failure")

        patch.setattr(pdf_review_runtime, "infer", fail)
        assert pdf_review.run_preview(pk) == "failed"
    assert client.get(previous).json()["state"] == "failed"
    assert submit(client, version, run)[0] == pk  # Ordinary submit remains idempotent.

    with django_capture_on_commit_callbacks(execute=True):
        retry = client.post(endpoint, request, format="json")
        assert retry.status_code == 202, retry.content
        fresh = retry.json()
        assert fresh["id"] != pk and fresh["state"] == "pending" and fresh["error"] is None
        assert client.post(endpoint, request, format="json").status_code == 409
    assert jobs == [fresh["id"]]
    assert client.get(previous).status_code == 404
    assert pdf_review.run_preview(pk) == "skipped"
    assert pdf_review.run_preview(fresh["id"]) == "ready"
    assert pdf_review.parent_for(version).pk == run.pk
    assert client.get(f"{base(version)}/text?page=1").json()["blocks"][0]["text"] == "Stored quote"
    assert not passages(find(client, "C1", "701.25"))


def test_retry_cannot_replace_another_actors_preview_or_a_stale_generation(client, reading, ocr):
    version, run, _ = reading
    pk, _ = submit(client, version, run)
    PdfReadingPreview.objects.filter(pk=pk).update(state=PdfReadingPreview.State.FAILED)
    endpoint = f"{base(version)}/pdf-reviews"
    request = {"engine": "ocr", "page": 1, "parent": run.pk, "retry": pk}
    other = APIClient()
    other.force_authenticate(get_user_model().objects.create_user(username="other-retry-reviewer"))
    assert other.post(endpoint, request, format="json").status_code == 409
    assert PdfReadingPreview.objects.get().pk == pk

    version.extraction_runs.create(generation=run.generation + 1, status=ExtractionRun.Status.READY)
    assert client.post(endpoint, request, format="json").status_code == 409
    assert PdfReadingPreview.objects.get().pk == pk


def test_discard_running_and_expire_abandoned(client, reading, ocr, monkeypatch):
    version, run, _ = reading
    pk, endpoint = submit(client, version, run)

    def discard(*args):
        assert client.delete(endpoint).status_code == 204
        other = client.post(f"{base(version)}/pdf-reviews",
                            {"engine": "ocr", "page": 2, "parent": run.pk}, format="json")
        assert other.status_code == 202
        assert pdf_review.run_preview(other.json()["id"]) == "busy"
        return ocr(*args)

    monkeypatch.setattr(pdf_review_runtime, "infer", discard)
    assert pdf_review.run_preview(pk) == "skipped"
    assert client.get(endpoint).status_code == 404
    assert pdf_review.parent_for(version).pk == run.pk
    pk, endpoint = submit(client, version, run)
    now = timezone.now()
    PdfReadingPreview.objects.filter(pk=pk).update(created_at=now - timedelta(minutes=30))
    pdf_review.expire(now)
    assert client.get(endpoint).json()["state"] == "failed"
    pdf_review.expire(now + timedelta(days=1))
    assert client.get(endpoint).status_code == 404


def test_layout_preserves_tokens_and_merged_cell_spans():
    text = "Left 오른쪽\nCAD 25.00 KRW 33,000\nMerged title"
    positions = [(.1, .1), (.6, .1), (.1, .2), (.2, .2), (.6, .2), (.7, .2), (.1, .6), (.2, .6)]
    words = [[*token.span(), x, y, x + .08, y + .04]
             for token, (x, y) in zip(re.finditer(r"\S+", text), positions, strict=True)]
    block = SimpleNamespace(text=text, words=words, page_width=400, page_height=600)
    table = {"label": "table", "box": [.05, .54, .95, .9],
             "cells": [{"box": [.05, .54, .95, .7], "row": 0, "column": 0, "row_span": 1, "column_span": 2}]}
    result = {"width": 400, "height": 600, "regions": [
        {"label": "text", "box": [.05, .07, .43, .4]},
        {"label": "text", "box": [.55, .07, .95, .4]}, table,
    ]}
    mapped = pdf_review_geometry.translate("layout", block, result)
    assert mapped["promotable"] and mapped["text"] == "Left\nCAD 25.00\n\n오른쪽\nKRW 33,000\n\nMerged title"
    assert mapped["regions"][2]["cells"][0]["column_span"] == 2
    assert mapped["regions"][2]["cells"][0]["text"] == "Merged title"
    assert sorted(mapped["text"][a:b] for a, b, *_ in mapped["words"]) == sorted(text[a:b] for a, b, *_ in words)
    result["regions"].pop(1)
    unmatched = pdf_review_geometry.translate("layout", block, result)
    assert unmatched["unmatched"] == 3 and not unmatched["promotable"]


def test_reviewed_ocr_line_requires_confirmation_and_preserves_source(client, reading, ocr):
    version, run, original = reading
    pk, endpoint = submit(client, version, run)
    assert pdf_review.run_preview(pk) == "ready"
    correction = {"0": "승인 CAD 701.35"}
    assert client.post(endpoint, {"corrections": correction}, format="json").status_code == 400
    for invalid in [{"1": "other"}, {"0": "two\nlines"}, {"0": " "}, {"0": 34}, ["line"]]:
        assert client.post(endpoint, {"confirmed": True, "corrections": invalid}, format="json").status_code == 422
    assert pdf_review.parent_for(version).pk == run.pk
    assert client.post(endpoint, {"confirmed": True, "corrections": correction}, format="json").status_code == 200
    published = pdf_review.parent_for(version)
    block = published.blocks.get(page=1)
    assert block.text == correction["0"]
    assert block.geometry["pdf_review"]["lines"][0]["reviewed_from"] == LINE
    assert published.details["pdf_review"]["corrected_lines"] == 1
    assert passages(find(client, "C1", "701.35"))
    assert version.blob.path.read_bytes() == original


def test_whole_page_review_with_no_lines(client, reading, ocr, monkeypatch):
    version, run, original = reading

    def recognize(engine, data):
        return dict(ocr(engine, data), lines=[], fullPage=True, cursive="a misreading",
                    vision_sha256="a" * 64, note_model="b" * 64)

    monkeypatch.setattr(pdf_review_runtime, "infer", recognize)
    pk, endpoint = submit(client, version, run)
    assert pdf_review.run_preview(pk) == "ready"
    proposal = client.get(endpoint).json()["proposed"]
    assert proposal["cursive"] == "a misreading" and not proposal["promotable"]
    transcript = "Expenses\nCobalt receipt"
    assert client.post(endpoint, {"transcript": transcript}, format="json").status_code == 400
    for data in [{}, {"transcript": transcript, "corrections": {}},
                 {"transcript": " "}, {"transcript": "a\x00b"}, {"transcript": "x" * 12001}]:
        assert client.post(endpoint, {"confirmed": True, **data}, format="json").status_code == 422
    assert pdf_review.parent_for(version).pk == run.pk
    assert client.post(endpoint, {"confirmed": True, "transcript": transcript}, format="json").status_code == 200
    published = pdf_review.parent_for(version)
    block = published.blocks.get(page=1)
    assert block.geometry["pdf_review"] == {"page_level": True, "reviewed_from": "a misreading"}
    assert block.words == [[0, len(transcript), 0, 0, 1, 1]]
    assert published.tool_versions["note_model"] == "b" * 64
    assert passages(find(client, "C1", "Cobalt receipt"))
    assert version.blob.path.read_bytes() == original


def test_plain_ocr_cannot_accept_page_transcript(client, reading, ocr):
    version, run, _ = reading
    pk, endpoint = submit(client, version, run)
    assert pdf_review.run_preview(pk) == "ready"
    assert client.post(endpoint, {"confirmed": True, "transcript": "other"}, format="json").status_code == 422


def test_heading_correction_keeps_strike_on_original_digit(client, reading, ocr):
    version, run, _ = reading
    block = run.blocks.get(page=1)
    block.text = "Orders\n6.7. The order was shipped."
    block.geometry = {"marks": {"struck": [[7, 9]], "underlined": [[9, 11]]}}
    block.save()
    pk, endpoint = submit(client, version, run)
    assert pdf_review.run_preview(pk) == "ready"
    preview = PdfReadingPreview.objects.get(pk=pk)
    end = len(block.text)
    preview.result.update(text=block.text, lines=[dict(start=0, end=6), dict(start=7, end=end)],
                          words=[[0, 6, 0, 0, .3, .1], [7, end, 0, .1, .9, .2]])
    preview.save()
    assert client.get(endpoint).json()["stored"]["marks"] == block.geometry["marks"]
    payload = {"confirmed": True, "corrections": {"0": "Sale", "1": "6.8. The order was delivered."}}
    invalid = client.post(endpoint, {**payload, "preview_marks": True}, format="json")
    assert invalid.status_code == 422 and "underlined" in invalid.json()["detail"]
    assert invalid.json()["review_line"] == 1
    assert "delivered" not in invalid.json()["detail"]
    rejected = client.post(endpoint, payload, format="json")
    assert rejected.status_code == 422 and rejected.json() == invalid.json()
    assert pdf_review.parent_for(version).pk == run.pk
    payload["corrections"]["1"] = "6.7. The order was delivered."
    check = client.post(endpoint, {"preview_marks": True, "corrections": payload["corrections"]}, format="json")
    assert check.json() == {"text": "Sale\n6.7. The order was delivered.",
                            "marks": {"struck": [[5, 7]], "underlined": [[7, 9]]}}
    assert pdf_review.parent_for(version).pk == run.pk
    assert PdfReadingPreview.objects.get(pk=pk).result == preview.result
    assert client.post(endpoint, payload, format="json").status_code == 200
    new = pdf_review.parent_for(version).blocks.get(page=1)
    assert new.geometry["marks"] == {"struck": [[5, 7]], "underlined": [[7, 9]]}
    block.refresh_from_db()
    assert block.geometry["marks"]["struck"] == [[7, 9]]


@pytest.mark.parametrize("changed", ["Title\n6.8. Words", "Title\n6.7. Words\n6.7. Words"])
def test_changed_or_ambiguous_marks_cannot_move(changed):
    with pytest.raises(pdf_review_runtime.ReviewUnavailable, match="underlined"):
        pdf_review_geometry.remap_marks({"marks": {"struck": [[6, 8]]}}, "Title\n6.7. Words", changed)


@pytest.mark.parametrize("verify", [False, True])
def test_scan_review_only_publishes_selected_marks_and_can_restore(client, reading, monkeypatch, verify):
    version, run, original = reading
    monkeypatch.setattr(pdf_review_runtime, "pack_for", lambda engine: True if engine == "scan" else None)
    data = {"width": 595.28, "height": 841.89, "regions": [], "fields": [], "reader": {"page_ocr": "test"},
            "lines": [{"text": "6- 7. The order", "confidence": .45, "polygon": POLYGON}],
            "tokens": [[{"text": word, "mark": mark, "box": [i * .1, .1, i * .1 + .09, .2]}
                        for i, (word, mark) in enumerate([("6-", "struck"), ("7.", "underlined"),
                                                          ("The", None), ("order", None)])]]}

    def read_scan(page, **kwargs):
        if kwargs.get("region"):
            return {"suggestion": "주문" if kwargs["language"] == "ko" else "6- 7. The order"}
        return data

    monkeypatch.setattr(pdf_review.pdf_scan, "read", read_scan)
    root = f"{base(version)}/pdf-reviews"
    response = client.post(root, {"engine": "scan", "page": 1, "parent": run.pk}, format="json")
    assert response.status_code == 202, response.content
    pk = response.json()["id"]
    assert pdf_review.run_preview(pk) == "ready"
    url = f"{root}/{pk}"
    assert len(client.get(url).json()["proposed"]["suggestions"]) == 2
    assert client.post(url, {"reread": 0}, format="json").json() == {"text": "6- 7. The order"}
    assert client.post(url, {"reread": 0, "language": "ko"}, format="json").json() == {
        "text": "주문", "language": "ko"}
    assert client.post(url, {"reread": 0, "language": "unknown"}, format="json").status_code == 400
    assert client.post(url, {"confirmed": True, "marks": [4]}, format="json").status_code == 422
    assert pdf_review.parent_for(version).pk == run.pk
    payload = {"confirmed": True, "marks": [0], "corrections": {"0": "6. 7. The order"}}
    if verify:
        payload.update(corrections={"0": "6- 7. The orders"}, verified_words={"0": 2})
        assert client.post(url, payload, format="json").status_code == 422
        assert pdf_review.parent_for(version).pk == run.pk
        payload["verified_words"] = {"0": 3}
    check = client.post(url, {**payload, "preview_marks": True}, format="json")
    assert check.status_code == 200, check.content
    assert pdf_review.parent_for(version).pk == run.pk
    result = client.post(url, payload, format="json")
    assert result.status_code == 200, result.content
    latest = pdf_review.parent_for(version)
    published = latest.blocks.get(page=1)
    assert check.json() == {"text": published.text, "marks": published.geometry["marks"]}
    assert latest.blocks.get(page=1).geometry["marks"] == {"struck": [[0, 2]], "underlined": []}
    if verify:
        block = latest.blocks.get(page=1)
        assert block.geometry["pdf_review"]["lines"][0]["verified_word"] == 3
        assert block.words[-1] == [10, 16, *data["tokens"][0][3]["box"]]
        # The new scan proposes an underline over a previously confirmed strike.
        data["tokens"][0][0]["mark"] = "underlined"
        again = client.post(root, {"engine": "scan", "page": 1, "parent": latest.pk}, format="json")
        review = again.json()["id"]
        assert pdf_review.run_preview(review) == "ready"
        proposed = client.get(f"{root}/{review}").json()["proposed"]
        assert proposed["previously_verified"] == {"0": 3}
        assert "verified_word" not in proposed["lines"][0]
        url = f"{root}/{review}"
        for operation in ("preview_marks", "confirmed"):
            conflict = client.post(url, {operation: True, "marks": [1, 0]}, format="json")
            assert conflict.status_code == 422
            assert conflict.json()["review_line"] == conflict.json()["review_suggestion"] == 0
            assert conflict.json()["review_conflicts"] == [0]
            assert "orders" not in conflict.json()["detail"]
        combined = client.post(url, {"preview_marks": True, "marks": [1]}, format="json")
        assert combined.json()["marks"] == {"struck": [[0, 2]], "underlined": [[3, 5]]}
        assert client.post(url, {"preview_marks": False, "confirmed": True}, format="json").status_code == 400
        assert pdf_review.parent_for(version).pk == latest.pk
    assert latest.tool_versions["page_ocr"] == "test"
    assert client.post(root + "/restore", {"confirmed": True, "parent": latest.pk, "prior": run.pk},
                       format="json").status_code == 200
    assert pdf_review.parent_for(version).blocks.get(page=1).text == "Stored quote"
    assert version.blob.path.read_bytes() == original


def test_multiple_conflicts_keep_valid_selections_and_original_marks(client, reading, monkeypatch):
    version, run, _ = reading
    block = run.blocks.get(page=1)
    block.text = "6. 7. Order"
    block.geometry = {"marks": {"struck": [[0, 2]], "underlined": [[3, 5]]}}
    block.save()
    monkeypatch.setattr(pdf_review_runtime, "pack_for", lambda engine: engine == "scan" or None)
    data = {"width": 595.28, "height": 841.89, "regions": [], "fields": [], "reader": {"page_ocr": "test"},
            "lines": [{"text": block.text, "confidence": .45, "polygon": POLYGON}],
            "tokens": [[{"text": word, "mark": kind, "box": [i * .2, .1, i * .2 + .1, .2]}
                        for i, (word, kind) in enumerate(zip(block.text.split(), ["underlined", "struck", "struck"]))]]}
    monkeypatch.setattr(pdf_review.pdf_scan, "read", lambda page, **kw: data)
    root = f"{base(version)}/pdf-reviews"
    pk = client.post(root, {"engine": "scan", "page": 1, "parent": run.pk}, format="json").json()["id"]
    assert pdf_review.run_preview(pk) == "ready"
    url = f"{root}/{pk}"
    for action in ("preview_marks", "confirmed"):
        response = client.post(url, {action: True, "marks": [2, 1, 0]}, format="json")
        assert response.status_code == 422
        issue = response.json()
        assert issue["review_conflicts"] == [0, 1]
        assert issue["review_line"] == issue["review_suggestion"] == 0
        assert "Order" not in issue["detail"]
        assert pdf_review.parent_for(version).pk == run.pk
    remaining = client.post(url, {"preview_marks": True, "marks": [2, 1]}, format="json")
    assert remaining.json()["review_conflicts"] == [1]
    assert client.post(url, {"confirmed": True, "marks": [2]}, format="json").status_code == 200
    assert pdf_review.parent_for(version).blocks.get(page=1).geometry["marks"] == {
        "struck": [[0, 2], [6, 11]], "underlined": [[3, 5]]}
