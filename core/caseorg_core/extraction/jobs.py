"""Background extraction jobs (Django Q2). Handlers are idempotent.

- queue_extraction: create a new generation and enqueue it after commit.
- run_extraction: claim a PENDING run, process outside any transaction,
  then publish all blocks, derived files and READY in one transaction.
  PDF, DOCX (fixed PDF via LibreOffice), HTML, Markdown and images each have a
  module with `extract(src, sha256, work_dir, languages) -> pdf.Extracted`.
  Email and mailbox versions are handed to correspondence.services.ingest,
  which publishes its own READY text generation. Chat exports are handed to
  chats.services.parse, which does the same with one block per message.
- reconcile: re-enqueue stranded PENDING runs, recover runs whose worker
  died, and delete stale temp uploads. Scheduled every 5 minutes.
"""

import logging
import os
import tempfile
import time
from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.db import transaction
from django.db.models import Exists, Max, OuterRef, Q
from django.utils import timezone
from django_q.tasks import async_task

from caseorg_core.documents import vault
from caseorg_core.documents.models import Acquisition, DocumentVersion, FamilyLink, UseGrant
from caseorg_core.documents.volumes import VolumeOffline
from caseorg_core.platform import files, tools

from . import docx, html, image, markdown, pdf, sheets, vendor_formats, workbook_review
from .models import MAIL_DISPATCH, ExtractionRun, Rendition, SourceBlock, WorkbookReview

log = logging.getLogger(__name__)

MAX_ATTEMPTS = 3
RECONCILE_BATCH = 100
STALE_RUNNING = timedelta(seconds=settings.Q_CLUSTER["timeout"] + 120)
STRANDED_PENDING = timedelta(minutes=5)
STALE_TEMP = timedelta(hours=24)

Kind = DocumentVersion.Kind
HANDLERS = {Kind.PDF: pdf, Kind.DOCX: docx, Kind.HTML: html, Kind.MARKDOWN: markdown, Kind.IMAGE: image,
            Kind.CSV: sheets, Kind.XLSX: sheets}
OTHER_HANDLERS = {
    vendor_formats.ODS_MEDIA: vendor_formats,
    vendor_formats.ODT_MEDIA: vendor_formats,
    vendor_formats.RTF_MEDIA: vendor_formats,
}
SUPPORTED = set(HANDLERS)
MAIL = MAIL_DISPATCH
CHAT = {Kind.CHAT: "chat-dispatch"}
# The dedicated mail import calls ingest right after storing the file, with the
# user's mail options; give it a head start so the generic path only fills gaps.
MAIL_DELAY = timedelta(seconds=30)


MEDIA = {Kind.AUDIO, Kind.VIDEO}  # played in the reader; text comes from a transcript (documents.media_transcribe)
MEDIA_NOTE = "Recordings are played, not read as text. Make a transcript under the player."

# Kinds where a user can ask for OCR (PDFs get every page OCR'd; images are always OCR'd).
OCR_KINDS = {Kind.PDF, Kind.IMAGE}


def _handler_for(version: DocumentVersion):
    if version.kind in HANDLERS:
        return HANDLERS[version.kind]
    if version.kind == Kind.OTHER:
        return OTHER_HANDLERS.get(version.blob.media_type)
    return None


def _profile_for(version: DocumentVersion, handler) -> str:
    if handler is vendor_formats:
        return vendor_formats.pipeline_for(version.blob.media_type)
    if handler is not None:
        return handler.PIPELINE
    return MAIL.get(version.kind) or CHAT.get(version.kind, f"{version.kind}-unsupported")


