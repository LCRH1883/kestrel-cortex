"""Use grants of one case: list them, revoke one, approve one again.

A grant of another case answers 404 here, as if it did not exist: one case never sees another's permissions.
"""

from django.shortcuts import get_object_or_404
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents.models import UseGrant

from . import grants


def _grant(code: str, grant_id: int) -> UseGrant:
    proceeding = get_object_or_404(Proceeding, code=code)
    return get_object_or_404(UseGrant.objects.select_related("proceeding"), pk=grant_id, proceeding=proceeding)


@api_view(["GET"])
def grant_list(request: Request, code: str) -> Response:
    """?item=<label>: this case's grants (every status) with their latest change, newest first."""
    proceeding = get_object_or_404(Proceeding, code=code)
    qs = UseGrant.objects.filter(proceeding=proceeding).select_related("proceeding", "acquisition__evidence_item")
    if label := request.query_params.get("item"):
        qs = qs.filter(acquisition__evidence_item__label=label)
    rows = [{**grants.grant_json(g), "label": g.acquisition.evidence_item.label} for g in qs.order_by("-id")[:500]]
    return Response(rows)


def _change(request: Request, code: str, grant_id: int, fn) -> Response:
    grant = _grant(code, grant_id)
    data = request.data if isinstance(request.data, dict) else {}
    try:
        return Response(fn(grant, reason=data.get("reason"), user=request.user))
    except grants.GrantChangeError as exc:
        return Response({"detail": str(exc)}, status=400)


@api_view(["POST"])
def grant_revoke(request: Request, code: str, grant_id: int) -> Response:
    """POST {reason}: withdraw use of this copy in this case. Returns {grant, label, still_in_case, kept}."""
    return _change(request, code, grant_id, grants.revoke)


@api_view(["POST"])
def grant_approve(request: Request, code: str, grant_id: int) -> Response:
    """POST {reason}: approve a revoked or pending grant again. Returns {grant, label, warnings}."""
    return _change(request, code, grant_id, grants.approve)
