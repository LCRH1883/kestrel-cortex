"""Build an image-only PDF from reviewer-selected regions of an exact PDF version."""

from __future__ import annotations

import io
import math
import uuid
from contextlib import closing

import pypdfium2 as pdfium
from django.db import transaction
from fpdf import FPDF
from fpdf.errors import FPDFException
from PIL import ImageDraw

from caseorg_core import audit
from caseorg_core.documents import intake, scope, vault
from caseorg_core.documents.models import Acquisition, DocumentVersion, EvidenceItem, UseGrant
from caseorg_core.extraction.jobs import queue_extraction
from caseorg_core.extraction.pdf_sharing import PDFIUM_LOCK, UnsafePdf, check_pdf
from caseorg_core.review import grants, policy

from .services import ProductionError

MAX_PAGES = 100
MAX_PIXELS = 150_000_000
MAX_DIMENSION = 2500
AUDIT_REDACTED_COPY = "production.redacted_copy_created"
AUDIT_REDACTION_SHARING = "production.redacted_sharing_authorized"


def checked_pdf(actor, proceeding, version):
    if not scope.all_visible_versions(proceeding).filter(pk=version.pk).exists():
        raise ProductionError("This evidence version is unavailable in this case.")
    if not policy.decide(actor, proceeding, version=version, destination=policy.UI).allowed:
        raise ProductionError("This evidence version is unavailable in this case.")
    if version.kind != DocumentVersion.Kind.PDF:
        raise ProductionError("Choose a PDF evidence version to redact.")
    return version.blob.path


def _render(page):
    width, height = page.get_size()
    if not all(math.isfinite(n) and n > 0 for n in (width, height)):
        raise ProductionError("This PDF has an invalid page size.")
    scale = min(3, MAX_DIMENSION / max(width, height))
    with closing(page.render(scale=scale, draw_annots=False)) as bitmap:
        return bitmap.to_pil().convert("RGB"), width, height


def preview(actor, proceeding, version, page):
    source = checked_pdf(actor, proceeding, version)
    try:
        with PDFIUM_LOCK, pdfium.PdfDocument(source) as document:
            if not 1 <= page <= len(document):
                raise ProductionError("Choose a page in this PDF version.")
            with closing(document[page - 1]) as original:
                image, _, _ = _render(original)
            png = io.BytesIO()
            image.save(png, format="PNG")
            return png.getvalue(), len(document)
    except (pdfium.PdfiumError, OSError) as exc:
        raise ProductionError("This PDF could not be opened or rendered.") from exc


def _mask(image, rectangles):
    draw = ImageDraw.Draw(image)
    for row in rectangles:
        x, y, width, height = (row[name] for name in ("x", "y", "width", "height"))
        # Round outward and include one more pixel to cover a fractional boundary.
        box = (math.floor(x * image.width), math.floor(y * image.height),
               math.ceil((x + width) * image.width), math.ceil((y + height) * image.height))
        draw.rectangle(box, fill="black")


def _validate_output(data, page_count):
    # Reopen the exact bytes that will enter the vault and check the text layer.
    check_pdf(data, raster_only=True)
    with pdfium.PdfDocument(data) as document:
        if len(document) != page_count:
            raise ProductionError("The redacted PDF failed its page check.")
        for index in range(page_count):
            with closing(document[index]) as page, closing(page.get_textpage()) as text:
                if text.count_chars() != 0:
                    raise ProductionError("The redacted PDF still has an extractable text layer.")


def rasterize_pdf(source, rectangles=(), *, rendered_from=None):
    """Encode fresh RGB pages, optionally masking normalized page rectangles."""
    by_page = {}
    for row in rectangles:
        by_page.setdefault(row["page"], []).append(row)

    output = FPDF(unit="pt")
    if rendered_from is not None:
        output.set_creation_date(rendered_from)
    pixels = 0
    try:
        with PDFIUM_LOCK, pdfium.PdfDocument(source) as document:
            page_count = len(document)
            if not 1 <= page_count <= MAX_PAGES:
                raise ProductionError(f"Redaction supports PDFs of up to {MAX_PAGES} pages.")
            if by_page and max(by_page) > page_count:
                raise ProductionError("Each redaction must be on a page in this PDF version.")
            for index in range(page_count):
                with closing(document[index]) as page:
                    image, width, height = _render(page)
                pixels += image.width * image.height
                if pixels > MAX_PIXELS:
                    raise ProductionError("This PDF is too large to render as a redacted copy.")
                _mask(image, by_page.get(index + 1, ()))
                output.add_page(format=(width, height))
                output.image(image, x=0, y=0, w=width, h=height)
            data = bytes(output.output())
            _validate_output(data, page_count)
            return data
    except (pdfium.PdfiumError, FPDFException, UnsafePdf, OSError) as exc:
        raise ProductionError("This PDF could not be rendered or checked.") from exc


