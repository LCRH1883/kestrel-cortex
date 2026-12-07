"""Evidence API: import, list, detail, file bytes, extracted text and retry.

All reads resolve through documents.scope for the proceeding in the URL.
"""

import re

from django.db import transaction
from django.db.models import Prefetch
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import MultiPartParser
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding
from caseorg_core.extraction import jobs
from caseorg_core.extraction.models import ExtractionRun, Rendition

from . import scope
from .detect import UnsupportedFile
from .files import blob_response
from .intake import ImportMeta, import_file
from .models import Acquisition, DocumentVersion, EvidenceItem
from .vault import UploadTooLarge

REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
INBOX_CODES = {"", "inbox"}


class ImportForm(serializers.Serializer):
    file = serializers.FileField()
    # Blank or "inbox": the file waits in the Evidence Inbox, visible in no proceeding.
    proceeding = serializers.CharField(required=False, allow_blank=True, max_length=30)
    request_id = serializers.RegexField(REQUEST_ID_RE)
    title = serializers.CharField(required=False, allow_blank=True, max_length=300)
    method = serializers.ChoiceField(Acquisition.Method.choices, required=False)
    received_from = serializers.CharField(required=False, allow_blank=True, max_length=200)
    received_on = serializers.DateField(required=False, allow_null=True)
    conditions = serializers.CharField(required=False, allow_blank=True)
    attach_to = serializers.CharField(required=False, allow_blank=True, max_length=30)


def run_summary(run: ExtractionRun | None) -> dict | None:
    if run is None:
        return None
    return {
        "id": run.id,
        "generation": run.generation,
        "status": run.status,
        "status_label": run.get_status_display(),
        "page_count": run.page_count,
        "ocr_pages": run.ocr_pages,
        "failed_step": run.failed_step,
        "error": run.error,
        "attempts": run.attempts,
        "has_reading_copy": run.rendition_id is not None
        and run.rendition.kind in (Rendition.Kind.OCR_PDF, Rendition.Kind.FIXED_PDF),
        "reading_copy_kind": run.rendition.kind if run.rendition_id else None,
        "can_retry": run.status in {ExtractionRun.Status.FAILED, ExtractionRun.Status.NEEDS_REVIEW},
        "forced_ocr": bool((run.details or {}).get("force_ocr")),
        "finished_at": run.finished_at,
    }


def latest_run(version: DocumentVersion) -> ExtractionRun | None:
    runs = getattr(version, "prefetched_runs", None)
    if runs is not None:
        return runs[0] if runs else None
    return version.extraction_runs.order_by("-generation").first()


def version_summary(version: DocumentVersion) -> dict:
    return {
        "number": version.number,
        "kind": version.kind,
        "original_name": version.original_name,
        "size": version.blob.size,
        "sha256": version.blob.sha256,
        "created_at": version.created_at,
        "extraction": run_summary(latest_run(version)),
    }


def _versions(proceeding, item):
    return (
        scope.visible_versions(proceeding, item)
        .select_related("blob")
        .prefetch_related(
            Prefetch(
                "extraction_runs",
                queryset=ExtractionRun.objects.order_by("-generation"),
                to_attr="prefetched_runs",
            )
        )
        .order_by("number")
    )


@api_view(["POST"])
@parser_classes([MultiPartParser])
def imports(request: Request) -> Response:
    form = ImportForm(data=request.data)
    form.is_valid(raise_exception=True)
    data = form.validated_data
    code = (data.get("proceeding") or "").strip()
    proceeding = None if code.lower() in INBOX_CODES else get_object_or_404(Proceeding, code=code)
    attach_to = None
    if data.get("attach_to"):
        # Recording another copy of a known item (it may be held for another proceeding);
        # the new acquisition gets its own grant, so nothing else of the item becomes visible.
        attach_to = get_object_or_404(EvidenceItem, label=data["attach_to"])
    upload = data["file"]
    try:
        result = import_file(
            user=request.user,
            stream=upload,
            filename=upload.name,
            proceeding=proceeding,
            request_id=data["request_id"],
            attach_to=attach_to,
            meta=ImportMeta(
                title=data.get("title", ""),
                method=data.get("method") or Acquisition.Method.OTHER,
                received_from=data.get("received_from", ""),
                received_on=data.get("received_on"),
                conditions=data.get("conditions", ""),
            ),
        )
    except (UnsupportedFile, UploadTooLarge) as exc:
        return Response({"detail": str(exc)}, status=400)

    item = result.acquisition.evidence_item
    return Response(
        {
            "label": item.label,
            "title": item.title,
            "version": version_summary(result.version),
            "acquisition_id": result.acquisition.id,
            "proceeding": proceeding.code if proceeding else None,
            "inbox": proceeding is None,
            "replayed": result.replayed,
            "duplicate_of": result.duplicate_of,
            "duplicate_elsewhere": result.duplicate_elsewhere,
        },
        status=200 if result.replayed else 201,
    )


