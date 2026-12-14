"""Read-only view of how linked cases use an evidence item."""

from django.shortcuts import get_object_or_404
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import scope

from .linked_cases import item_in_linked_cases


@api_view(["GET"])
def evidence_in_linked_cases(request: Request, code: str, label: str) -> Response:
    """GET: one row per linked case; detail only where the item is used there. 404 if not visible here."""
    proceeding = get_object_or_404(Proceeding, code=code)
    item = scope.item_or_404(proceeding, label)
    return Response(item_in_linked_cases(proceeding, item))
