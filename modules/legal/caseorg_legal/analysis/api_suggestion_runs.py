"""AI suggestion runs.

``POST suggestion-runs`` ``{profile_id?, scope: {kind: claim|incident|event, id}, instructions?}`` queues a run in the
worker and answers 202 with a ``SuggestionRun``; with no enabled AI profile it answers 400 with a plain message
(manual features never need AI). ``GET suggestion-runs`` lists the latest 20 runs; ``GET suggestion-runs/<run_id>``
one run. Unknown proceedings, foreign scopes or runs: generic 404.
"""

from django.db import transaction
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding

from .api_graph import _error, _not_found
from .services import suggestion_runs
from .services.common import AnalysisError


@api_view(["GET", "POST"])
def runs(request: Request, code: str) -> Response:
    proceeding = Proceeding.objects.filter(code=code).first()
    if proceeding is None:
        return _not_found()
    if request.method == "GET":
        return Response({"results": suggestion_runs.list_runs(proceeding, request.user)})
    data = request.data if isinstance(request.data, dict) else {}
    try:
        with transaction.atomic():
            run = suggestion_runs.start_run(
                proceeding, request.user, profile_id=data.get("profile_id"), scope=data.get("scope"),
                instructions=data.get("instructions") if isinstance(data.get("instructions"), str) else "",
                model_id=data.get("model_id") if isinstance(data.get("model_id"), str) else "",
                reasoning_effort=data.get("reasoning_effort") if isinstance(data.get("reasoning_effort"), str) else "",
                fast_mode=bool(data.get("fast_mode", False)),
            )
    except AnalysisError as exc:
        return _error(exc)
    return Response(suggestion_runs.run_payload(run), status=202)


@api_view(["GET"])
def run_detail(request: Request, code: str, run_id: str) -> Response:
    proceeding = Proceeding.objects.filter(code=code).first()
    if proceeding is None:
        return _not_found()
    try:
        run = suggestion_runs.run_or_404(proceeding, run_id)
    except AnalysisError as exc:
        return _error(exc)
    return Response(suggestion_runs.run_payload(run, request.user))