@api_view(["GET"])
def evidence_list(request: Request, code: str) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    rows = []
    for item in scope.visible_items(proceeding).order_by("label"):
        versions = list(_versions(proceeding, item))
        latest = versions[-1] if versions else None
        acquisitions = scope.visible_acquisitions(proceeding).filter(evidence_item=item)
        first_acq = acquisitions.order_by("created_at").first()
        rows.append(
            {
                "label": item.label,
                "title": item.title,
                "kind": latest.kind if latest else None,
                "version": version_summary(latest) if latest else None,
                "version_count": len(versions),
                "received_from": first_acq.received_from if first_acq else "",
                "received_on": first_acq.received_on if first_acq else None,
                "created_at": item.created_at,
                # Review badges for this proceeding only (privilege, restriction, family hold).
                "flags": scope.flags_for(proceeding, item),
            }
        )
    if wanted := request.query_params.get("flag"):
        # ?flag=any | none | <code>[,<code>]
        codes = set(wanted.split(","))
        if codes == {"any"}:
            rows = [r for r in rows if r["flags"]]
        elif codes == {"none"}:
            rows = [r for r in rows if not r["flags"]]
        else:
            rows = [r for r in rows if codes & {f["code"] for f in r["flags"]}]
    return Response(rows)


@api_view(["GET"])
def evidence_detail(request: Request, code: str, label: str) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    item = scope.item_or_404(proceeding, label)
    acquisitions = (
        scope.visible_acquisitions(proceeding).filter(evidence_item=item).prefetch_related("grants")
    )
    return Response(
        {
            "label": item.label,
            "title": item.title,
            "flags": scope.flags_for(proceeding, item),
            "versions": [version_summary(v) for v in _versions(proceeding, item)],
            "acquisitions": [
                {
                    "id": a.id,
                    "original_filename": a.original_filename,
                    "method": a.get_method_display(),
                    "received_from": a.received_from,
                    "received_on": a.received_on,
                    "conditions": a.conditions,
                    "created_at": a.created_at,
                    "grants": [
                        {
                            "purpose": g.get_purpose_display(),
                            "audience": g.get_audience_display(),
                            "status": g.status,
                            "basis": g.basis,
                        }
                        # Only grants for this proceeding: other cases' permissions stay private.
                        for g in a.grants.all()
                        if g.proceeding_id == proceeding.id
                    ],
                }
                for a in acquisitions
            ],
        }
    )


@api_view(["GET"])
def version_file(request: Request, code: str, label: str, number: int):
    """?copy=original (default) or ?copy=reading for the OCR reading copy."""
    proceeding = get_object_or_404(Proceeding, code=code)
    version = scope.version_or_404(proceeding, label, number)
    copy = request.query_params.get("copy", "original")
    download = request.query_params.get("download") == "1"
    if copy == "reading":
        run = (
            version.extraction_runs.filter(
                status=ExtractionRun.Status.READY,
                rendition__kind__in=[Rendition.Kind.OCR_PDF, Rendition.Kind.FIXED_PDF],
            )
            .select_related("rendition__blob")
            .order_by("-generation")
            .first()
        )
        if run is not None:
            suffix = "fixed PDF rendering" if run.rendition.kind == Rendition.Kind.FIXED_PDF else "OCR reading copy"
            name = version.original_name.rsplit(".", 1)[0] + f" ({suffix}).pdf"
            return blob_response(request, run.rendition.blob, name, inline=not download)
    return blob_response(request, version.blob, version.original_name, inline=not download)