def queue_extraction(version: DocumentVersion, force_ocr: bool = False, *, csv_options=None,
                     review_workbook=False, stored_only=False) -> ExtractionRun:
    """Create the next generation for a version. Call inside a transaction.
    `force_ocr` records the user's request on the run (details["force_ocr"])."""
    # Retain a disabled spreadsheet attachment and its real media type without dispatching a handler.
    handler = None if stored_only else _handler_for(version)
    supported = handler is not None or version.kind in MAIL or version.kind in CHAT
    with transaction.atomic():
        # Lock the version so two requests (e.g. two settings changes) can't both take max+1.
        list(DocumentVersion.objects.select_for_update().filter(pk=version.pk).values_list("pk", flat=True))
        last = version.extraction_runs.aggregate(m=Max("generation"))["m"] or 0
        run = ExtractionRun.objects.create(
            version=version,
            generation=last + 1,
            profile=_profile_for(version, handler),
            status=ExtractionRun.Status.PENDING if supported else ExtractionRun.Status.UNSUPPORTED,
            error="" if supported else "Spreadsheet imports were disabled when this attachment was stored."
            if stored_only else MEDIA_NOTE if version.kind in MEDIA else
            "This file type is stored but cannot be read or searched in the app yet",
            languages="" if version.kind in MAIL or version.kind in CHAT else "eng+kor",
            details=({"csv_options": sheets.csv_options(csv_options)} if version.kind == Kind.CSV else
                     {"workbook_review": True} if review_workbook and version.kind == Kind.XLSX else
                     {"force_ocr": True} if force_ocr and version.kind in OCR_KINDS else {}),
        )
    if version.kind in MAIL:
        transaction.on_commit(lambda: _enqueue_later(run.id))
    elif supported:
        transaction.on_commit(lambda: _enqueue(run.id))
    return run


def _enqueue(run_id: int) -> None:
    async_task("caseorg_core.extraction.jobs.run_extraction", run_id, task_name=f"extract-{run_id}-{int(time.time())}")


def _enqueue_later(run_id: int) -> None:
    from django_q.models import Schedule

    Schedule.objects.create(
        func="caseorg_core.extraction.jobs.run_extraction", args=repr(run_id), schedule_type=Schedule.ONCE, repeats=-1,
        next_run=timezone.now() + MAIL_DELAY, name=f"extract-{run_id}-{int(time.time())}",
    )


def retry(run: ExtractionRun) -> ExtractionRun:
    """User-requested retry: a fresh generation, so earlier anchors stay valid."""
    with transaction.atomic():
        options = run.details or {}
        return queue_extraction(run.version, force_ocr=options.get("force_ocr") is True,
                                csv_options=options.get("csv_options"))


