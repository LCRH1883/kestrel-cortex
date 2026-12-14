"""Optional tools missing (through the tool finder): imports still succeed, the run says what is not installed,
and a retry after installing it works. Synthetic files only."""

import pytest

from caseorg_core.documents import fixtures as doc_fixtures
from caseorg_core.platform import tools

from . import fixtures, jobs
from .models import ExtractionRun
from .tests import ingest, process, user  # noqa: F401  (fixture)


@pytest.fixture
def missing(monkeypatch):
    """Make tools look uninstalled the way a user's computer would: the finder's search finds nothing for them."""
    hidden: set[str] = set()
    search = tools._search

    def fake_search(tool):
        return tools.Found(tool.key, None, "missing") if tool.key in hidden else search(tool)

    monkeypatch.setattr(tools, "_search", fake_search)

    def hide(*keys):
        hidden.update(keys)
        tools.refresh()

    hide.installed = lambda key: (hidden.discard(key), tools.refresh())
    yield hide
    tools.refresh()


def test_scanned_pdf_without_ocr_is_imported_and_marked_for_review(user, missing):
    missing("ocrmypdf")
    version = ingest(user, doc_fixtures.mixed_pdf(["Native page about the fence"], ["SCANNED NOTICE"]), "mixed.pdf")
    assert version.blob.path.exists()
    run = process(version)
    assert run.status == ExtractionRun.Status.NEEDS_REVIEW and run.failed_step == "ocr"
    assert "OCRmyPDF is not installed on this computer" in run.error


def test_ocr_needs_tesseract_and_ghostscript_too(user, missing):
    missing("gs")
    run = process(ingest(user, doc_fixtures.mixed_pdf(["Native"], ["SCANNED"]), "mixed-gs.pdf"))
    assert run.status == ExtractionRun.Status.NEEDS_REVIEW and "Ghostscript is not installed" in run.error


def test_pdf_with_text_needs_no_ocr(user, missing):
    missing("ocrmypdf", "tesseract", "gs", "soffice")
    run = process(ingest(user, doc_fixtures.text_pdf([["Invented letter about a fence line"]]), "letter.pdf"))
    assert run.status == ExtractionRun.Status.READY, run.error


def test_image_without_ocr_is_imported_and_marked_for_review(user, missing):
    missing("tesseract")
    run = process(ingest(user, fixtures.site_photo_png(), "site.png"))
    assert run.status == ExtractionRun.Status.NEEDS_REVIEW and run.failed_step == "ocr"
    assert "Tesseract OCR is not installed on this computer" in run.error


def test_ocr_drops_uninstalled_secondary_language_instead_of_failing(monkeypatch):
    from . import pdf

    monkeypatch.setattr(tools, "tesseract_languages", lambda: ["eng", "osd"])
    assert pdf._resolve_ocr_languages("eng+kor") == "eng"

    monkeypatch.setattr(tools, "tesseract_languages", lambda: ["osd"])
    with pytest.raises(pdf.StepFailed) as exc:
        pdf._resolve_ocr_languages("eng+kor")
    assert exc.value.step == "ocr" and exc.value.needs_review
    assert "missing language data for eng+kor" in str(exc.value)


def test_word_file_without_libreoffice_then_retry_after_install(user, missing):
    missing("soffice")
    version = ingest(user, fixtures.notice_docx(), "notice.docx")
    run = process(version)
    assert run.status == ExtractionRun.Status.NEEDS_REVIEW and run.failed_step == "render"
    assert run.error.startswith("LibreOffice is not installed on this computer.")
    missing.installed("soffice")
    if not tools.available("soffice"):
        pytest.skip("LibreOffice is needed for the retry half")
    jobs.retry(run)
    again = process(version)
    assert again.status == ExtractionRun.Status.READY, again.error
