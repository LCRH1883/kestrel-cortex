"""Optional PDF previews and explicit, atomic reading publication."""

from copy import deepcopy
from datetime import timedelta
from itertools import batched

from django.db import IntegrityError, transaction
from django.db.models import Max, Q
from django.http import Http404
from django.utils import timezone
from django_q.tasks import async_task

from caseorg_core import audit
from caseorg_core.audit import actions
from caseorg_core.citations.services import current_run
from caseorg_core.documents import scope
from caseorg_core.documents.models import DocumentVersion
from caseorg_core.documents.volumes import VolumeOffline
from caseorg_core.review import policy

from . import pdf, pdf_marks, pdf_review_geometry, pdf_review_runtime as runtime, pdf_scan
from .models import ExtractionRun, PdfReadingPreview, Rendition, SourceBlock
from .pdf_review_runtime import ReviewUnavailable
from .pdf_review_worker import MAX_INPUT, provenance

State = PdfReadingPreview.State
EXPIRES = timedelta(hours=24)
MAX_PAGES = 300
MAX_DRAFTS = 10
STALE_RUNNING = timedelta(minutes=20)
REVIEW_PROFILE = "pdf-review-v1"


class ReadingChanged(ReviewUnavailable):
    pass


def check_access(actor, proceeding, version, destination=policy.LOCAL_AI):
    if (not actor.is_active or version.kind != DocumentVersion.Kind.PDF
            or not scope.all_visible_versions(proceeding).filter(pk=version.pk).exists()
            or not policy.decide(actor, proceeding, version=version, destination=destination).allowed):
        raise Http404("No available PDF reading")


def parent_for(version):
    # Use a failed text-layer reading only when its geometry describes the original PDF.
    return current_run(version) or version.extraction_runs.filter(
        status=ExtractionRun.Status.NEEDS_REVIEW, rendition__isnull=True, page_count__isnull=False,
    ).order_by("-generation").first()


def can_keep_original(version):
    return (version.blob.size <= MAX_INPUT
            and not version.extraction_runs.filter(status=ExtractionRun.Status.READY).exists()
            and any(runtime.pack_for(engine) is not None for engine in ("ocr", "scan")))


def _shown_blob(run):
    if not run.rendition_id:
        return run.version.blob
    if (run.rendition.kind != Rendition.Kind.OCR_PDF or run.rendition.source_version_id != run.version_id):
        raise ReviewUnavailable("The displayed PDF copy could not be verified.")
    return run.rendition.blob


def _page(run, number):
    if not run.page_count or run.page_count > MAX_PAGES or not 1 <= number <= run.page_count:
        raise ReviewUnavailable("Choose a page in a PDF of at most 300 pages.")
    try:
        return run.blocks.get(page=number, block_type="page")
    except (SourceBlock.DoesNotExist, SourceBlock.MultipleObjectsReturned):
        raise ReviewUnavailable("This page has no complete stored reading.") from None


def _check_parent(version, run_id):
    parent = parent_for(version)
    if parent is None or parent.pk != run_id:
        raise ReadingChanged("The current reading changed. Open the latest reading and try again.")
    return parent


def _logged(actor, action, version, proceeding, **detail):
    if audit.record(actor, action, target=version, proceeding=proceeding, detail=detail) is None:
        raise ReviewUnavailable("The reading action could not be recorded.")


@transaction.atomic
def submit(actor, proceeding, version, engine, page, run_id, *, retry_id=None):
    check_access(actor, proceeding, version)
    runtime.require_pack(engine)
    DocumentVersion.objects.select_for_update().get(pk=version.pk)
    parent = _check_parent(version, run_id)
    block = _page(parent, page)
    prior = block.geometry.get("pdf_review", {})
    if engine == "layout" and (not block.words or prior.get("lines") or prior.get("page_level")):
        raise ReviewUnavailable("Layout analysis needs stored word positions. Try alternate OCR for an unreadable page.")
    cutoff = timezone.now() - EXPIRES
    existing = PdfReadingPreview.objects.select_for_update().filter(
        parent=parent, actor=actor, proceeding=proceeding, page=page, engine=engine,
    ).first()
    if retry_id is not None:
        if (existing is None or existing.pk != retry_id or existing.state != State.FAILED
                or existing.created_at <= cutoff):
            raise ReadingChanged("This failed PDF preview is no longer available to retry.")
    if existing and existing.state == State.CANCELED:
        raise ReviewUnavailable("The discarded PDF review is still stopping. Wait briefly and retry.")
    if retry_id is None and existing and existing.created_at > cutoff:
        return existing
    if existing:
        if existing.state == State.RUNNING:
            raise ReviewUnavailable("The previous PDF review is still running. Wait briefly and retry.")
        existing.delete()
    if PdfReadingPreview.objects.filter(actor=actor, proceeding=proceeding,
                                        created_at__gt=cutoff).count() >= MAX_DRAFTS:
        raise ReviewUnavailable("Discard an earlier PDF preview before requesting another.")
    preview = PdfReadingPreview.objects.create(parent=parent, actor=actor, proceeding=proceeding,
                                               engine=engine, page=page, source_hash=_shown_blob(parent).sha256)
    _logged(actor, actions.PDF_REVIEW_STARTED, version, proceeding, engine=engine, page=page, generation=parent.generation)
    transaction.on_commit(lambda: async_task("caseorg_core.extraction.pdf_review.run_preview", preview.pk,
                                             task_name=f"pdf-review-{preview.pk}"))
    return preview