def run_extraction(run_id: int) -> str:
    with transaction.atomic():
        run = (
            ExtractionRun.objects.select_for_update(skip_locked=True)
            .select_related("version__blob")
            .filter(id=run_id)
            .first()
        )
        if run is None or run.status != ExtractionRun.Status.PENDING:
            return "skipped"
        run.status = ExtractionRun.Status.RUNNING
        run.attempts += 1
        run.started_at = timezone.now()
        run.failed_step = ""
        run.error = ""
        run.save(update_fields=["status", "attempts", "started_at", "failed_step", "error"])

    if run.version.kind in MAIL:
        return _run_mail(run)
    if run.version.kind in CHAT:
        from caseorg_core.chats.services.parse import run_chat

        return run_chat(run)

    work = None
    try:
        work = Path(tempfile.mkdtemp(prefix=f"run-{run.id}-", dir=vault.tmp_dir()))
        # Refresh cached tool lookups in the long-lived worker so tools installed while running are picked up.
        tools.refresh()
        handler = _handler_for(run.version)
        if handler is None:
            raise pdf.StepFailed("unsupported", "This file type cannot be read or searched in the app yet")
        include = workbook_review.authorised_groups(run) if handler is sheets else []
        source = run.version.blob.path
        if not source.is_file():
            raise pdf.StepFailed("source_missing", "The original file is unavailable. Check the evidence drive.")
        args = (source, run.version.blob.sha256, work, run.languages or "eng+kor")
        if handler is sheets:
            result = handler.extract(*args, kind=run.version.kind, csv_options=(run.details or {}).get("csv_options"),
                                     include_hidden=include)
        elif handler is vendor_formats:
            result = handler.extract(*args, media_type=run.version.blob.media_type)
        elif handler is pdf:
            options = {"force_ocr": True} if (run.details or {}).get("force_ocr") else {}
            if getattr(settings, "CASEORG_PDF_OCR_PACK", "") or os.getenv("CASEORG_PAGE_OCR"):
                from . import pdf_review

                if pdf_review.can_keep_original(run.version):
                    options["original_review_limit"] = pdf_review.MAX_PAGES
            result = handler.extract(*args, **options)
        else:
            result = handler.extract(*args)
        if result.rendition_path:  # PDF OCR reading copy
            result.derived.insert(0, pdf.DerivedFile(
                kind=Rendition.Kind.OCR_PDF, path=result.rendition_path, media_type="application/pdf",
                options={"mode": result.details.get("ocr_mode", "redo"),
                         "languages": result.details.get("ocr_language_retry", run.languages),
                         "pages": result.ocr_pages}, display=True,
            ))
        proc = run.version.evidence_item.proceeding
        committed = []
        for derived in result.derived:
            temp = vault.receive_path(derived.path, proceeding=proc)
            blob, _ = vault.commit(temp, derived.media_type, proceeding=proc)
            committed.append((derived, blob))
        if not _publish(run, result, committed):
            return "skipped"
        if run.version.parent_id and ExtractionRun.objects.filter(id=run.id, status=ExtractionRun.Status.READY).exists():
            _carry_passages(run.version)
        return "ready"
    except VolumeOffline:
        recorded = _fail(run, "volume_offline", "Reconnect the evidence drive and retry this reading.")
        return "failed" if recorded else "skipped"
    except pdf.StepFailed as exc:
        recorded = _fail(run, exc.step, str(exc), needs_review=exc.needs_review)
        return "failed" if recorded else "skipped"
    except Exception as exc:  # noqa: BLE001 - recorded for the user, then swallowed
        log.exception("Extraction run %s failed", run.id)
        recorded = _fail(run, "unexpected", f"Unexpected error ({type(exc).__name__}); see worker log for run {run.id}")
        return "failed" if recorded else "skipped"
    finally:
        if work is not None:
            files.remove_tree(work)


def _current_attempt(run):
    # A timed-out worker can still finish after its replacement has claimed the same run.
    return ExtractionRun.objects.filter(pk=run.pk, status=ExtractionRun.Status.RUNNING,
                                        attempts=run.attempts, started_at=run.started_at)


