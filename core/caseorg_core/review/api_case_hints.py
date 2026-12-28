"""Which case inbox copies seem to belong in (``case_hints``): together, for the filing panel, or one answer for each
message of a page. Read-only; no AI."""

from __future__ import annotations

from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.documents.models import Acquisition

from . import case_hints

MAX_IDS = 500


@api_view(["GET"])
def inbox_case_hints(request: Request) -> Response:
    """?ids=1,2,3 (inbox copies): ``{items, suggestions: [{proceeding, matched, reasons}]}``, best first.
    With &each=1: ``{items, each: {"1": {clear, suggestions: [{proceeding, reasons: [{kind, short, text}]}]}}}``."""
    raw = [part.strip() for part in request.query_params.get("ids", "").split(",") if part.strip()]
    if not raw or len(raw) > MAX_IDS or not all(part.isdigit() for part in raw):
        raise serializers.ValidationError({"ids": f"Give between 1 and {MAX_IDS} inbox item ids."})
    ids = list(dict.fromkeys(int(part) for part in raw))
    acquisitions = list(
        Acquisition.objects.select_related("evidence_item", "inbox_entry")
        .filter(pk__in=ids, evidence_item__trashed_at__isnull=True)
    )
    if len(acquisitions) != len(ids):
        return Response({"detail": "One or more inbox items no longer exist."}, status=404)
    if request.query_params.get("each") == "1":
        return Response({"items": len(acquisitions), "each": case_hints.suggest_each(acquisitions)})
    return Response({"items": len(acquisitions), "suggestions": case_hints.suggest(acquisitions)})