def find_previews(actor, proceeding, version):
    return PdfReadingPreview.objects.filter(actor=actor, proceeding=proceeding, parent__version=version,
                                            created_at__gt=timezone.now() - EXPIRES).exclude(state=State.CANCELED)


def restorable(parent):
    if parent is None or parent.profile != REVIEW_PROFILE:
        return ExtractionRun.objects.none()
    eligible = Q(status=ExtractionRun.Status.READY)
    if baseline := parent.details.get("pdf_review_baseline"):
        eligible |= Q(generation=baseline, status=ExtractionRun.Status.NEEDS_REVIEW, rendition__isnull=True)
    return parent.version.extraction_runs.filter(eligible, generation__lt=parent.generation)


def inspect(preview):
    version = preview.parent.version
    check_access(preview.actor, preview.proceeding, version)
    parent = _check_parent(version, preview.parent_id)
    if _shown_blob(parent).sha256 != preview.source_hash:
        raise ReadingChanged("The displayed PDF copy changed.")
    return parent


def source_page(preview):
    parent = inspect(preview)
    if preview.state != State.READY:
        raise ReadingChanged("The PDF review is not ready.")
    data = runtime.read_page(_shown_blob(parent), preview.page)
    inspect(preview)
    if not find_previews(preview.actor, preview.proceeding, parent.version).filter(
        pk=preview.pk, state=State.READY,
    ).exists():
        raise Http404("This PDF review is no longer available.")
    return data


def run_preview(preview_id):
    try:
        with transaction.atomic():
            claimed = PdfReadingPreview.objects.filter(pk=preview_id, state=State.PENDING,
                                                       created_at__gt=timezone.now() - EXPIRES).update(
                state=State.RUNNING, started_at=timezone.now()
            )
    except IntegrityError as exc:
        if getattr(getattr(exc.__cause__, "diag", None), "constraint_name", None) != "single_pdf_review_worker":
            raise
        PdfReadingPreview.objects.filter(pk=preview_id, state=State.PENDING).update(
            state=State.FAILED, error="Another PDF review is running. Discard this preview and retry."
        )
        return "busy"
    if not claimed:
        return "skipped"
    try:
        return _run_claimed_preview(preview_id)
    finally:
        PdfReadingPreview.objects.filter(pk=preview_id, state=State.CANCELED).delete()


def _run_claimed_preview(preview_id):
    rows = PdfReadingPreview.objects.filter(pk=preview_id, state=State.RUNNING)
    preview = rows.select_related("parent__version__blob", "actor", "proceeding").first()
    if preview is None:
        return "skipped"
    try:
        parent = inspect(preview)
        runtime.require_pack(preview.engine)
        block = _page(parent, preview.page)
        data = runtime.read_page(_shown_blob(parent), preview.page)
        inspect(preview)
        if not rows.exists():
            return "skipped"
        output = runtime.infer(preview.engine, data)
        result = pdf_review_geometry.translate(preview.engine, block, output)
        if preview.engine == "scan":
            result.update({k: output[k] for k in ("regions", "fields", "tokens", "reader")})
            result["suggestions"] = [
                {"line": i, "word": j, "text": token["text"], "kind": token["mark"], "box": token["box"]}
                for i, row in enumerate(output["tokens"]) for j, token in enumerate(row) if token["mark"]
            ]
        if preview.engine in ("ocr", "scan"):
            result = pdf_review_geometry.retain_reviewed_lines(block, result)
        if preview.engine == "ocr" and output.get("vision_sha256"):
            result["vision_sha256"] = output["vision_sha256"]
            if output.get("note_model"):
                result["note_model"] = output["note_model"]
        with transaction.atomic():
            current = rows.select_for_update().select_related("actor", "proceeding").first()
            if current is None:
                return "skipped"
            inspect(current)
            current.result, current.state = result, State.READY
            current.save(update_fields=["result", "state"])
    except Http404:
        rows.update(state=State.FAILED, error="This PDF reading is no longer available.")
        return "unavailable"
    except (ReviewUnavailable, VolumeOffline) as exc:
        message = str(exc) if isinstance(exc, ReviewUnavailable) else "Reconnect the evidence drive and retry."
        rows.update(state=State.FAILED, error=message)
        return "failed"
    return "ready"