def _publish(run: ExtractionRun, result: pdf.Extracted, committed: list) -> bool:
    with transaction.atomic():
        # Citation review and PDF reading changes serialize against publishing a new reading.
        DocumentVersion.objects.select_for_update(no_key=True).get(pk=run.version_id)
        run = _current_attempt(run).select_for_update().first()
        if run is None:
            return False
        if run.version.kind == Kind.XLSX:
            approved = workbook_review.authorised_groups(run)
            if result.details.get("included_hidden", []) != approved:
                raise pdf.StepFailed("workbook_review", "Review the workbook settings again.")
            if run.details.get("workbook_review"):
                WorkbookReview.objects.filter(run=run).delete()
        display = None
        for derived, blob in committed:
            rendition = Rendition.objects.create(
                source_version=run.version,
                blob=blob,
                kind=derived.kind,
                pipeline_version=result.pipeline or run.profile,
                options=derived.options,
                tool_versions=result.tool_versions,
                produced_by=run,
            )
            if derived.display and display is None:
                display = rendition
        run.blocks.all().delete()
        blocks = [
            SourceBlock(
                run=run,
                order=p.page,
                page=p.page,
                origin=p.origin,
                text=p.text,
                search_text=pdf.normalize_for_search(p.text) if result.page_search else "",
                words=p.words,
                page_width=p.width,
                page_height=p.height,
                rotation=p.rotation,
                geometry=p.geometry,
                block_type="page",
            )
            for p in result.pages
        ]
        base = len(result.pages)
        blocks += [
            SourceBlock(
                run=run,
                order=base + i,
                page=None,
                origin=s.origin,
                text=s.text,
                search_text=pdf.normalize_for_search(s.text),
                block_key=s.key,
                geometry=s.geometry,
                block_type=s.type,
                heading_path=s.heading_path,
                line_start=s.line_start,
                line_end=s.line_end,
                page_hint=s.page_hint,
            )
            for i, s in enumerate(result.sections, start=1)
        ]
        SourceBlock.objects.bulk_create(blocks)
        run.rendition = display
        run.page_count = len(result.pages) or None
        run.ocr_pages = result.ocr_pages
        run.tool_versions = result.tool_versions
        # Keep the user's OCR request on the run alongside what the handler reports.
        forced = {"force_ocr": True} if (run.details or {}).get("force_ocr") else {}
        run.details = {**(result.details or {}), **forced}
        if result.pipeline:
            run.profile = result.pipeline
        run.finished_at = timezone.now()
        empty = [p.page for p in result.pages if not p.text.strip()]
        warning = result.details.get("warning") if isinstance(result.details, dict) else None
        # A successful selection can intentionally exclude every populated cell.
        # Publish it as current so search and the reader cannot fall back to hidden text.
        filtered_workbook = (
            run.version.kind == Kind.XLSX
            or (run.version.kind == Kind.OTHER and run.version.blob.media_type == vendor_formats.ODS_MEDIA)
        ) and any(
            run.details.get(key) for key in ("hidden_rows", "hidden_columns", "hidden_sheets")
        )
        if result.pages and empty:
            run.status = ExtractionRun.Status.NEEDS_REVIEW
            run.failed_step = "text"
            run.error = f"No text found on page(s) {', '.join(map(str, empty[:20]))}"
        elif not filtered_workbook and not result.pages and not any(s.text.strip() for s in result.sections):
            run.status = ExtractionRun.Status.NEEDS_REVIEW
            run.failed_step = "text"
            run.error = "No readable text was found in this file"
        elif warning:
            run.status = ExtractionRun.Status.NEEDS_REVIEW
            run.failed_step = "text"
            run.error = str(warning)[:300]
        else:
            run.status = ExtractionRun.Status.READY
        run.save()
        return True


# ------------------------------------------------------------------ email / mailbox


def _mail_acquisitions(version: DocumentVersion):
    """Acquisitions of these bytes that the mail family flow did not create itself."""
    family_children = FamilyLink.objects.filter(child_acquisition_id=OuterRef("pk"))
    return (
        Acquisition.objects.filter(evidence_item=version.evidence_item, blob=version.blob)
        .exclude(Exists(family_children))
        .select_related("created_by")
        .order_by("created_at", "id")
    )


