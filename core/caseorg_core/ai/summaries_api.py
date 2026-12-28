"""CF7: ``proceedings/<code>/ai/summaries/<label>``. GET the document's AI-written summary; POST ``{profile_id}`` to
summarise its newest version (local model only for items marked not for court)."""

from __future__ import annotations

from django.shortcuts import get_object_or_404
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding

from .services import summaries


@api_view(["GET", "POST"])
def document_summary(request: Request, code: str, label: str) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    try:
        if request.method == "POST":
            data = request.data if isinstance(request.data, dict) else {}
            summaries.summarise(request.user, proceeding, label, profile_id=data.get("profile_id"))
            return Response(summaries.current(request.user, proceeding, label), status=201)
        return Response(summaries.current(request.user, proceeding, label))
    except summaries.SummaryError as exc:
        return Response({"detail": exc.message, "code": exc.code}, status=exc.status)
