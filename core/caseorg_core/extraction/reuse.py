"""Reuse text already read from the same bytes.

A copy of a stored file (an evidence copy of a letter, a court-document copy of an evidence file) points at the same
blob as its source, so the source's finished text is the copy's text too. Copying it saves reading the file again
(OCR can take minutes) and lets the copy be searched, cited and split into paragraphs straight away.
"""

from __future__ import annotations

from django.db import transaction
from django.db.models import Q

from caseorg_core.documents.models import DocumentVersion

from .models import ExtractionRun, Rendition, SourceBlock

_BLOCK_FIELDS = (
    "order", "page", "printed_label", "origin", "text", "search_text", "words", "page_width", "page_height",
    "rotation", "geometry", "block_key", "block_type", "heading_path", "line_start", "line_end", "page_hint",
)


@transaction.atomic
def copy_text(source: DocumentVersion, target: DocumentVersion) -> bool:
    """Give ``target`` (same blob as ``source``) a copy of the source's newest finished text. False when there is
    none, so the caller reads the file instead."""
    from .jobs import CHAT, MAIL

    if source.blob_id != target.blob_id or source.kind in MAIL or source.kind in CHAT:
        return False  # mail and chat runs hand the file to their own import, which the copy needs too
    run = (
        source.extraction_runs.filter(status__in=[ExtractionRun.Status.READY, ExtractionRun.Status.NEEDS_REVIEW])
        .select_related("rendition")
        .order_by("-generation")
        .first()
    )
    if run is None:
        return False
    renditions = {}  # source rendition id -> its copy (the derived files point at the same stored bytes)
    for r in Rendition.objects.filter(Q(produced_by=run) | Q(id=run.rendition_id)):
        renditions[r.id] = Rendition.objects.create(
            source_version=target, blob_id=r.blob_id, kind=r.kind, pipeline_version=r.pipeline_version,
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
