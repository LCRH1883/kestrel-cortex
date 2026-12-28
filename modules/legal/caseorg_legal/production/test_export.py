"""Production exports: the shared folder (layout, stamps, originals, verify_pack, determinism, policy recheck) and
the private log. Planted-term leak tests are in test_leaks.py. Synthetic data only."""

import io
import subprocess
import sys
import zipfile

import pdfplumber
import pytest
from django.utils import timezone

from caseorg_core.audit.models import AuditEvent
from caseorg_core.documents.models import DocumentVersion, UseGrant
from caseorg_core.extraction.models import ExtractionRun, Rendition
from caseorg_core.review.models import PrivilegeAssessment
from caseorg_legal.binders.export import STAMP_PRIVATE

from . import export, services
from .models import Format
from .stamp import StampError, stamp_pdf

pytestmark = pytest.mark.django_db


def _frozen(world, *entries, title="First production"):
    """entries: versions, or (version, format) pairs."""
    production = services.create_production(world.case, title=title, recipient="Defendant's counsel",
                                            user=world.user)
    edition = production.editions.get()
    for e in entries:
        version, fmt = e if isinstance(e, tuple) else (e, None)
        services.add_entry(edition, version, format=fmt)
    return services.freeze(edition, world.user)


def _members(content: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(content)) as zf:
        return {n: zf.read(n) for n in zf.namelist()}


def _pdf_pages(data: bytes) -> list[str]:
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        return [p.extract_text() or "" for p in pdf.pages]


def test_the_folder_holds_numbered_files_index_and_manifest_only(world, tmp_path):
    a, va = world.item()
    b, vb = world.item(kind=DocumentVersion.Kind.XLSX)
    a.document_date = timezone.now().date().replace(year=2024, month=3, day=5)
    a.save(update_fields=["document_date"])
    edition = _frozen(world, va, (vb, Format.NATIVE))
    result = export.build_folder(edition, world.user)
    files = _members(result.content)
    assert set(files) == {"documents/P-0001.pdf", "documents/P-0002.bin", "index.csv", "index.pdf",
                          "production.json", "manifest.json", "verify_pack.py"}
    # The original keeps its bytes; the PDF copy is stamped on every page.
    assert files["documents/P-0002.bin"] == vb.blob.path.read_bytes()
    assert files["documents/P-0001.pdf"] != va.blob.path.read_bytes()
    assert all("P-0001" in text for text in _pdf_pages(files["documents/P-0001.pdf"]))
    index = files["index.csv"].decode()
    assert index.splitlines()[0] == ",".join(export.INDEX_COLUMNS)
    assert "P-0001,documents/P-0001.pdf,PDF copy,1,2024-03-05," in index
    assert "P-0002,documents/P-0002.bin,Original file" in index
    for label in (a.label, b.label, a.title):
        assert label not in index and label not in files["production.json"].decode()
    # verify_pack.py passes on the unpacked folder, and catches a changed file.
    folder = tmp_path / "unpacked"
    with zipfile.ZipFile(io.BytesIO(result.content)) as zf:
        zf.extractall(folder)
    ok = subprocess.run([sys.executable, str(folder / "verify_pack.py")], capture_output=True, text=True)
    assert ok.returncode == 0, ok.stderr
    (folder / "documents" / "P-0002.bin").write_bytes(b"changed")
    bad = subprocess.run([sys.executable, str(folder / "verify_pack.py")], capture_output=True, text=True)
    assert bad.returncode == 1 and "P-0002.bin" in bad.stderr
    event = AuditEvent.objects.get(action=export.AUDIT_FOLDER_EXPORTED)
    assert event.detail["manifest_sha256"] == result.manifest_sha256


def test_the_folder_is_the_same_bytes_every_time(world):
    (_, va), (_, vb) = world.item(), world.item(kind=DocumentVersion.Kind.CSV)
    edition = _frozen(world, va, (vb, Format.NATIVE))
    assert export.build_folder(edition, world.user).content == export.build_folder(edition, world.user).content


def test_the_pdf_copy_is_the_one_recorded_at_freeze_not_a_newer_one(world):
    item, v = world.item(kind=DocumentVersion.Kind.DOCX)
    first = Rendition.objects.create(source_version=v, blob=world.blob("fixed copy one"),
                                     kind=Rendition.Kind.FIXED_PDF, pipeline_version="synthetic")
    edition = _frozen(world, v)
    assert edition.manifest["entries"][0]["file_sha256"] == first.blob.sha256
    Rendition.objects.create(source_version=v, blob=world.blob("fixed copy two"), kind=Rendition.Kind.FIXED_PDF,
                             pipeline_version="synthetic")
    result = export.build_folder(edition, world.user)
    assert result.documents["documents/P-0001.pdf"]["source_sha256"] == first.blob.sha256


