"""Readers for DOCX, HTML, Markdown and images, plus section anchors.

Extraction runs synchronously here (the worker is not running in tests)."""

import hashlib
import io
import re

import pytest
from django.contrib.auth import get_user_model
from django.core.management import call_command
from rest_framework.test import APIClient

from caseorg_core.cases.models import Proceeding
from caseorg_core.citations.models import Anchor
from caseorg_core.documents.intake import import_file
from caseorg_core.documents.models import DocumentVersion, UseGrant
from caseorg_core.platform.fonts import font_path

from . import docx, fixtures, jobs
from .models import ExtractionRun, Rendition, SourceBlock

PASSWORD = "a-long-test-password"
OUTBOUND = re.compile(r"tracker\.example\.invalid|https?://", re.I)


@pytest.fixture
def user(db, monkeypatch):
    monkeypatch.setenv("DEMO_USERNAME", "tester")
    monkeypatch.setenv("DEMO_PASSWORD", PASSWORD)
    call_command("seed_demo", "--no-files")
    return get_user_model().objects.get(username="tester")


@pytest.fixture
def client(user):
    c = APIClient()
    assert c.login(username="tester", password=PASSWORD)
    return c


def ingest(user, data: bytes, name: str, code="C1") -> DocumentVersion:
    result = import_file(
        user=user, stream=io.BytesIO(data), filename=name, proceeding=Proceeding.objects.get(code=code),
        request_id=hashlib.sha256(name.encode() + data[:64]).hexdigest()[:40], synthetic=True,
    )
    return result.version


def process(version: DocumentVersion) -> ExtractionRun:
    run = version.extraction_runs.order_by("-generation").first()
    assert run.status == ExtractionRun.Status.PENDING, run.error
    jobs.run_extraction(run.id)
    run.refresh_from_db()
    return run


def base(version: DocumentVersion) -> str:
    return f"/api/proceedings/C1/evidence/{version.evidence_item.label}/versions/{version.number}"


def anchor(client, version, code="C1", **body):
    return client.post(f"/api/proceedings/{code}/anchors",
                       {"label": version.evidence_item.label, "version": version.number, **body}, format="json")


def test_pdf_region_keeps_displayed_copy_across_ocr_runs(user, client):
    original = fixtures.statement_pdf()
    version = ingest(user, original, "region.pdf")
    first = version.extraction_runs.get()
    first.status, first.page_count = ExtractionRun.Status.READY, 1
    first.save(update_fields=["status", "page_count"])
    selection = {"page": 1, "rect": [0.1, 0.2, 0.4, 0.3], "description": "Stamp"}
    original_pin = anchor(client, version, **selection).json()["id"]

    alternate = fixtures.statement_pdf(ruled=False)
    other = ingest(user, alternate, "reading.pdf")
    rendition = Rendition.objects.create(
        source_version=version, blob=other.blob, kind=Rendition.Kind.OCR_PDF, pipeline_version="fixture",
    )
    second = ExtractionRun.objects.create(
        version=version, generation=2, profile="fixture", status=ExtractionRun.Status.READY, page_count=1,
        rendition=rendition,
    )
    for pin, expected_run, data in [(original_pin, first, original), (None, second, alternate)]:
        params = {"anchor": pin} if pin else {}
        text = client.get(f"{base(version)}/text", params).json()
        assert text["historical"] == bool(pin)
        assert text["run"]["id"] == expected_run.pk
        response = client.get(f"{base(version)}/file", {**params, "copy": "reading"})
        assert b"".join(response.streaming_content) == data


# ------------------------------------------------------------------ DOCX


@pytest.fixture
def docx_version(user):
    version = ingest(user, fixtures.notice_docx(), "notice.docx")
    run = process(version)
    assert run.status == ExtractionRun.Status.READY, (run.failed_step, run.error)
    return version


