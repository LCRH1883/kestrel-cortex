"""Research memo API (step 10). Every route is scoped to the proceeding in the URL."""

from django.shortcuts import get_object_or_404
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding

from . import memo


def _error(exc: memo.MemoError) -> Response:
    body = {"detail": str(exc)}
    if exc.code:
        body["code"] = exc.code
    return Response(body, status=exc.status)


@api_view(["POST"])
def start(request: Request, code: str, local_id: str) -> Response:
    """{profile_id?, include_opposing?: true, length?: "standard", instructions?: ""} → 202 run."""
    proceeding = get_object_or_404(Proceeding, code=code)
    data = request.data if isinstance(request.data, dict) else {}
    try:
        claim = memo.claim_or_404(proceeding, local_id)
        options = memo.clean_options(
            include_opposing=data.get("include_opposing", True), length=data.get("length") or "standard",
            instructions=data.get("instructions") or "",
            model_id=data.get("model_id") or "",
            reasoning_effort=data.get("reasoning_effort") or "",
            fast_mode=bool(data.get("fast_mode", False)),
        )
        run = memo.start_run(proceeding, claim, request.user, profile_id=data.get("profile_id"), options=options)
    except memo.MemoError as exc:
        return _error(exc)
    run = memo.run_or_404(proceeding, run.id)
    payload = memo.run_payload(run, request.user)
    return Response({**payload, "run": payload}, status=202)


@api_view(["GET"])
def runs(request: Request, code: str) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    claim = (request.query_params.get("claim") or "").strip()[:20]
    document = request.query_params.get("document") or ""
    return Response({"results": memo.list_runs(proceeding, claim, request.user,
                                               int(document) if document.isdecimal() and len(document) < 18 else None)})


@api_view(["GET"])
def run_detail(request: Request, code: str, run_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    try:
        return Response(memo.run_payload(memo.run_or_404(proceeding, run_id), request.user))
    except memo.MemoError as exc:
        return _error(exc)


@api_view(["POST"])
def run_cancel(request: Request, code: str, run_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    try:
        run = memo.run_or_404(proceeding, run_id)
    except memo.MemoError as exc:
        return _error(exc)
    if not memo.cancel(run):
        return Response({"detail": "This run has already finished.", "run": memo.run_payload(run, request.user)}, status=409)
    return Response(memo.run_payload(memo.run_or_404(proceeding, run_id), request.user))
