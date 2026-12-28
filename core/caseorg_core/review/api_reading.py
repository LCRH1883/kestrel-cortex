"""Reading progress and bookmarks for the signed-in person, per case (see ``reading``).

GET  proceedings/<code>/reading-progress?labels=EV-1,EV-2   progress on the current version of each label
GET  proceedings/<code>/reading-progress?part_read=1&limit=6 started but not finished, most recent first
GET  proceedings/<code>/evidence/<label>/versions/<n>/reading-progress  progress with the pages seen
POST proceedings/<code>/evidence/<label>/versions/<n>/reading-progress  {pages: [..], last_page}
GET/POST proceedings/<code>/evidence/<label>/versions/<n>/bookmarks
PATCH/DELETE proceedings/<code>/evidence/<label>/versions/<n>/bookmarks/<id>
"""

from django.shortcuts import get_object_or_404
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import scope

from . import reading
from .reading_models import ReaderBookmark


def _data(request: Request) -> dict:
    return request.data if isinstance(request.data, dict) else {}


@api_view(["GET"])
def case_reading(request: Request, code: str) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    if request.query_params.get("part_read"):
        try:
            limit = max(1, min(50, int(request.query_params.get("limit") or 6)))
        except ValueError:
            limit = 6
        return Response({"items": reading.part_read(request.user, proceeding, limit)})
    raw = request.query_params.get("labels")
    labels = [x for x in (raw or "").split(",") if x.strip()][:1000] if raw is not None else None
    return Response({"items": reading.case_progress(request.user, proceeding, labels)})


@api_view(["GET", "POST"])
def version_reading(request: Request, code: str, label: str, number: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    version = scope.version_or_404(proceeding, label, number)
    if request.method == "GET":
        return Response(reading.version_progress(request.user, version))
    data = _data(request)
    try:
        return Response(reading.record(request.user, version, data.get("pages", []), data.get("last_page")))
    except reading.ReadingError as exc:
        return Response({"detail": str(exc)}, status=400)


@api_view(["GET", "POST"])
def bookmark_list(request: Request, code: str, label: str, number: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    version = scope.version_or_404(proceeding, label, number)
    if request.method == "GET":
        return Response({"bookmarks": reading.bookmarks(request.user, version)})
    try:
        bookmark = reading.add_bookmark(request.user, version, _data(request))
    except reading.ReadingError as exc:
        return Response({"detail": str(exc)}, status=400)
    return Response(reading.bookmark_json(bookmark), status=201)


@api_view(["PATCH", "DELETE"])
def bookmark_detail(request: Request, code: str, label: str, number: int, bookmark_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    version = scope.version_or_404(proceeding, label, number)
    bookmark = get_object_or_404(
        ReaderBookmark, pk=bookmark_id, user=request.user, version=version, deleted_at__isnull=True
    )
    if request.method == "DELETE":
        return Response({"deleted": reading.delete_bookmark(bookmark)})
    try:
        bookmark = reading.change_bookmark(request.user, bookmark, _data(request))
    except reading.ReadingError as exc:
        return Response({"detail": str(exc)}, status=400)
    return Response(reading.bookmark_json(bookmark))


@api_view(["GET"])
def evidence_view_counts(request: Request, code: str) -> Response:
    """GET proceedings/<code>/evidence-view-counts?view=court|privileged|all: Evidence › Files tab counts."""
    from . import list_views

    proceeding = get_object_or_404(Proceeding, code=code)
    try:
        return Response(list_views.counts(request.user, proceeding, request.query_params.get("view") or "court"))
    except list_views.FilterError as exc:
        return Response({"detail": str(exc)}, status=400)