def test_docx_renders_two_page_fixed_pdf_and_semantic_blocks(docx_version, client):
    run = docx_version.extraction_runs.get(status=ExtractionRun.Status.READY)
    assert run.profile == docx.PIPELINE
    assert run.page_count == 2
    assert run.rendition.kind == Rendition.Kind.FIXED_PDF
    assert run.rendition.produced_by_id == run.id
    assert run.rendition.blob.media_type == "application/pdf"
    assert run.rendition.blob.sha256 != docx_version.blob.sha256, "original bytes are never replaced"
    assert run.details["rendering"]["page_count"] == 2
    assert "LibreOffice" in run.details["rendering"]["converter"]
    assert run.details["tracked_changes"]["deleted_runs"] == 1

    pages = list(run.blocks.filter(page__isnull=False).order_by("page"))
    assert [p.page for p in pages] == [1, 2]
    assert "Widgets" in pages[1].text and "Widgets" not in pages[0].text, "page break respected"
    assert all(p.search_text == "" for p in pages), "rendered page text is display-only"

    sections = {b.block_key: b for b in run.blocks.filter(page__isnull=True)}
    assert sections["p1"].block_type == "heading"
    assert sections["t1.r3.c1"].text == "Widgets" and sections["t1.r3.c2"].text == "215"
    assert sections["t1.r3.c2"].heading_path[-1] == "Schedule of materials"
    assert sections["t1.r3.c1"].page_hint == 2
    assert sections["p4"].text == "The request remains pending before the council."
    search = " ".join(b.search_text for b in run.blocks.all())
    assert "widgets" in search and "membrane" in search
    assert fixtures.DELETED_WORD.lower() not in search, "tracked deletion stays out of search"
    assert fixtures.HIDDEN_WORD.lower() not in search, "hidden text stays out of search"

    # The reading copy served to the PDF reader is the fixed rendering.
    resp = client.get(f"{base(docx_version)}/file?copy=reading")
    assert resp.status_code == 200 and resp["Content-Type"] == "application/pdf"
    assert b"".join(resp.streaming_content).startswith(b"%PDF")


def test_docx_page_anchor_round_trip(docx_version, client):
    page2 = docx_version.extraction_runs.get(status="ready").blocks.get(page=2)
    start = page2.text.index("Widgets")
    resp = anchor(client, docx_version, page=2, start=start, end=start + len("Widgets 215"))
    assert resp.status_code == 201, resp.content
    body = resp.json()
    assert body["quote"] == "Widgets 215"
    assert body["locator"]["kind"] == "pdf_page" and body["locator"]["copy"] == "fixed"
    assert body["locator_label"] == "fixed PDF p. 2"
    assert body["segments"][0]["rects"], "rectangles on the fixed PDF"
    assert body["alignment"]["status"] == "resolved"
    again = client.get(f"/api/proceedings/C1/anchors/{body['id']}").json()
    assert again["quote"] == "Widgets 215" and again["alignment"]["status"] == "resolved"


def test_docx_render_failure_is_recorded(user, monkeypatch):
    def boom(*a, **k):
        raise docx.StepFailed("render", "LibreOffice could not render the Word file (exit 1: test)")

    monkeypatch.setattr(docx, "convert", boom)
    version = ingest(user, fixtures.notice_docx(), "broken.docx")
    run = process(version)
    assert run.status == ExtractionRun.Status.FAILED
    assert run.failed_step == "render" and "LibreOffice" in run.error
    new = jobs.retry(run)
    assert new.generation == run.generation + 1 and new.status == ExtractionRun.Status.PENDING


# ------------------------------------------------------------------ HTML


@pytest.fixture
def html_version(user):
    version = ingest(user, fixtures.hostile_html(), "bulletin.html")
    run = process(version)
    assert run.status == ExtractionRun.Status.READY, (run.failed_step, run.error)
    return version


def test_html_preview_removes_everything_that_loads_or_runs(html_version, client):
    resp = client.get(f"{base(html_version)}/preview")
    assert resp.status_code == 200
    csp = resp["Content-Security-Policy"]
    assert csp.startswith("default-src 'none'; img-src 'self' data:; style-src 'unsafe-inline'; sandbox")
    assert resp["X-Frame-Options"] == "SAMEORIGIN"
    assert resp["Content-Type"].startswith("text/html")
    page = resp.content.decode()
    low = page.lower()
    for bad in ("<script", "onerror", "onload", "onclick", "<link", "url(", "@import", "@font-face", "<form",
                "<input", "<button", "<iframe", "<object", "<svg", "<video", "<base", "http-equiv", "src=\"x\""):
        assert bad not in low, bad
    # No remaining attribute can make the browser load a URL.
    for attr in re.findall(r'\s(?:src|href|srcset|poster|background|action|data)\s*=\s*"([^"]*)"', page, re.I):
        assert attr.startswith(("data:image/", "#")), attr
    assert "[external resource omitted: image “tracking pixel”]" in page
    assert "[external resource omitted: frame]" in page
    assert "Owners' bulletin" in page and "승인 요청 보류 😀 메모" in page
    assert "color: red" in page, "harmless inline style survives"

    reader = client.get(f"{base(html_version)}/reader").json()
    omitted = reader["preview"]["omitted"]
    assert omitted["script"] == 1 and omitted["stylesheet"] == 1 and omitted["frame"] == 1
    assert omitted["image"] >= 2 and omitted["event handler"] >= 2 and omitted["form"] == 1
    assert reader["run"]["details"]["encoding"] == "utf-8"