@api_view(["GET"])
def version_text(request: Request, code: str, label: str, number: int) -> Response:
    """Text of the newest READY generation. ?page=N limits to one page."""
    proceeding = get_object_or_404(Proceeding, code=code)
    version = scope.version_or_404(proceeding, label, number)
    run = version.extraction_runs.filter(status=ExtractionRun.Status.READY).order_by("-generation").first()
    if run is None:
        return Response({"run": run_summary(latest_run(version)), "blocks": []})
    blocks = run.blocks.all()
    if page := request.query_params.get("page"):
        blocks = blocks.filter(page=int(page))
    return Response(
        {
            "run": run_summary(run),
            "blocks": [
                {
                    "id": b.id,
                    "page": b.page,
                    "origin": b.origin,
                    "text": b.text,
                    "words": b.words if request.query_params.get("words") == "1" else None,
                    "rotation": b.rotation,
                }
                for b in blocks
            ],
        }
    )


@api_view(["POST"])
def retry_extraction(request: Request, code: str, label: str, number: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    version = scope.version_or_404(proceeding, label, number)
    run = latest_run(version)
    if run is None or run.status not in {ExtractionRun.Status.FAILED, ExtractionRun.Status.NEEDS_REVIEW}:
        return Response({"detail": "Only failed or needs-review processing can be retried."}, status=409)
    new_run = jobs.retry(run)
    return Response(run_summary(new_run), status=202)



@api_view(["POST"])
def ocr_extraction(request: Request, code: str, label: str, number: int) -> Response:
    """Run OCR on a PDF or image as a new processing generation. For a PDF every page is OCR'd,
    replacing its text layer in a reading copy; the stored original is never changed."""
    proceeding = get_object_or_404(Proceeding, code=code)
    version = scope.version_or_404(proceeding, label, number)
    if version.kind not in jobs.OCR_KINDS:
        return Response({"detail": "OCR applies to PDFs and images."}, status=400)
    run = latest_run(version)
    if run is not None and run.status in {ExtractionRun.Status.PENDING, ExtractionRun.Status.RUNNING}:
        return Response({"detail": "This file is already being processed."}, status=409)
    with transaction.atomic():
        new_run = jobs.queue_extraction(version, force_ocr=True)
    return Response(run_summary(new_run), status=202)

# ---------------------------------------------------------------- coverage (health screen)

GAP_STATUSES = (ExtractionRun.Status.FAILED, ExtractionRun.Status.NEEDS_REVIEW, ExtractionRun.Status.UNSUPPORTED)


def _latest_runs(versions=None) -> list[ExtractionRun]:
    """Newest generation per document version (optionally only for some versions)."""
    runs = ExtractionRun.objects.order_by("version_id", "-generation").distinct("version_id")
    if versions is not None:
        runs = runs.filter(version__in=versions)
    return list(runs.select_related("version__evidence_item"))


def coverage_totals() -> dict:
    """Counts of the newest run per version, by status. Numbers only: no titles, labels or proceedings."""
    counts = {s: 0 for s in ExtractionRun.Status.values}
    for status in (
        ExtractionRun.objects.order_by("version_id", "-generation").distinct("version_id").values_list("status", flat=True)
    ):
        counts[status] += 1
    counts["no_run"] = DocumentVersion.objects.filter(extraction_runs__isnull=True).count()
    return counts


def coverage_gaps(proceeding: Proceeding) -> dict:
    """Sources in this proceeding whose text is incomplete, through documents.scope only."""
    from django.db.models import Exists, OuterRef

    visible = scope.visible_acquisitions(proceeding).filter(
        evidence_item=OuterRef("evidence_item"), blob=OuterRef("blob")
    )
    versions = DocumentVersion.objects.filter(Exists(visible))
    counts = {s: 0 for s in ExtractionRun.Status.values}
    gaps = []
    for run in _latest_runs(versions):
        counts[run.status] += 1
        if run.status in GAP_STATUSES:
            v = run.version
            gaps.append(
                {
                    "label": v.evidence_item.label,
                    "title": v.evidence_item.title,
                    "version": v.number,
                    "kind": v.kind,
                    "original_name": v.original_name,
                    "extraction": run_summary(run),
                }
            )
    gaps.sort(key=lambda g: (g["label"], g["version"]))
    return {"proceeding": proceeding.code, "counts": counts, "sources": gaps}
