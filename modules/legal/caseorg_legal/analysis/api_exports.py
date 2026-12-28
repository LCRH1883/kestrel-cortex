"""Frozen exports ("Prepare presentation"): prepare, list, detail, delete and download.

``POST exports`` (``ExportRequest``) → 202 ``ExportSummary``; the worker freezes it (``services.export_jobs``).
``GET exports`` newest first (≤ 100); ``GET exports/<EX id>`` ``ExportDetail`` with the frozen data;
``DELETE exports/<EX id>`` → 204; ``GET exports/<EX id>/files/<name>`` → the stored bytes as an attachment.
``POST exports/check``, same body as ``POST exports`` → what that export would hold and leave out (``ExportCheck``);
nothing is stored and nothing waits for it (``services.export_check``).
Files are frozen. A snapshot whose sources are no longer cleared is hidden from the list,
and its preview and downloads answer 409. Unknown proceedings, ids and file names: the same generic 404.
"""

from itertools import islice

from django.db import transaction
from django.http import HttpResponse
from django.views.decorators.cache import never_cache
from rest_framework.decorators import api_view
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding

from .models import GraphSnapshot
from .services.common import AnalysisError
from .services.snapshot_clearance import still_cleared

NOT_FOUND = "No such record in this proceeding."
NOT_CLEARED = "A source in this export is no longer cleared for this audience; prepare a new export."
LIST_LIMIT = 100
AUDIENCE_LABELS = dict(GraphSnapshot._meta.get_field("audience").choices)


def _not_found() -> Response:
    return Response({"detail": NOT_FOUND}, status=404)


def _error(exc: AnalysisError) -> Response:
    if exc.status == 404:
        return _not_found()
    return Response({"detail": str(exc), "code": exc.code}, status=exc.status)


def _href(snap: GraphSnapshot, name: str) -> str:
    return f"/api/proceedings/{snap.proceeding.code}/analysis/exports/{snap.local_id}/files/{name}"


def summary(snap: GraphSnapshot) -> dict:
    edition = snap.binder_edition
    files = [] if snap.status != GraphSnapshot.Status.READY else [
        {"name": f.name, "media_type": f.media_type, "size": f.size, "sha256": f.sha256, "href": _href(snap, f.name)}
        for f in sorted(snap.files.all(), key=lambda f: f.name)
    ]
    return {
        "id": snap.id,
        "local_id": snap.local_id,
        "title": snap.title,
        "kind": snap.kind,
        "kind_label": snap.get_kind_display(),
        "audience": snap.audience,
        "audience_label": AUDIENCE_LABELS.get(snap.audience, snap.audience),
        "status": snap.status,
        "status_label": snap.get_status_display(),
        "error": snap.error,
        "binder_edition": (
            {"id": edition.id, "label": f"{edition.binder.title}, edition {edition.number}"} if edition else None
        ),
        "created_at": snap.created_at.isoformat(),
        "frozen_at": snap.frozen_at.isoformat() if snap.frozen_at else None,
        "manifest_sha256": snap.manifest_sha256,
        "files": files,
        "omitted_count": snap.omitted_count,
    }


def detail(snap: GraphSnapshot) -> dict:
    return {**summary(snap), "request": snap.request, "data": snap.data}


def _qs(proceeding: Proceeding):
    from django.db.models import Prefetch

    from .models import GraphSnapshotFile

    return (
        GraphSnapshot.objects.filter(proceeding=proceeding)
        .select_related("proceeding", "binder_edition__binder")
        .prefetch_related(Prefetch("files", queryset=GraphSnapshotFile.objects.defer("content")))
    )


@never_cache
@api_view(["GET", "POST"])
def exports(request, code):
    proceeding = Proceeding.objects.filter(code=code).first()
    if proceeding is None:
        return _not_found()
    if request.method == "GET":
        rows = _qs(proceeding).order_by("-created_at", "-id").iterator(chunk_size=20)
        visible = (summary(s) for s in rows if still_cleared(s, request.user))
        return Response(list(islice(visible, LIST_LIMIT)))
    from .services import export_jobs

    try:
        snap = export_jobs.create(proceeding, request.user, request.data)
    except AnalysisError as exc:
        return _error(exc)
    return Response(summary(_qs(proceeding).get(id=snap.id)), status=202)


@never_cache
@api_view(["POST"])
def export_check(request, code):
    from .services import export_check as checks

    proceeding = Proceeding.objects.filter(code=code).first()
    if proceeding is None:
        return _not_found()
    try:
        return Response(checks.check(proceeding, request.user, request.data))
    except AnalysisError as exc:
        return _error(exc)


def _snapshot(code: str, local_id: str) -> GraphSnapshot | None:
    proceeding = Proceeding.objects.filter(code=code).first()
    if proceeding is None:
        return None
    return _qs(proceeding).filter(local_id=local_id).first()


@never_cache
@api_view(["GET", "DELETE"])
def export_detail(request, code, local_id):
    snap = _snapshot(code, local_id)
    if snap is None:
        return _not_found()
    if request.method == "DELETE":
        with transaction.atomic():
            snap.files.all().delete()
            snap.delete()
        return Response(status=204)
    if not still_cleared(snap, request.user):
        return _not_cleared()
    return Response(detail(snap))


def _not_cleared():
    return Response({"detail": NOT_CLEARED, "code": "not_cleared"}, status=409)


@never_cache
@api_view(["GET"])
def export_file(request, code, local_id, name):
    snap = _snapshot(code, local_id)
    if snap is None or snap.status != GraphSnapshot.Status.READY:
        return _not_found()
    f = snap.files.filter(name=name).first()
    if f is None:
        return _not_found()
    if not still_cleared(snap, request.user):
        return _not_cleared()
    content = bytes(snap.files.values_list("content", flat=True).get(id=f.id))
    resp = HttpResponse(content, content_type=f.media_type)
    safe = "".join(ch for ch in f"{snap.local_id}-{f.name}" if ch.isalnum() or ch in "._-")
    resp["Content-Disposition"] = f'attachment; filename="{safe}"'
    resp["Content-Length"] = str(len(content))
    resp["X-Content-Type-Options"] = "nosniff"
    return resp