def test_html_original_bytes_kept(html_version):
    assert html_version.blob.path.read_bytes() == fixtures.hostile_html()


def test_html_blocks_in_order_with_stable_keys(html_version, client):
    reader = client.get(f"{base(html_version)}/reader").json()
    blocks = reader["blocks"]
    texts = [b["text"] for b in blocks]
    assert texts[:4] == [
        "Owners' bulletin",
        "The council met on May 3, 2024 to discuss the balcony membrane.",
        "Styled paragraph text.",
        "Decisions",
    ]
    types = {b["text"]: b["type"] for b in blocks}
    assert types["Owners' bulletin"] == "heading"
    assert types["Refer the complaint to the envelope consultant."] == "list_item"
    assert types["Membrane"] == "table_cell"
    assert "Hidden paragraph text." not in texts
    assert not any("fetch(" in t or "secret" in t for t in texts), "script and form values are not text"
    li = next(b for b in blocks if b["text"].startswith("Refer"))
    assert li["key"] == "/html/body/ul/li[1]" and li["heading_path"] == ["Owners' bulletin", "Decisions"]
    # Same bytes, same pipeline -> same keys.
    run2 = jobs.retry(ExtractionRun.objects.filter(version=html_version).first())
    jobs.run_extraction(run2.id)
    again = client.get(f"{base(html_version)}/reader").json()
    assert again["run"]["generation"] == 2
    assert [b["key"] for b in again["blocks"]] == [b["key"] for b in blocks]


HANGUL_ITEM = "승인 요청 보류 😀 메모"


def test_section_anchor_hangul_and_emoji_utf16_conversion(html_version, client):
    block = SourceBlock.objects.get(run__version=html_version, text=HANGUL_ITEM)
    # Select "메모" (after the emoji). Code points vs UTF-16 differ by one here.
    cp_start = HANGUL_ITEM.index("메모")
    u16_start = len(HANGUL_ITEM[:cp_start].encode("utf-16-le")) // 2
    assert u16_start == cp_start + 1
    resp = anchor(client, html_version, block=block.block_key, start=u16_start, end=u16_start + 2, units="utf16")
    assert resp.status_code == 201, resp.content
    body = resp.json()
    assert body["quote"] == "메모"
    assert body["segments"][0]["start"] == cp_start, "stored offsets are code points"
    assert body["segments"][0]["block_key"] == block.block_key
    assert body["page_start"] is None and body["locator"]["kind"] == "section"
    assert body["locator"]["heading_path"] == ["Owners' bulletin", "Decisions"]
    assert body["prefix"].endswith("😀 ")
    assert Anchor.objects.get(id=body["id"]).quote_sha256 == hashlib.sha256("메모".encode()).hexdigest()

    # The emoji itself: 2 UTF-16 units, 1 code point.
    e16 = len(HANGUL_ITEM[:HANGUL_ITEM.index("😀")].encode("utf-16-le")) // 2
    emoji = anchor(client, html_version, block=block.block_key, start=e16, end=e16 + 2, units="utf16").json()
    assert emoji["quote"] == "😀"
    # A boundary inside the surrogate pair is refused, not rounded.
    split = anchor(client, html_version, block=block.block_key, start=e16 + 1, end=e16 + 2, units="utf16")
    assert split.status_code == 400 and "surrogate" in split.json()["detail"]


