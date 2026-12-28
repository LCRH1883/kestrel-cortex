"""Suggestion review queue: list, create, detail, edit and review.

``GET  analysis/suggestions?status=proposed|accepted|rejected|needs_sources|unresolved|all&kind=&origin=``
``POST analysis/suggestions`` a candidate (origin ``import``, destination ``ui``) -> 201 / 200 when the
       idempotency key already exists; the detail with ``created``.
``GET|PATCH analysis/suggestions/<local_id>`` (PATCH ``{revision, rationale?, payload?, citations?,
       unresolved_questions?}`` while proposed, needing sources or unresolved).
``POST analysis/suggestions/<local_id>/review`` ``{revision, action, note?, edits?}``.

Unknown proceedings and suggestions of another proceeding answer the same generic 404.
"""

from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding
from caseorg_core.review import policy

from .models import GraphSuggestion
from .services import suggestions as svc
from .services.common import AnalysisError


def _not_found() -> Response:
    return Response({"detail": svc.NOT_FOUND}, status=404)


def _error(exc: AnalysisError) -> Response:
    if exc.status == 404:
        return _not_found()
    return Response({"detail": str(exc), "code": exc.code}, status=exc.status)


def _detail(proceeding, user, local_id: str, status: int = 200, **extra) -> Response:
    s = svc.suggestion_or_404(proceeding, local_id)
    from .services import claim_events
    if not claim_events.available(s, svc.ReadContext(proceeding, user)):
        return _not_found()
    return Response({**svc.detail_payload(s, svc.ReadContext(proceeding, user)), **extra}, status=status)


@api_view(["GET", "POST"])
def suggestions(request: Request, code: str) -> Response:
    proceeding = Proceeding.objects.filter(code=code).first()
    if proceeding is None:
        return _not_found()
    try:
        if request.method == "GET":
            q = request.query_params
            return Response(svc.list_suggestions(
                proceeding, request.user, status=q.get("status") or "proposed", kind=q.get("kind") or None,
                origin=q.get("origin") or None,
            ))
        s, created = svc.propose(proceeding, request.user, request.data, origin=GraphSuggestion.Origin.IMPORT,
                                 destination=policy.UI)
        return _detail(proceeding, request.user, s.local_id, 201 if created else 200, created=created)
    except AnalysisError as exc:
        return _error(exc)


@api_view(["GET", "PATCH"])
def suggestion_detail(request: Request, code: str, local_id: str) -> Response:
    proceeding = Proceeding.objects.filter(code=code).first()
    if proceeding is None:
        return _not_found()
    try:
        if request.method == "PATCH":
            svc.update(proceeding, request.user, local_id, request.data)
        return _detail(proceeding, request.user, local_id)
    except AnalysisError as exc:
        return _error(exc)


@api_view(["POST"])
def review(request: Request, code: str, local_id: str) -> Response:
    proceeding = Proceeding.objects.filter(code=code).first()
    if proceeding is None:
        return _not_found()
    try:
        svc.review(proceeding, request.user, local_id, request.data)
        return _detail(proceeding, request.user, local_id)
    except AnalysisError as exc:
        return _error(exc)
