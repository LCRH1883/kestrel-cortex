"""Also use evidence in a linked case."""

from django.shortcuts import get_object_or_404
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding

from .linked_use import LinkedUseError, use_in_linked_case


@api_view(["POST"])
def use_in_linked(request: Request, code: str) -> Response:
    """POST {case: <linked case code>, labels: [...]}: approve these items (copies visible here) for the linked case.
    Returns {used, already, missing, warnings: {label: [...]}}."""
    proceeding = get_object_or_404(Proceeding, code=code)
    data = request.data if isinstance(request.data, dict) else {}
    target = Proceeding.objects.filter(code=data.get("case")).first() if isinstance(data.get("case"), str) else None
    labels = data.get("labels")
    if target is None:
        return Response({"detail": "Choose a linked case."}, status=400)
    if not isinstance(labels, list) or not labels or not all(isinstance(x, str) for x in labels):
        return Response({"detail": "labels must be a non-empty list of evidence labels."}, status=400)
    try:
        result = use_in_linked_case(proceeding, target, labels, user=request.user)
    except LinkedUseError as exc:
        return Response({"detail": str(exc)}, status=400)
    return Response(result)