def test_withdrawn_numbers_are_listed_without_their_labels(world):
    (a, va), (_, vb) = world.item(), world.item()
    first = _frozen(world, va, vb)
    second = services.new_edition(first.production, copy_from=first)
    services.remove_entry(second, second.entries.get(item=a))
    second = services.freeze(second, world.user)
    files = _members(export.build_folder(second, world.user).content)
    assert set(n for n in files if n.startswith("documents/")) == {"documents/P-0002.pdf"}
    assert b'"withdrawn": [\n    {\n      "production_number": "P-0001"' in files["production.json"]
    assert a.label.encode() not in files["production.json"]


def test_a_draft_edition_cannot_be_exported(world):
    _, v = world.item()
    production = services.create_production(world.case, title="Draft", user=world.user)
    services.add_entry(production.editions.get(), v)
    with pytest.raises(export.ExportError, match="Only a frozen edition"):
        export.build_folder(production.editions.get(), world.user)
    with pytest.raises(export.ExportError, match="Only a frozen edition"):
        export.build_private_log(production.editions.get(), world.user)


def test_an_item_marked_privileged_after_the_freeze_is_refused_at_export(world):
    (a, va), (_, vb) = world.item(), world.item()
    edition = _frozen(world, va, vb)
    PrivilegeAssessment.objects.create(item=a, proceeding=world.case, state=PrivilegeAssessment.State.ASSERTED,
                                       reviewer=world.user, reviewed_at=timezone.now())
    with pytest.raises(export.PolicyBlocked) as exc:
        export.build_folder(edition, world.user)
    assert [b["production_number"] for b in exc.value.blocked] == ["P-0001"]
    assert "can no longer be shared" in str(exc.value) and "Make a new edition" in str(exc.value)
    assert not AuditEvent.objects.filter(action=export.AUDIT_FOLDER_EXPORTED).exists()


def test_a_damaged_stored_file_is_refused(world):
    _, v = world.item()
    edition = _frozen(world, (v, Format.NATIVE))
    v.blob.path.chmod(0o644)
    v.blob.path.write_bytes(b"tampered")
    with pytest.raises(export.ExportError, match="damaged"):
        export.build_folder(edition, world.user)


def test_the_private_log_maps_labels_to_numbers_with_reasons_and_is_stamped_private(world):
    (a, va), (b, vb), (c, vc) = world.item(title="Letter of 5 March"), world.item(), world.item(ocr_pages=[1])
    UseGrant.objects.filter(acquisition__evidence_item=a).update(basis="Consent of the author")
    first = _frozen(world, va, vb)
    second = services.new_edition(first.production, copy_from=first)
    services.remove_entry(second, second.entries.get(item=b))
    services.add_entry(second, vc)
    second = services.freeze(second, world.user)
    result = export.build_private_log(second, world.user)
    assert result.filename.startswith("PRIVATE-")
    files = _members(result.content)
    assert set(files) == {"private-log.csv", "private-log.pdf", "edition-manifest.json", "manifest.json",
                          "verify_pack.py"}
    log = files["private-log.csv"].decode()
    assert log.splitlines()[0] == STAMP_PRIVATE
    assert f"P-0001,{a.label},1,Letter of 5 March,PDF copy,1,Approved for sharing in this case by producer" in log
    assert "Consent of the author" in log
    assert f"P-0003,{c.label}" in log and "read from a scan (OCR)" in log
    assert f"P-0002,{b.label},1,,,,Withdrawn in this edition (produced in edition 1)." in log
    pages = _pdf_pages(files["private-log.pdf"])
    assert pages and all(STAMP_PRIVATE in p for p in pages)
    assert second.manifest_sha256.encode() in files["edition-manifest.json"]
    assert AuditEvent.objects.filter(action=export.AUDIT_PRIVATE_LOG_EXPORTED).count() == 1


# --------------------------------------------------------------- stamp


def test_every_page_gets_its_number_and_page(world):
    from caseorg_core.documents import fixtures

    data = fixtures.text_pdf([["one"], ["two"], ["three"]])
    stamped, pages = stamp_pdf(data, "P-0007")
    assert pages == 3
    texts = _pdf_pages(stamped)
    assert [("P-0007 · page %d of 3" % n) in t for n, t in enumerate(texts, start=1)] == [True, True, True]
    assert "two" in texts[1]
    assert stamp_pdf(data, "P-0007")[0] == stamped
    with pytest.raises(StampError):
        stamp_pdf(b"not a pdf", "P-0001")


# --------------------------------------------------------------- API and the PDF wait