@transaction.atomic
def discard(preview):
    version = preview.parent.version
    check_access(preview.actor, preview.proceeding, version, destination=policy.UI)
    current = PdfReadingPreview.objects.select_for_update().filter(pk=preview.pk).first()
    if current is None or current.state == State.CANCELED:
        raise ReadingChanged("This PDF review is no longer available.")
    if current.state == State.RUNNING:
        # Keep the worker slot until the subprocess exits, but hide its result immediately.
        current.state = State.CANCELED
        current.save(update_fields=["state"])
    else:
        current.delete()
    _logged(preview.actor, actions.PDF_REVIEW_DISCARDED, version, preview.proceeding,
            engine=preview.engine, page=preview.page)


def _verify(blob):
    try:
        pdf.verify_original(blob.path, blob.sha256)
    except (OSError, VolumeOffline, pdf.StepFailed):
        raise ReviewUnavailable("The displayed PDF bytes could not be verified.") from None


def _marked_geometry(stored, text, page, before_edits):
    # Only edits to the exact stored reading preserve line indexes.
    if before_edits == text:
        geometry = pdf_scan.remap_line_edits(stored.copy(), text, page["text"], page["lines"])
    else:
        geometry = pdf_review_geometry.remap_marks(stored.copy(), text, page["text"])
    if "accepted" in page:
        merged = {}
        for kind, additions in page["accepted"].items():
            existing = geometry.get("marks", {}).get(kind, [])
            merged[kind] = pdf_marks.merge_ranges(existing + additions, page["text"])
        pdf_scan.check_mark_conflicts(page, merged)
        geometry.update(marks=merged, marks_version=pdf_marks.MARKS_VERSION)
    return geometry


def _prepare_reading(preview, corrections, transcript, marks, verified_words):
    page = deepcopy(preview.result)
    if not runtime.engine_enabled(preview.engine):
        raise ReviewUnavailable("This PDF review engine is disabled on this installation.")
    if preview.state != State.READY or (transcript is None and not page.get("promotable")):
        raise ReviewUnavailable("Review a completed preview with verified positions before promoting it.")
    before_edits = None
    if transcript is not None:
        if preview.engine != "ocr" or corrections is not None:
            raise ReviewUnavailable("Choose either a page transcript or line corrections.")
        page = pdf_review_geometry.page_reading(page, transcript)
    elif corrections is not None:
        if preview.engine not in ("ocr", "scan"):
            raise ReviewUnavailable("Corrections require an OCR preview.")
        before_edits = page["text"]
        page = pdf_review_geometry.corrected(page, corrections)
    if preview.engine == "scan":
        choices = [] if marks is None else marks
        page["accepted"] = pdf_scan.apply_marks(page, choices)
        page["selected"] = {kind: [i for i in choices if page["suggestions"][i]["kind"] == kind]
                            for kind in page["accepted"]}
        # Keep precise boxes where token alignment survives the correction.
        page["words"] = pdf_scan.word_boxes(page, verified_words)
        page["regions"] = pdf_scan.reviewed_regions(page)
    elif marks is not None or verified_words is not None:
        raise ReviewUnavailable("Choose marks and word positions on a scan preview.")
    return page, before_edits


def preview_marks(preview, *, corrections=None, transcript=None, marks=None, verified_words=None):
    """Run the publication checks for markings without creating a reading or modifying the draft."""
    parent = inspect(preview)
    block = _page(parent, preview.page)
    page, before_edits = _prepare_reading(preview, corrections, transcript, marks, verified_words)
    geometry = _marked_geometry(block.geometry, block.text, page, before_edits)
    inspect(preview)
    return {"text": page["text"], "marks": geometry.get("marks", {})}


