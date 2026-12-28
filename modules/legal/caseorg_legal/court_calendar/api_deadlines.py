"""Find deadlines in correspondence.

``POST proceedings/<code>/court-dates/find`` ``{label?, profile_id?, model_id?, reasoning_effort?, fast_mode?,
instructions?}`` queues an AI run over one email or letter (``label``, with its attachments) or, without a label, the
case's newest messages, and answers 202 with the run (``GET proceedings/<code>/analysis/suggestion-runs`` follows it).
What it finds waits in Inbox → AI suggestions. No enabled AI profile: 400 with a plain message. A label this case
cannot see: 404.
"""

from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding
from caseorg_legal.analysis.services import suggestion_runs
from caseorg_legal.analysis.services.common import AnalysisError

from . import deadline_finder


def _text(data: dict, key: str) -> str:
    value = data.get(key)
    return value if isinstance(value, str) else ""


@api_view(["POST"])
def find_deadlines(request: Request, code: str) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    data = request.data if isinstance(request.data, dict) else {}
    try:
        with transaction.atomic():
            run = deadline_finder.start(
                proceeding, request.user, label=_text(data, "label"), profile_id=data.get("profile_id"),
                model_id=_text(data, "model_id"), reasoning_effort=_text(data, "reasoning_effort"),
                fast_mode=bool(data.get("fast_mode", False)), instructions=_text(data, "instructions"),
            )
    except AnalysisError as exc:
        return Response({"detail": str(exc), "code": exc.code}, status=exc.status)
    return Response(suggestion_runs.run_payload(run), status=202)
