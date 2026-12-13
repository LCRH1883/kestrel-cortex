"""Tags and relevance for a case's evidence list (GET) and for many items at once (POST)."""

from django.shortcuts import get_object_or_404
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding

from . import coding


@api_view(["GET", "POST"])
def evidence_coding(request: Request, code: str) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    if request.method == "GET":
        return Response(coding.coding(proceeding))
    data = request.data if isinstance(request.data, dict) else {}
    try:
        return Response(coding.apply(request.user, proceeding, data))
    except coding.CodingError as exc:
        return Response({"detail": str(exc)}, status=exc.status)
