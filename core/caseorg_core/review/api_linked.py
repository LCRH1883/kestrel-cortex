"""Send (copy) evidence to another case, and inspect copies & provenance."""

from django.shortcuts import get_object_or_404
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import scope, transfer

from .linked_use import LinkedUseError, use_in_linked_case


def _send_request(request: Request, code: str, *, require_linked: bool) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    data = request.data if isinstance(request.data, dict) else {}
    target = Proceeding.objects.filter(code=data.get("case")).first() if isinstance(data.get("case"), str) else None
    labels = data.get("labels")
    if target is None:
        return Response({"detail": "Choose a destination case."}, status=400)
    if not isinstance(labels, list) or not labels or not all(isinstance(x, str) for x in labels):
        return Response({"detail": "labels must be a non-empty list of evidence labels."}, status=400)
    try:
        result = use_in_linked_case(
            proceeding,
            target,
            labels,
            user=request.user,
            require_linked=require_linked,
            include_family=bool(data.get("include_family", False)),
            move=bool(data.get("move", False)),
            reason=str(data.get("reason") or ""),
            allow_duplicate=bool(data.get("allow_duplicate", False)),
        )
    except LinkedUseError as exc:
        return Response({"detail": str(exc)}, status=400)
    return Response(result)


@api_view(["POST"])
def use_in_linked(request: Request, code: str) -> Response:
    """POST {case: <linked case code>, labels: [...]}: copy these items into the linked case's vault."""
    return _send_request(request, code, require_linked=True)


@api_view(["POST"])
def send_evidence(request: Request, code: str) -> Response:
    """POST {case: <any active case code>, labels: [...], include_family?, move?, reason?, allow_duplicate?}:
    copy (or move) these items into another active case's isolated vault."""
    return _send_request(request, code, require_linked=False)


@api_view(["GET"])
def evidence_copies(request: Request, code: str, label: str) -> Response:
    """GET: provenance snapshot (origin) and independent copies sent from this item to other cases."""
    proceeding = get_object_or_404(Proceeding, code=code)
    item = scope.item_or_404(proceeding, label)
    return Response(transfer.copies_and_origin(proceeding, item))