def test_multi_section_anchor_and_order(html_version, client):
    blocks = list(SourceBlock.objects.filter(run__version=html_version, page__isnull=True).order_by("order"))
    a, b = blocks[1], blocks[2]
    ok = anchor(client, html_version, segments=[
        {"block": a.block_key, "start": 4, "end": len(a.text)}, {"block": b.block_key, "start": 0, "end": 6},
    ])
    assert ok.status_code == 201, ok.content
    assert ok.json()["quote"] == a.text[4:] + "\nStyled"
    backwards = anchor(client, html_version, segments=[
        {"block": b.block_key, "start": 0, "end": 3}, {"block": a.block_key, "start": 0, "end": 3},
    ])
    assert backwards.status_code == 400
    mixed = anchor(client, html_version, segments=[{"block": a.block_key, "start": 0, "end": 3},
                                                   {"page": 1, "start": 0, "end": 3}])
    assert mixed.status_code == 400
    assert anchor(client, html_version, block="/html/body/nope", start=0, end=2).status_code == 400


def test_alignment_reports_unresolved_instead_of_near_match(html_version, client):
    block = SourceBlock.objects.get(run__version=html_version, text__startswith="The council met")
    body = anchor(client, html_version, block=block.block_key, start=4, end=11).json()
    assert body["quote"] == "council" and body["alignment"]["status"] == "resolved"
    # Tamper with the stored text: a near match exists one character away, but we must not use it.
    SourceBlock.objects.filter(id=block.id).update(text="X" + block.text)
    after = client.get(f"/api/proceedings/C1/anchors/{body['id']}").json()
    assert after["alignment"]["status"] == "unresolved"
    assert after["quote"] == "council", "the stored quote is still shown"


# ------------------------------------------------------------------ Markdown


@pytest.fixture
def md_version(user):
    version = ingest(user, fixtures.hostile_markdown(), "visit notes.md")
    run = process(version)
    assert run.status == ExtractionRun.Status.READY, (run.failed_step, run.error)
    return version


def test_markdown_blocks_lines_and_heading_path(md_version, client):
    reader = client.get(f"{base(md_version)}/reader").json()
    assert reader["source"]["line_endings"] == "crlf"
    assert "\r" not in reader["source"]["text"]
    assert md_version.blob.path.read_bytes() == fixtures.hostile_markdown(), "CRLF bytes preserved"
    blocks = {b["key"]: b for b in reader["blocks"]}
    assert blocks["L1"]["type"] == "heading" and blocks["L1"]["text"] == "Site visit notes"
    para = blocks["L3"]
    assert para["text"] == "Visited the balcony on May 8, 2024 with the consultant. Water staining near the drain."
    assert (para["line_start"], para["line_end"]) == (3, 4)
    item = next(b for b in reader["blocks"] if "😀" in b["text"])
    assert item["type"] == "list_item" and item["heading_path"] == ["Site visit notes", "Follow-up"]
    assert blocks["L18.c1"]["text"] == "Drain"
    # Raw HTML is inert text, never markup; the external image contributes no text.
    raw = next(b for b in reader["blocks"] if "<script>" in b["text"])
    assert raw["type"] == "paragraph"
    assert not any("drain.jpg" in b["text"] or "photo of drain" in b["text"] for b in reader["blocks"])
    assert reader["run"]["details"]["raw_html"] == "disabled"


def test_markdown_anchor_by_block_with_lines(md_version, client):
    block = SourceBlock.objects.get(run__version=md_version, block_key="L3")
    body = anchor(client, md_version, block="L3", start=0, end=len("Visited the balcony")).json()
    assert body["quote"] == "Visited the balcony"
    assert body["locator"]["lines"] == [3, 4]
    assert body["locator_label"] == "lines 3–4 (§ Site visit notes)"
    assert body["segments"][0]["block_id"] == block.id


# ------------------------------------------------------------------ Images


@pytest.fixture
def image_version(user):
    version = ingest(user, fixtures.site_photo_png(), "site notice.png")
    run = process(version)
    assert run.status == ExtractionRun.Status.READY, (run.failed_step, run.error)
    return version


