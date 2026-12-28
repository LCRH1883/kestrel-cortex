"""Move originals and investigations to the Trash, restore them, or delete them permanently."""

from django.db import transaction
from django.db.models import Count, Sum
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.decorators.cache import never_cache
from rest_framework.decorators import api_view
from rest_framework.response import Response

from .api import _investigation
from .audit import record
from .documents import scope
from .erasure import OriginalErasure, citing_reports, erase_investigation, erase_original, remove_files, shares_bytes
from .local_search import after_import, source_returned
from .models import Investigation
from .original_models import Acquisition
from .report_models import ReportRevision
from .page_watch import pause
from .workspace_models import stop_pending
from .transcription_models import Transcription, stop_jobs
from .workspace_lock import may_erase


def _reports(kind, row):
    rows = citing_reports(row) if kind == "original" else ReportRevision.objects.filter(investigation=row)
    return rows.count()


def _trashed(user, kind):
    if kind == "investigation":
        return Investigation.objects.filter(owner=user, trashed_at__isnull=False)
    # Originals inside a trashed investigation come back with it, not one by one.
    return Acquisition.objects.filter(investigation__owner=user, investigation__trashed_at__isnull=True,
                                      trashed_at__isnull=False).select_related("investigation")


def _locked(user, kind, pk):
    """Lock the investigation first, as every other writer does."""
    row = get_object_or_404(_trashed(user, kind), pk=pk)
    inv = row if kind == "investigation" else row.investigation
    get_object_or_404(Investigation.objects.select_for_update(), pk=inv.pk)
    return get_object_or_404(_trashed(user, kind).select_for_update(of=("self",)), pk=pk)


def _entry(kind, row):
    entry = {"kind": kind, "id": row.pk, "title": row.title, "trashed_at": row.trashed_at,
             "reports": _reports(kind, row)}
    if kind == "original":
        entry.update(title=row.title or row.filename, filename=row.filename, size=row.size, version=row.version,
                     investigation=row.investigation.title)
    return entry


@api_view(["POST"])
@transaction.atomic
def trash_original(request, investigation_id, source_id):
    inv = _investigation(request.user, investigation_id, lock=True)
    source = scope.original(source_id, inv, request.user, lock=True)
    source.trashed_at = timezone.now()
    source.save(update_fields=["trashed_at"])
    pause(source)
    stop_pending(acquisition=source)
    stop_jobs(transcription__acquisition=source)
    return Response(status=204)


@api_view(["POST"])
@transaction.atomic
def trash_investigation(request, investigation_id):
    inv = _investigation(request.user, investigation_id, lock=True)
    inv.trashed_at = timezone.now()
    inv.save(update_fields=["trashed_at"])
    from .analyst_models import PageWatch
    PageWatch.objects.filter(source__investigation=inv).update(active=False)
    stop_pending(investigation=inv)
    stop_jobs(transcription__acquisition__investigation=inv)
    return Response(status=204)


@never_cache
@api_view(["GET"])
def trash(request):
    items = [_entry(kind, row) for kind in ("investigation", "original") for row in _trashed(request.user, kind)]
    return Response({"items": sorted(items, key=lambda item: item["trashed_at"], reverse=True)})


@never_cache
@api_view(["GET", "DELETE"])
def trashed_item(request, kind, pk):
    """GET shows exactly what permanent deletion would remove."""
    if kind not in ("investigation", "original"):
        raise Http404
    if request.method == "GET":
        row = get_object_or_404(_trashed(request.user, kind), pk=pk)
        entry = _entry(kind, row)
        if kind == "original":
            entry.update(OriginalErasure(row).summary(), file_shared=shares_bytes(row))
        else:
            files = row.acquisition_set.aggregate(n=Count("pk"), size=Sum("size"))
            entry.update(size=files["size"] or 0, removed={
                name: total for name, total in {
                    "originals": files["n"], "transcripts": Transcription.objects.filter(acquisition__investigation=row).count(),
                    "findings": row.finding_set.count(),
                    "research": row.researchentry_set.count(), "entities": row.entity_set.count(),
                }.items() if total}, uncited={}, file_shared=False)
        return Response(entry)
    with transaction.atomic():
        row = _locked(request.user, kind, pk)
        if _reports(kind, row):
            return Response({"detail": "A saved report cites this original, so it cannot be deleted permanently."
                             if kind == "original" else
                             "This investigation has saved reports, so it cannot be deleted permanently."}, status=409)
        if not may_erase():
            return Response({"detail": "A backup is being made. Try again when it has finished."}, status=409)
        inv_id = row.investigation_id if kind == "original" else row.pk
        record(request.user, inv_id, "Permanent deletion · " + kind, record=pk)
        request._request.action_recorded = True
        (erase_original if kind == "original" else erase_investigation)(row)
    return Response({"files_left": remove_files()})


@api_view(["POST"])
@transaction.atomic
def restore(request, kind, pk):
    if kind not in ("investigation", "original"):
        raise Http404
    row = _locked(request.user, kind, pk)
    row.trashed_at = None
    row.save(update_fields=["trashed_at"])
    if kind == "original":
        if row.read_allowed:
            source_returned(row.investigation, request.user, row.pk)
        return Response({"investigation": row.investigation_id, "original": row.pk})
    after_import(row, request.user)
    return Response({"investigation": row.pk})
