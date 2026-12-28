"""Read-only view of how linked cases use an evidence item."""

from django.shortcuts import get_object_or_404
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.cases.links import links_of
from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import scope
from caseorg_core.platform.access import READ_EVIDENCE, can

from .linked_cases import item_in_linked_cases
from .shared_evidence import evidence_in_both


@api_view(["GET"])
def evidence_in_linked_cases(request: Request, code: str, label: str) -> Response:
    """GET: one row per linked case; detail only where the item is used there. 404 if not visible here."""
    proceeding = get_object_or_404(Proceeding, code=code)
    item = scope.item_or_404(proceeding, label)
    return Response(item_in_linked_cases(proceeding, item, request.user))


@api_view(["GET"])
def shared_evidence(request: Request, code: str, link_id: int) -> Response:
    """GET ?show=all|differs&page=1: the evidence in both this case and the one at the other end of the link.

    404 for an unknown link, another case's link, and a case this person may not read, all alike."""
    proceeding = get_object_or_404(Proceeding, code=code)
    link = links_of(proceeding).filter(id=link_id).first()
    other = link.other(proceeding.id) if link else None
    if other is None or not all(can(request.user, READ_EVIDENCE, case) for case in (proceeding, other)):
        return Response({"detail": "No such link for this case."}, status=404)
    show = request.query_params.get("show", "all")
    page = request.query_params.get("page", "1")
    if show not in ("all", "differs"):
        return Response({"detail": "show must be all or differs."}, status=400)
    if not (page.isascii() and page.isdigit() and len(page) < 9 and int(page)):
        return Response({"detail": "page must be a number from 1."}, status=400)
    return Response(evidence_in_both(proceeding, other, differs_only=show == "differs", page=int(page)))
