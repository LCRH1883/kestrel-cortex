"""GET /api/proceedings/{code}/search?q=&mode=&kinds=&page=&limit=&include_notes="""

from django.shortcuts import get_object_or_404
from django.views.decorators.cache import never_cache
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.ai.services.local_embeddings import LocalEmbeddingError
from caseorg_core.cases.models import Proceeding

from . import semantic, service


def _int(value, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


@api_view(["GET"])
@never_cache
def search(request: Request, code: str) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    params = request.query_params
    limit = max(1, min(_int(params.get("limit"), 20), 100))
    page = max(1, _int(params.get("page"), 1))
    kinds = [k for k in params.get("kinds", "").split(",") if k] or None
    result = service.search(
        request.user,
        proceeding,
        params.get("q", ""),
        mode=params.get("mode", "auto"),
        kinds=kinds,
        limit=limit,
        offset=(page - 1) * limit,
        include_notes=params.get("include_notes", "1") != "0",
    )
    result["page"] = page
    return Response(result)


@api_view(["GET", "POST"])
@never_cache
def meaning_index(request: Request, code: str) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    try:
        operation = semantic.index_next if request.method == "POST" else semantic.status
        return Response({"available": True, **operation(request.user, proceeding)})
    except LocalEmbeddingError as exc:
        if request.method == "POST":
            return Response({"detail": str(exc)}, status=503)
        return Response({"available": False, "detail": str(exc)})
