"""``GET proceedings/<code>/ai/translations/<label>?version=N``: a document's accepted AI translations."""

from __future__ import annotations

from django.shortcuts import get_object_or_404
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding

from .services import document_translations


@api_view(["GET"])
def document_translations_view(request: Request, code: str, label: str) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    raw = request.query_params.get("version") or ""
    number = int(raw) if raw.isascii() and raw.isdigit() and len(raw) < 10 else None
    return Response(document_translations.for_version(request.user, proceeding, label, number))