def _run_mail(run: ExtractionRun) -> str:
    """Hand an email/mailbox version to the correspondence ingest (idempotent there)."""
    from caseorg_core.correspondence.models import EmailMessage
    from caseorg_core.correspondence.services import ingest

    version = run.version
    try:
        outcome = ingest.MailOutcome(filename=version.original_name, request_id=f"run-{run.id}")
        msg = None
        acquisitions = list(_mail_acquisitions(version))
        for acq in acquisitions:
            grant = acq.grants.filter(status=UseGrant.Status.APPROVED).select_related("proceeding").order_by("id").first()
            options = ingest.MailOptions(
                proceeding=grant.proceeding if grant else None,
                received_from=acq.received_from,
                method=acq.method,
                synthetic=version.evidence_item.is_synthetic,
            )
            if version.kind == Kind.EMAIL:
                msg = ingest.process_email(user=acq.created_by, acquisition=acq, version=version, options=options,
                                           outcome=outcome)
            else:
                ingest.process_mailbox(user=acq.created_by, acquisition=acq, version=version, options=options,
                                       outcome=outcome)
    except Exception as exc:  # noqa: BLE001
        log.exception("Mail processing for run %s failed", run.id)
        _fail(run, "mail", f"Mail processing stopped ({type(exc).__name__}); see worker log for run {run.id}")
        return "failed"

    status, step, error = ExtractionRun.Status.READY, "", ""
    details = {"delegated_to": "correspondence", "acquisitions": len(acquisitions)}
    if version.kind == Kind.EMAIL:
        if msg is None:
            details["note"] = "no direct acquisition; handled by the mail family import"
        else:
            details["parse_status"] = msg.parse_status
            S = EmailMessage.ParseStatus
            if msg.parse_status == S.BLOCKED:
                status, step, error = ExtractionRun.Status.NEEDS_REVIEW, "parse", msg.parse_message
            elif msg.parse_status == S.FAILED:
                status, step, error = ExtractionRun.Status.FAILED, "parse", msg.parse_message
            elif msg.parse_status == S.UNSUPPORTED:
                status, step, error = ExtractionRun.Status.UNSUPPORTED, "parse", msg.parse_message
    else:
        details["messages"] = len(outcome.messages)
        if outcome.errors:
            status, step = ExtractionRun.Status.NEEDS_REVIEW, "mailbox"
            error = f"{len(outcome.errors)} message(s) in the archive could not be imported"
    _current_attempt(run).update(
        status=status, failed_step=step, error=(error or "")[:300], details=details, finished_at=timezone.now(),
    )
    return status


def _carry_passages(version: DocumentVersion) -> None:
    """A replaced file's text is ready: move the earlier version's passages onto it (``citations.carry``)."""
    from caseorg_core.citations import carry

    try:
        carry.forward(version)
    except Exception:  # noqa: BLE001 - the text is ready either way; passages stay where they were
        log.exception("Carrying passages onto %s failed", version)


@transaction.atomic
def _fail(run: ExtractionRun, step: str, message: str, needs_review: bool = False) -> bool:
    current = _current_attempt(run).select_for_update().first()
    if current is None:
        return False
    current.status = ExtractionRun.Status.NEEDS_REVIEW if needs_review else ExtractionRun.Status.FAILED
    current.failed_step = step
    current.error = message[:300]
    current.finished_at = timezone.now()
    if current.details.get("workbook_review"):
        WorkbookReview.objects.filter(run=current).delete()
    # Save the terminal status so consumers waiting for this reading wake after commit, even on failure.
    current.save(update_fields=["status", "failed_step", "error", "finished_at"])
    return True


def reconcile() -> dict:
    from .pdf_review import expire

    now = timezone.now()
    expire(now)
    counts = {"requeued": 0, "recovered": 0, "abandoned": 0, "temp_removed": 0}

    for run in ExtractionRun.objects.filter(
        status=ExtractionRun.Status.PENDING, queued_at__lt=now - STRANDED_PENDING
    ).order_by("queued_at", "pk")[:RECONCILE_BATCH]:
        _enqueue(run.id)  # duplicate enqueues are harmless: the handler claims once
        counts["requeued"] += 1

    for run in ExtractionRun.objects.filter(
        Q(started_at__lt=now - STALE_RUNNING) | Q(started_at__isnull=True),
        status=ExtractionRun.Status.RUNNING,
    ).order_by("started_at", "pk")[:RECONCILE_BATCH]:
        if run.attempts < MAX_ATTEMPTS:
            if _current_attempt(run).update(status=ExtractionRun.Status.PENDING):
                _enqueue(run.id)
                counts["recovered"] += 1
        elif _fail(run, "worker", f"Stopped {run.attempts} times while processing; use Retry"):
            counts["abandoned"] += 1

    cutoff = time.time() - STALE_TEMP.total_seconds()
    for entry in vault.tmp_dir().iterdir():
        if entry.name == "home":
            continue
        try:
            if entry.stat().st_mtime < cutoff:
                files.remove_tree(entry) if entry.is_dir() else files.remove(entry)
                counts["temp_removed"] += 1
        except OSError:
            pass
    return counts