def create_copy(actor, proceeding, version, rectangles):
    data = rasterize_pdf(checked_pdf(actor, proceeding, version), rectangles, rendered_from=version.created_at)
    with transaction.atomic():
        item = EvidenceItem.objects.select_for_update().get(pk=version.evidence_item_id)
        checked_pdf(actor, proceeding, version)
        temp = vault.receive(io.BytesIO(data), proceeding=proceeding)
        blob, _ = vault.commit(temp, "application/pdf", proceeding=proceeding)
        existing = item.versions.filter(blob=blob).first()
        if existing is not None:
            if (existing.requires_parent_access and existing.parent_id == version.pk
                    and policy.decide(actor, proceeding, version=existing, destination=policy.UI).allowed):
                return existing
            raise ProductionError("These settings did not create a new redacted copy.")
        number = item.versions.order_by("-number").values_list("number", flat=True).first() + 1
        filename = f"{item.label}-v{version.number}-redacted.pdf"
        copy = DocumentVersion.objects.create(
            evidence_item=item, number=number, parent=version, blob=blob, original_name=filename,
            kind=DocumentVersion.Kind.PDF, created_by=actor, requires_parent_access=True,
        )
        acquisition = Acquisition.objects.create(
            evidence_item=item, blob=blob, original_filename=filename, method=Acquisition.Method.OTHER,
            created_by=actor, request_id=uuid.uuid4().hex,
        )
        intake.approve_here(acquisition, proceeding, actor, basis="Created a redacted copy for private review")
        queue_extraction(copy)
        audit.record(actor, AUDIT_REDACTED_COPY, target=item, proceeding=proceeding,
                     detail={"source_version": version.number, "version": copy.number,
                             "rectangles": len(rectangles), "sha256": blob.sha256})
        return copy


def source_allows_sharing(actor, proceeding, version):
    if not version.requires_parent_access:
        return True
    parent = version.parent
    return bool(
        parent and parent.evidence_item_id == version.evidence_item_id and parent.number < version.number
        and policy.decide(actor, proceeding, version=parent, destination=policy.EXPORT_SHARED).allowed
    )


@transaction.atomic
def authorize_sharing(actor, proceeding, version):
    if not version.requires_parent_access:
        raise ProductionError("Authorize sharing from this form only for a copy created with PDF redaction.")
    if not source_allows_sharing(actor, proceeding, version):
        raise ProductionError("The source version must be eligible for sharing in this case first.")
    decision = policy.decide(actor, proceeding, version=version, destination=policy.UI)
    if not decision.allowed:
        raise ProductionError("This evidence version is unavailable in this case.")
    DocumentVersion.objects.select_for_update().get(pk=version.pk)
    grant, _ = UseGrant.objects.get_or_create(
        acquisition_id=decision.acquisition_id, proceeding=proceeding, audience=UseGrant.Audience.SHAREABLE,
        purpose=UseGrant.Purpose.LITIGATION,
        defaults={"basis": "Reviewer authorized the checked redacted copy for sharing"},
    )
    if grant.status == UseGrant.Status.REVOKED:
        raise ProductionError("Sharing was withdrawn for this copy. Review the existing permission to restore it.")
    if grant.status != UseGrant.Status.APPROVED:
        grants.record_change(grant, UseGrant.Status.APPROVED, reason=grant.basis, user=actor)
        audit.record(actor, AUDIT_REDACTION_SHARING, target=version.evidence_item, proceeding=proceeding,
                     detail={"source_version": version.parent.number, "version": version.number, "grant": grant.pk})