def test_image_ocr_reading_copy_and_coordinates(image_version, client):
    run = image_version.extraction_runs.get(status="ready")
    assert run.profile == "image-v1" and run.ocr_pages == [1]
    rendition = run.rendition
    assert rendition.kind == Rendition.Kind.OCR_PDF and rendition.produced_by_id == run.id
    assert rendition.options["dpi_assumed"] is True and rendition.options["dpi"] == 150
    assert "lineage" in rendition.options
    page = run.blocks.get(page=1)
    assert "widgets" in page.text.lower()
    assert abs(page.page_width / page.page_height - 1400 / 500) < 0.01, "OCR page has the image's shape"
    word = next(w for w in page.words if page.text[w[0]:w[1]].lower() == "widgets")
    assert all(0 <= v <= 1 for v in word[2:])

    start = page.text.lower().index("widgets")
    text = anchor(client, image_version, page=1, start=start, end=start + 7).json()
    assert text["quote"].lower() == "widgets" and text["origin"] == "ocr"
    assert text["locator"]["kind"] == "image" and text["segments"][0]["rects"]

    region = anchor(client, image_version, page=1, rect=[0.05, 0.1, 0.6, 0.4], description="Notice heading")
    assert region.status_code == 201, region.content
    rb = region.json()
    assert rb["locator"] == {"kind": "image", "page": 1, "page_end": 1, "copy": "original", "rendition": None}
    assert rb["locator_label"] == "image region"
    reader = client.get(f"{base(image_version)}/reader").json()
    assert reader["image"]["display_size"] == [1400, 500]


def test_image_region_allowed_even_if_ocr_failed(user, client, monkeypatch):
    from . import pdf

    def boom(*a, **k):
        raise pdf.StepFailed("ocr", "OCRmyPDF exit 2: test")

    monkeypatch.setattr(pdf, "run_ocr", boom)
    version = ingest(user, fixtures.text_image(["x"], size=(300, 200)), "blank.png")
    run = process(version)
    assert run.status == ExtractionRun.Status.FAILED and run.failed_step == "ocr"
    resp = anchor(client, version, page=1, rect=[0.1, 0.1, 0.5, 0.5], description="Stamp")
    assert resp.status_code == 201, resp.content


def test_alpha_jpeg_and_dpi_variants_prepare(tmp_path):
    from . import image

    src = tmp_path / "a.jpg"
    src.write_bytes(fixtures.text_image(["Hello"], fmt="JPEG", dpi=(300, 300), mode="L"))
    facts = image.prepare(src, tmp_path / "out.png")
    assert facts["dpi"] == 300 and not facts["dpi_assumed"]


def test_pdf_page_text_groups_slightly_skewed_margin_number_with_line():
    from . import pdf

    class _FakePage:
        width = 612.0
        height = 792.0
        cropbox = (0.0, 0.0, 612.0, 792.0)
        mediabox = (0.0, 0.0, 612.0, 792.0)
        rotation = 0

        def extract_words(self, **_kwargs):
            return [
                {"text": "1.", "x0": 72.0, "x1": 84.0, "top": 100.0, "bottom": 112.0},
                {"text": "The", "x0": 144.0, "x1": 168.0, "top": 102.5, "bottom": 114.5},
                {"text": "Plaintiff", "x0": 172.0, "x1": 220.0, "top": 104.0, "bottom": 116.0},
                {"text": "2.", "x0": 72.0, "x1": 84.0, "top": 128.0, "bottom": 140.0},
                {"text": "The", "x0": 144.0, "x1": 168.0, "top": 130.0, "bottom": 142.0},
                {"text": "Defendant", "x0": 172.0, "x1": 230.0, "top": 131.5, "bottom": 143.5},
            ]

    extracted = pdf.page_text(_FakePage(), 1, "ocr")
    assert extracted.text == "1. The Plaintiff\n2. The Defendant"
    assert len(extracted.words) == 6


# ------------------------------------------------------------------ scope and states


def test_c2_cannot_read_c1_only_preview_blocks_or_anchor(html_version, md_version, client):
    label = html_version.evidence_item.label
    created = anchor(client, html_version, block="/html/body/h1", start=0, end=6).json()
    for path in ("reader", "preview"):
        assert client.get(f"/api/proceedings/C2/evidence/{label}/versions/1/{path}").status_code == 404
    md = md_version.evidence_item.label
    assert client.get(f"/api/proceedings/C2/evidence/{md}/versions/1/reader").status_code == 404
    assert client.get(f"/api/proceedings/C2/anchors/{created['id']}").status_code == 404
    assert anchor(client, html_version, code="C2", block="/html/body/h1", start=0, end=6).status_code == 404
    # Revoking the grant hides it immediately.
    UseGrant.objects.filter(acquisition__evidence_item=html_version.evidence_item).update(status="revoked")
    assert client.get(f"/api/proceedings/C1/evidence/{label}/versions/1/preview").status_code == 404
    assert APIClient().get(f"/api/proceedings/C1/evidence/{md}/versions/1/reader").status_code == 403