def _publish(version, source, current, *, replacement=None, before_edits=None, details, tool_versions):
    runs = version.extraction_runs
    if runs.filter(status__in=[ExtractionRun.Status.PENDING, ExtractionRun.Status.RUNNING]).exists():
        raise ReadingChanged("Wait for the current extraction to finish before changing the reading.")
    blocks = source.blocks.order_by("order")
    if (not source.page_count or source.page_count > MAX_PAGES
            or list(blocks.values_list("page", "block_type")[:MAX_PAGES + 1])
            != [(page, "page") for page in range(1, source.page_count + 1)]):
        raise ReviewUnavailable("The reading does not contain a complete sequence of PDF pages.")
    checked = {version.blob_id: version.blob, _shown_blob(source).pk: _shown_blob(source),
               _shown_blob(current).pk: _shown_blob(current)}
    for blob in checked.values():
        _verify(blob)
    now = timezone.now()
    ocr_pages = set(source.ocr_pages)
    if replacement and replacement.engine in ("ocr", "scan"):
        ocr_pages.add(replacement.page)
    result = runs.create(
        generation=(runs.aggregate(last=Max("generation"))["last"] or 0) + 1, profile=REVIEW_PROFILE,
        status=ExtractionRun.Status.READY, rendition=source.rendition, page_count=source.page_count,
        ocr_pages=sorted(ocr_pages), languages=source.languages, tool_versions=tool_versions,
        details=details, started_at=now, finished_at=now,
    )
    fields = [field.attname for field in SourceBlock._meta.concrete_fields if field.attname not in ("id", "run_id")]
    for batch in batched(blocks.values(*fields).iterator(chunk_size=32), 32):
        fresh = []
        for values in batch:
            if replacement and values["page"] == replacement.page:
                page = replacement.result
                geometry = _marked_geometry(values["geometry"], values["text"], page, before_edits)
                values.update(text=page["text"], search_text=pdf.normalize_for_search(page["text"]), words=page["words"])
                fields_to_keep = ("lines", "regions", "page_level", "reviewed_from")
                geometry["pdf_review"] = {key: page[key] for key in fields_to_keep if key in page}
                values["geometry"] = geometry
                if replacement.engine in ("ocr", "scan"):
                    values["origin"] = SourceBlock.Origin.OCR
            fresh.append(SourceBlock(run=result, **values))
        SourceBlock.objects.bulk_create(fresh)
    return result


@transaction.atomic
def promote(preview, *, corrections=None, transcript=None, marks=None, verified_words=None):
    version_id = preview.parent.version_id
    version = DocumentVersion.objects.select_for_update().get(pk=version_id)
    current = PdfReadingPreview.objects.select_for_update().filter(pk=preview.pk).first()
    if current is None or current.created_at <= timezone.now() - EXPIRES:
        raise ReadingChanged("This PDF review is no longer available.")
    parent = inspect(current)
    current.result, before_edits = _prepare_reading(current, corrections, transcript, marks, verified_words)
    details = {**parent.details, "pdf_review": {"engine": current.engine, "page": current.page,
                                               "parent_generation": parent.generation,
                                               "display_hash": current.source_hash}}
    corrected_count = sum("reviewed_from" in line for line in current.result.get("lines", []))
    if current.result.get("page_level"):
        details["pdf_review"].update(page_level=True, edited="reviewed_from" in current.result)
    if corrected_count:
        details["pdf_review"]["corrected_lines"] = corrected_count
    if parent.status == ExtractionRun.Status.NEEDS_REVIEW:
        details["pdf_review_baseline"] = parent.generation
    versions = ({"vision_ocr": current.result["vision_sha256"]} if current.result.get("vision_sha256")
                else current.result["reader"] if current.engine == "scan" else provenance(current.engine))
    if current.result.get("note_model"):
        versions["note_model"] = current.result["note_model"]
    result = _publish(version, parent, parent, replacement=current, before_edits=before_edits, details=details,
                      tool_versions={**parent.tool_versions, **versions})
    check_access(current.actor, current.proceeding, version)
    _logged(current.actor, actions.PDF_REVIEW_PROMOTED, version, current.proceeding, engine=current.engine,
            page=current.page, generation=result.generation)
    current.delete()
    return result


@transaction.atomic
def restore(actor, proceeding, version, run_id, prior):
    version = DocumentVersion.objects.select_for_update().get(pk=version.pk)
    check_access(actor, proceeding, version, destination=policy.UI)
    current = _check_parent(version, run_id)
    source = restorable(current).filter(pk=prior).first()
    if source is None:
        raise ReadingChanged("Select an earlier generation of this PDF reading.")
    details = {**source.details, "restored_generation": source.generation}
    if baseline := current.details.get("pdf_review_baseline"):
        details["pdf_review_baseline"] = baseline
    result = _publish(version, source, current, tool_versions=source.tool_versions,
                      details=details)
    check_access(actor, proceeding, version, destination=policy.UI)
    _logged(actor, actions.PDF_REVIEW_RESTORED, version, proceeding, generation=result.generation,
            previous_generation=current.generation, restored_generation=source.generation)
    return result


def expire(now):
    PdfReadingPreview.objects.filter(state=State.CANCELED, started_at__lt=now - STALE_RUNNING).delete()
    PdfReadingPreview.objects.filter(created_at__lt=now - EXPIRES).exclude(
        state__in=[State.RUNNING, State.CANCELED],
    ).delete()
    PdfReadingPreview.objects.filter(
        Q(state=State.RUNNING, started_at__lt=now - STALE_RUNNING)
        | Q(state=State.PENDING, created_at__lt=now - STALE_RUNNING),
    ).update(
        state=State.FAILED, error="The PDF review stopped before completion. Discard it and retry."
    )
