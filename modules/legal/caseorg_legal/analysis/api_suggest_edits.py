"""Suggest edits to a Word draft.

``POST proceedings/<code>/analysis/draft-edits`` ``{draft, profile_id?, model_id?, reasoning_effort?, fast_mode?,
instructions?}`` queues an AI run over one Word draft's current text and answers 202 with the run
(``GET .../analysis/suggestion-runs`` follows it). The edits wait in Inbox → AI suggestions as "Suggested edits to a
draft"; accepting adds them to the draft as tracked changes. No enabled AI profile: 400. Not a Word draft: 400. A draft
this case does not have: 404. A draft whose sources may not go to the profile's destination: 403.
"""

from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding

from .services import suggest_edits, suggestion_runs
from .services.common import AnalysisError


def _text(data: dict, key: str) -> str:
    value = data.get(key)
    return value if isinstance(value, str) else ""


@api_view(["POST"])
def draft_edits(request: Request, code: str) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    data = request.data if isinstance(request.data, dict) else {}
    try:
        with transaction.atomic():
            run = suggest_edits.start(
                proceeding, request.user, draft=data.get("draft"), profile_id=data.get("profile_id"),
                model_id=_text(data, "model_id"), reasoning_effort=_text(data, "reasoning_effort"),
                fast_mode=bool(data.get("fast_mode", False)), instructions=_text(data, "instructions"),
            )
    except AnalysisError as exc:
        return Response({"detail": str(exc), "code": exc.code}, status=exc.status)
    return Response(suggestion_runs.run_payload(run), status=202)