def test_block_text_api_scoped(html_version, client):
    block = SourceBlock.objects.filter(run__version=html_version, page__isnull=True).first()
    ok = client.get(f"/api/proceedings/C1/blocks/{block.id}")
    assert ok.status_code == 200
    body = ok.json()
    assert body["id"] == block.id and body["text"] == block.text
    assert body["label"] == html_version.evidence_item.label and body["version"] == 1
    assert client.get(f"/api/proceedings/C2/blocks/{block.id}").status_code == 404
    assert client.get("/api/proceedings/C1/blocks/999999").status_code == 404
    UseGrant.objects.filter(acquisition__evidence_item=html_version.evidence_item).update(status="revoked")
    assert client.get(f"/api/proceedings/C1/blocks/{block.id}").status_code == 404


def test_intake_fallback_kind_accepts_unrecognised(user):
    import io
    from caseorg_core.documents.detect import UnsupportedFile
    from caseorg_core.documents.intake import import_file
    from caseorg_core.review.models import InboxEntry

    c1 = Proceeding.objects.get(code="C1")
    with pytest.raises(UnsupportedFile):
        import_file(user=user, stream=io.BytesIO(b"\x00\x01\x02raw-bin"), filename="data.bin",
                    proceeding=c1, request_id="fb-reject-1")
    res = import_file(user=user, stream=io.BytesIO(b"\x00\x01\x02raw-bin"), filename="data.bin",
                      proceeding=c1, request_id="fb-accept-1", fallback_kind=DocumentVersion.Kind.OTHER)
    assert res.version.kind == DocumentVersion.Kind.OTHER
    assert res.version.blob.media_type == "application/octet-stream"
    assert InboxEntry.objects.filter(acquisition=res.acquisition).exists()


def test_unsupported_kind_says_so(user):
    from caseorg_core.documents.models import Blob, EvidenceItem

    blob = Blob.objects.create(sha256="f" * 64, size=1, media_type="application/octet-stream", relative_path="t/x")
    item = EvidenceItem.objects.create(label="EV-7999", title="other", created_by=user, is_synthetic=True)
    version = DocumentVersion.objects.create(evidence_item=item, number=1, blob=blob, original_name="x.bin",
                                             kind=DocumentVersion.Kind.OTHER, created_by=user)
    run = jobs.queue_extraction(version)
    assert run.status == ExtractionRun.Status.UNSUPPORTED
    assert "cannot be read" in run.error


def test_section_payloads_never_contain_outbound_urls_except_as_text(html_version, client):
    preview = client.get(f"{base(html_version)}/preview").content.decode()
    # URLs may appear only inside a title tooltip ("Link target omitted: ...").
    for m in OUTBOUND.finditer(preview):
        before = preview[max(0, m.start() - 40): m.start()]
        assert "Link target omitted" in before, preview[m.start() - 60: m.end() + 20]


# ------------------------------------------------------------------ email through the generic queue


def test_eml_through_generic_queue_gets_ready_blocks(user):
    from caseorg_core.correspondence import fixtures as mail_fixtures

    version = ingest(user, mail_fixtures.email_a(), "message.eml")
    assert version.kind == DocumentVersion.Kind.EMAIL
    dispatch = version.extraction_runs.get()
    assert dispatch.status == ExtractionRun.Status.PENDING and dispatch.profile == "email-dispatch"
    assert jobs.run_extraction(dispatch.id) == ExtractionRun.Status.READY
    ready = version.extraction_runs.filter(status=ExtractionRun.Status.READY).order_by("-generation").first()
    assert ready.generation > dispatch.generation and ready.profile == "email-v1"
    assert ready.blocks.filter(page__isnull=True).exists() and all(
        b.search_text for b in ready.blocks.filter(page__isnull=True) if b.text.strip()
    )
    # Running the dispatcher again is harmless: no second text generation.
    again = jobs.retry(dispatch)
    jobs.run_extraction(again.id)
    assert version.extraction_runs.filter(profile="email-v1").count() == 1


# ------------------------------------------------------------------ mixed digital/scanned, rotated/cropped, eng+kor OCR


