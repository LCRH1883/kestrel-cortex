"""Check the proof of an allegation.

``POST proceedings/<code>/analysis/proof-check`` ``{claim, profile_id?, model_id?, reasoning_effort?, fast_mode?,
instructions?}`` queues an AI run over one allegation's recorded proof and answers 202 with the run
(``GET .../analysis/suggestion-runs`` follows it). What it flags waits in Inbox → AI suggestions as "Weak proof to look
at". No enabled AI profile: 400 with a plain message. An allegation this case does not have: 404.
"""

from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding

from .services import proof_check as proof_check_service
from .services import suggestion_runs
from .services.common import AnalysisError


def _text(data: dict, key: str) -> str:
    value = data.get(key)
    return value if isinstance(value, str) else ""


@api_view(["POST"])
def proof_check(request: Request, code: str) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    data = request.data if isinstance(request.data, dict) else {}
    try:
        with transaction.atomic():
            run = proof_check_service.start(
                proceeding, request.user, claim=_text(data, "claim"), profile_id=data.get("profile_id"),
                model_id=_text(data, "model_id"), reasoning_effort=_text(data, "reasoning_effort"),
                fast_mode=bool(data.get("fast_mode", False)), instructions=_text(data, "instructions"),
            )
    except AnalysisError as exc:
        return Response({"detail": str(exc), "code": exc.code}, status=exc.status)
    return Response(suggestion_runs.run_payload(run), status=202)
