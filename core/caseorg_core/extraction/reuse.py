"""Reuse text already read from the same bytes.

A copy of a stored file (an evidence copy of a letter, a court-document copy of an evidence file) points at the same
blob as its source, so the source's finished text is the copy's text too. Copying it saves reading the file again
(OCR can take minutes) and lets the copy be searched, cited and split into paragraphs straight away.
"""

from __future__ import annotations

from django.db import transaction
from django.db.models import Q

from caseorg_core.documents import vault
from caseorg_core.documents.models import DocumentVersion

from .models import ExtractionRun, Rendition, SourceBlock

_BLOCK_FIELDS = (
    "order", "page", "printed_label", "origin", "text", "search_text", "words", "page_width", "page_height",
    "rotation", "geometry", "block_key", "block_type", "heading_path", "line_start", "line_end", "page_hint",
)


@transaction.atomic
def copy_text(source: DocumentVersion, target: DocumentVersion, *, allow_mail: bool = False) -> bool:
    """Give ``target`` (same verified bytes as ``source``) a copy of the source's newest finished text.
    When ``target`` belongs to a different case, any derived rendition blobs are copied into the target
    case's isolated vault. Returns False when no finished text exists, so the caller reads the file instead."""
    from .jobs import CHAT, MAIL

    same_bytes = source.blob_id == target.blob_id or (
        source.blob_id is not None
        and target.blob_id is not None
        and source.blob.sha256 == target.blob.sha256
    )
    if not same_bytes or (source.kind in MAIL and not allow_mail) or source.kind in CHAT:
        return False  # mail and chat runs hand the file to their own import, which the copy needs too
    run = (
        ExtractionRun.readings().filter(version=source, status__in=[ExtractionRun.Status.READY, ExtractionRun.Status.NEEDS_REVIEW])
        .select_related("rendition")
        .order_by("-generation")
        .first()
    )
    if run is None:
        return False
    target_proc = target.evidence_item.proceeding
    if target_proc is not None and source.evidence_item.proceeding_id == target_proc.pk:
        target_proc = None  # a copy within one case shares its stored files
    renditions = {}  # source rendition id -> its copy
    for r in Rendition.objects.filter(Q(produced_by=run) | Q(id=run.rendition_id)).select_related("blob"):
        rend_blob = r.blob
        if target_proc is not None and rend_blob.proceeding_id != target_proc.pk:
            rend_blob, _ = vault.copy_blob_to_case(rend_blob, target_proc)
        renditions[r.id] = Rendition.objects.create(
            source_version=target, blob=rend_blob, kind=r.kind, pipeline_version=r.pipeline_version,
            options=r.options, tool_versions=r.tool_versions,
        )
    rendition = renditions.get(run.rendition_id)
    last = target.extraction_runs.order_by("-generation").values_list("generation", flat=True).first() or 0
    new = ExtractionRun.objects.create(
        version=target, generation=last + 1, profile=run.profile, status=run.status, rendition=rendition,
        page_count=run.page_count, ocr_pages=run.ocr_pages, languages=run.languages, tool_versions=run.tool_versions,
        details={**run.details, "copied_from_run": run.id}, started_at=run.started_at, finished_at=run.finished_at,
    )
    Rendition.objects.filter(id__in=[r.id for r in renditions.values()]).update(produced_by=new)
    SourceBlock.objects.bulk_create(
        [SourceBlock(run=new, **{f: getattr(b, f) for f in _BLOCK_FIELDS}) for b in run.blocks.all()]
    )
    return True