def test_mixed_digital_scanned_korean_english_rotated_cropped_pdf(user, client, tmp_path):
    """Mixed PDF fixture: digital page + scanned eng/kor page + rotated/cropped page + search."""
    import pikepdf
    from fpdf import FPDF
    from PIL import Image, ImageDraw, ImageFont

    # Page 1: digital English text.
    p1 = tmp_path / "p1.pdf"
    doc = FPDF()
    doc.add_page()
    doc.set_font("Helvetica", size=14)
    doc.multi_cell(0, 10, "Digital schedule of fees and invoice summary for Northgate renovation.")
    doc.output(str(p1))

    # Page 2: scanned raster image with English + Korean (Hangul) text.
    img = Image.new("RGB", (1400, 600), "white")
    draw = ImageDraw.Draw(img)
    ko_font = ImageFont.truetype(str(font_path("NotoSansCJKkr-Bold")), 64)
    draw.text((80, 100), "CONTRACT SCHEDULE", fill="black", font=ko_font)
    draw.text((80, 260), "계약서 검토 확인", fill="black", font=ko_font)
    img_path = tmp_path / "scan.png"
    img.save(img_path, dpi=(300, 300))

    p2 = tmp_path / "p2.pdf"
    doc2 = FPDF()
    doc2.add_page()
    doc2.image(str(img_path), x=10, y=20, w=190)
    doc2.output(str(p2))

    # Page 3: digital page rotated 90 degrees and cropped.
    p3 = tmp_path / "p3.pdf"
    doc3 = FPDF()
    doc3.add_page()
    doc3.set_font("Helvetica", size=14)
    doc3.multi_cell(0, 10, "Rotated cropped addendum page with waterproofing inspection note.")
    doc3.output(str(p3))

    merged = tmp_path / "mixed.pdf"
    with pikepdf.Pdf.new() as out:
        for src in (p1, p2, p3):
            with pikepdf.Pdf.open(src) as part:
                out.pages.append(part.pages[0])
        out.pages[2].Rotate = 90
        out.pages[2].CropBox = [20, 20, 560, 780]
        out.save(merged)

    version = ingest(user, merged.read_bytes(), "mixed-eng-kor-rot.pdf")
    run = process(version)
    assert run.status == ExtractionRun.Status.READY, run.error
    assert run.rendition is not None and run.rendition.kind == Rendition.Kind.OCR_PDF

    blocks = {b.page: b for b in run.blocks.filter(page__isnull=False)}
    assert set(blocks) == {1, 2, 3}
    assert blocks[1].origin == SourceBlock.Origin.EMBEDDED
    assert "northgate" in blocks[1].search_text
    assert blocks[2].origin == SourceBlock.Origin.OCR
    assert "contract" in blocks[2].search_text
    assert "계약" in blocks[2].search_text
    assert blocks[3].rotation == 90 or blocks[3].width > blocks[3].height
    assert blocks[3].geometry.get("cropbox") != blocks[3].geometry.get("mediabox")
    assert "waterproofing" in blocks[3].search_text

    # Search finds English, Korean, and a partial/OCR-typo query via the API.
    label = version.evidence_item.label
    for q in ("Northgate", "계약", "waterproof"):
        resp = client.get(f"/api/proceedings/C1/search?q={q}&kinds=evidence_passage")
        assert resp.status_code == 200
        hits = resp.json()["results"]
        assert any(h.get("label") == label for h in hits), f"missing hit for {q!r}: {hits}"


def test_new_word_reading_searches_only_visible_phrases(user, client):
    from docx import Document
    from docx.enum.style import WD_STYLE_TYPE

    document = Document()
    style = document.styles.add_style("Excluded from reading", WD_STYLE_TYPE.CHARACTER)
    style.font.hidden = True
    p = document.add_paragraph("Delivery receipt. ")
    p.add_run("Invisibleparcel", style=style)
    p.add_run("Visiblecrate", style=style).font.hidden = False
    out = io.BytesIO()
    document.save(out)
    original = out.getvalue()
    version = ingest(user, original, "receipt.docx")
    run = process(version)
    assert run.status == "ready" and run.profile == docx.PIPELINE
    assert run.details["tracked_changes"]["hidden_runs"] == 1
    assert run.blocks.get(block_key="p1").text == "Delivery receipt. Visiblecrate"
    for term, visible in (("Invisibleparcel", False), ("Visiblecrate", True)):
        response = client.get("/api/proceedings/C1/search", {"q": term, "mode": "literal"})
        assert response.status_code == 200
        assert any(row["kind"] == "evidence_passage" for row in response.json()["results"]) == visible
    assert version.blob.path.read_bytes() == original