def test_api_downloads_both_exports(world, client):
    _, v = world.item()
    edition = _frozen(world, v)
    base = f"/api/proceedings/{world.case.code}/production-editions/{edition.id}"
    res = client.post(base + "/export/folder")
    assert res.status_code == 200 and res["Content-Type"] == "application/zip"
    assert 'filename="production-PRD1-First-production-ed1.zip"' in res["Content-Disposition"]
    assert "documents/P-0001.pdf" in _members(res.content)
    res = client.post(base + "/export/private-log")
    assert res.status_code == 200 and "PRIVATE-production-log" in res["Content-Disposition"]
    other = f"/api/proceedings/{world.other.code}/production-editions/{edition.id}/export/folder"
    assert client.post(other).status_code == 404


def test_api_refuses_a_draft_and_a_policy_block_in_plain_words(world, client):
    a, v = world.item()
    production = services.create_production(world.case, title="P", user=world.user)
    draft = production.editions.get()
    services.add_entry(draft, v)
    res = client.post(f"/api/proceedings/{world.case.code}/production-editions/{draft.id}/export/folder")
    assert res.status_code == 400 and "Only a frozen edition" in res.json()["detail"]
    frozen = services.freeze(draft, world.user)
    PrivilegeAssessment.objects.create(item=a, proceeding=world.case, state=PrivilegeAssessment.State.ASSERTED,
                                       reviewer=world.user, reviewed_at=timezone.now())
    res = client.post(f"/api/proceedings/{world.case.code}/production-editions/{frozen.id}/export/folder")
    assert res.status_code == 403 and res.json()["blocked"][0]["production_number"] == "P-0001"


def test_freeze_refuses_a_missing_pdf_and_make_pdf_asks_for_one(world, client, django_capture_on_commit_callbacks,
                                                                 monkeypatch):
    from caseorg_core.extraction import jobs

    queued = []
    monkeypatch.setattr(jobs, "_enqueue", queued.append)
    _, v = world.item(kind=DocumentVersion.Kind.DOCX)
    production = services.create_production(world.case, title="P", user=world.user)
    edition = production.editions.get()
    entry = services.add_entry(edition, v)
    with pytest.raises(services.PreflightFailed, match="no PDF copy yet"):
        services.freeze(edition, world.user)
    url = f"/api/proceedings/{world.case.code}/production-editions/{edition.id}/entries/{entry.id}/make-pdf"
    with django_capture_on_commit_callbacks(execute=True):
        res = client.post(url)
    assert res.status_code == 202 and res.json()["status"] == ExtractionRun.Status.PENDING
    assert queued == [res.json()["run"]]
    # Asking again while it is being made does not queue a second one.
    assert client.post(url).json()["run"] == res.json()["run"] and len(queued) == 1
    Rendition.objects.create(source_version=v, blob=world.blob("fixed"), kind=Rendition.Kind.FIXED_PDF,
                             pipeline_version="synthetic")
    assert client.post(url).status_code == 400  # already has one
    ExtractionRun.objects.filter(version=v).update(status=ExtractionRun.Status.READY)
    frozen = services.freeze(edition, world.user)
    assert frozen.manifest["entries"][0]["file_sha256"] is not None
    assert client.post(url).status_code == 409  # frozen


@pytest.mark.parametrize("format", [Format.PDF, Format.NATIVE])
def test_export_refuses_a_pdf_with_a_comment(world, monkeypatch, format):
    from fpdf import FPDF

    doc = FPDF()
    doc.add_page()
    doc.text_annotation(10, 10, "Synthetic comment")
    original_blob = world.blob
    monkeypatch.setattr(world, "blob",
                        lambda text, media, data: original_blob(text, media, bytes(doc.output())))
    _, version = world.item()
    edition = _frozen(world, (version, format))

    with pytest.raises(export.ExportError, match="comments"):
        export.build_folder(edition, world.user)


def test_export_flattens_overpainted_text_and_refuses_the_native_pdf(world, monkeypatch):
    from fpdf import FPDF

    secret = "SYNTHETIC_OVERPAINTED_TEXT"
    doc = FPDF()
    doc.add_page()
    doc.set_font("Helvetica", size=12)
    doc.text(10, 20, secret)
    doc.set_fill_color(0)
    doc.rect(8, 12, 100, 12, style="F")
    source = bytes(doc.output())
    assert secret in _pdf_pages(source)[0]
    original_blob = world.blob
    monkeypatch.setattr(world, "blob", lambda text, media, data: original_blob(text, media, source))
    _, version = world.item()
    edition = _frozen(world, version)

    result = export.build_folder(edition, world.user)
    assert result.content == export.build_folder(edition, world.user).content
    files = _members(result.content)
    produced = next(data for name, data in files.items() if name.startswith("documents/"))
    assert secret not in _pdf_pages(produced)[0]

    native = _frozen(world, (version, Format.NATIVE))
    with pytest.raises(export.ExportError, match="Choose a PDF copy"):
        export.build_folder(native, world.user)
