"""Processing Centre: what is being read, what failed, and trying again."""

from __future__ import annotations

from django.db.models import Exists, OuterRef
from django.shortcuts import get_object_or_404
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import scope
from caseorg_core.documents.models import UseGrant
from caseorg_core.extraction import jobs
from caseorg_core.extraction.models import ExtractionRun

from .api_common import _flag

# Processing Centre vocabulary (E3) mapped from ExtractionRun statuses.
JOB_STATUS = {
    ExtractionRun.Status.PENDING: "queued",
    ExtractionRun.Status.RUNNING: "running",
    ExtractionRun.Status.READY: "succeeded",
    ExtractionRun.Status.NEEDS_REVIEW: "partial",
    ExtractionRun.Status.FAILED: "failed",
    ExtractionRun.Status.UNSUPPORTED: "blocked",
}
JOB_STATUS_LABEL = {
    "queued": "Queued",
    "running": "Running",
    "succeeded": "Succeeded",
    "partial": "Partial",
    "failed": "Failed",
    "blocked": "Blocked",
}
RETRYABLE = {ExtractionRun.Status.FAILED, ExtractionRun.Status.NEEDS_REVIEW}


def _latest_runs(pairs: set[tuple[int, int]]) -> dict[tuple[int, int], ExtractionRun]:
    """(item_id, blob_id) -> newest run of that version."""
    if not pairs:
        return {}
    item_ids = {i for i, _ in pairs}
    out: dict[tuple[int, int], ExtractionRun] = {}
    for run in (
        ExtractionRun.objects.filter(version__evidence_item_id__in=item_ids)
        .select_related("version")
        .order_by("version_id", "-generation")
    ):
        key = (run.version.evidence_item_id, run.version.blob_id)
        if key in pairs and key not in out:
            out[key] = run
    return out


def _run_brief(run: ExtractionRun | None) -> dict | None:
    if run is None:
        return None
    status = JOB_STATUS[run.status]
    return {
        "id": run.id,
        "status": status,
        "status_label": JOB_STATUS_LABEL[status],
        "failed_step": run.failed_step,
        "error": run.error,
        "attempts": run.attempts,
        "can_retry": run.status in RETRYABLE,
    }


# ---------------------------------------------------------------- processing centre


@api_view(["GET"])
def processing_jobs(request: Request) -> Response:
    """?status=queued|running|succeeded|partial|failed|blocked (comma list) &all=1 includes older generations
    &proceeding=<code> &no_case=1 scopes jobs to one case or unassigned items."""
    runs = ExtractionRun.objects.select_related("version__evidence_item").order_by("-queued_at", "-id")
    proc = (request.query_params.get("proceeding") or "").strip()
    if proc:
        proceeding = get_object_or_404(Proceeding, code=proc)
        runs = runs.filter(version__in=scope.all_visible_versions(proceeding))
    elif _flag(request, "no_case"):
        assigned = UseGrant.objects.filter(
            status=UseGrant.Status.APPROVED,
            acquisition__evidence_item_id=OuterRef("version__evidence_item_id"),
            acquisition__blob_id=OuterRef("version__blob_id"),
        )
        runs = runs.filter(~Exists(assigned))
    if not _flag(request, "all"):
        latest = {}
        for run_id, version_id in runs.order_by("version_id", "-generation").values_list("id", "version_id"):
            latest.setdefault(version_id, run_id)
        runs = runs.filter(id__in=latest.values())
    if status := request.query_params.get("status"):
        wanted = set(status.split(","))
        runs = runs.filter(status__in=[raw for raw, mapped in JOB_STATUS.items() if mapped in wanted])
    rows = []
    for run in runs[:1000]:
        v = run.version
        status = JOB_STATUS[run.status]
        rows.append(
            {
                "id": run.id,
                "label": v.evidence_item.label,
                "title": v.evidence_item.title,
                "version": v.number,
                "original_name": v.original_name,
                "kind": v.kind,
                "generation": run.generation,
                "profile": run.profile,
                "status": status,
                "status_label": JOB_STATUS_LABEL[status],
                "raw_status": run.status,
                "failed_step": run.failed_step,
                "error": run.error,
                "attempts": run.attempts,
                "page_count": run.page_count,
                "queued_at": run.queued_at,
                "started_at": run.started_at,
                "finished_at": run.finished_at,
                "can_retry": run.status in RETRYABLE,
            }
        )
    return Response(rows)


@api_view(["POST"])
def processing_retry(request: Request, run_id: int) -> Response:
    run = get_object_or_404(ExtractionRun, pk=run_id)
    newest = run.version.extraction_runs.order_by("-generation").first()
    if newest.id != run.id:
        return Response({"detail": "A newer run exists for this version; retry that one."}, status=409)
    if run.status not in RETRYABLE:
        return Response({"detail": "Only failed or partial processing can be retried."}, status=409)
    new_run = jobs.retry(run)
    return Response({"id": new_run.id, "status": JOB_STATUS[new_run.status]}, status=202)
