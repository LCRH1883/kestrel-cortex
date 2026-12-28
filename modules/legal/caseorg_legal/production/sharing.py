"""Live redaction checks for exports of document versions."""

from caseorg_core.extraction.pdf_sharing import UnsafePdf, UncertainPdf, check_pdf, copy_visible_content

from . import services


def prepare_version(user, proceeding, version, data: bytes, *, is_pdf: bool, exact_version: bool,
                    ocr_rendition: bool = False, can_rebuild: bool = True) -> bytes:
    from .redaction import source_allows_sharing

    if not source_allows_sharing(user, proceeding, version):
        raise UnsafePdf("The redacted copy's source is no longer approved for sharing.")
    confirmed = services.redaction_confirmed(version)
    if (version.requires_parent_access or services.needs_redaction(proceeding, version.evidence_item)) and not confirmed:
        raise UnsafePdf("This item needs a confirmed redacted version.")
    if confirmed and (not is_pdf or not exact_version):
        raise UnsafePdf("Use the exact confirmed redacted PDF version.")
    if not is_pdf:
        return data
    return prepare_pdf_copy(data, prepared_at=version.created_at, ocr_rendition=ocr_rendition,
                            flatten=confirmed, generated=confirmed and version.requires_parent_access,
                            can_rebuild=can_rebuild)


def prepare_pdf_copy(data: bytes, *, prepared_at, ocr_rendition: bool = False, flatten: bool = False,
                     generated: bool = False, can_rebuild: bool = True) -> bytes:
    """Produce a checked, shareable PDF from evidence or a frozen analysis attachment."""
    check_pdf(data, allow_ocr=ocr_rendition)
    try:
        if generated:
            return copy_visible_content(data, raster_only=True)
        if not can_rebuild:
            raise UncertainPdf("The original PDF cannot be qualified for byte-for-byte sharing.")
        if not flatten and not ocr_rendition:
            return copy_visible_content(data)
    except UncertainPdf as exc:
        if not can_rebuild:
            raise UnsafePdf(f"{exc} Choose a PDF copy in a new edition.") from exc

    from .redaction import rasterize_pdf

    try:
        rebuilt = rasterize_pdf(data, rendered_from=prepared_at)
        check_pdf(rebuilt, raster_only=True)
        return rebuilt
    except services.ProductionError:
        raise UnsafePdf("The PDF could not be rebuilt for sharing.") from None
