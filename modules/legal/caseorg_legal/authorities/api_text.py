"""The text of a decision's saved copy, with the court's paragraph numbers. Read only."""

from django.http import Http404
from django.shortcuts import get_object_or_404
from django.views.decorators.cache import never_cache
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding

from . import decision_text
from .models import Authority


@never_cache
@api_view(["GET"])
def authority_text(request: Request, code: str, authority_id: int) -> Response:
    """?version= one version of the copy (default: the newest readable here). ?after=<key> the next paragraphs."""
    proceeding = get_object_or_404(Proceeding, code=code)
    authority = get_object_or_404(Authority.objects.select_related("evidence_item"), id=authority_id)
    version = request.query_params.get("version", "")
    if version and not (version.isdecimal() and len(version) < 9):
        raise Http404
    return Response(decision_text.decision_text(
        authority, proceeding, request.user, number=int(version) if version else None,
        after=request.query_params.get("after", "")[:40],
    ))
