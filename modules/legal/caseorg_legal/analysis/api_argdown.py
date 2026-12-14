"""Argdown exchange: export reasoning as Argdown text; import only as suggestions.

``GET  analysis/argdown?claim=<local id> | argument=<id> | element=<id> | inference=<local id>`` (exactly one)
       -> ``text/plain`` attachment ``<code>-<scope>.argdown`` built from the visible proof projection only.
``POST analysis/argdown/import`` ``{text, dry_run?}`` -> ``{dry_run, proposed: [{local_id, kind, title, citations_ok,
       problems, created, exists, line}], not_understood: [{line, text, reason}], notice}``. Never creates a
       reasoning step or proposition: every argument becomes a proposed suggestion (origin ``import``).

Unknown proceedings and unknown, foreign or hidden scopes answer the same generic 404. Format and mapping:
``analysis/services/argdown.py``.
"""

from django.http import HttpResponse
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding

from .services import argdown as svc
from .services import proof as proof_services
from .services.common import AnalysisError


def _not_found() -> Response:
    return Response({"detail": proof_services.NOT_FOUND}, status=404)


def _error(exc: AnalysisError) -> Response:
    if exc.status == 404:
        return _not_found()
    return Response({"detail": str(exc), "code": exc.code}, status=exc.status)


@api_view(["GET"])
def export_argdown(request: Request, code: str):
    proceeding = Proceeding.objects.filter(code=code).first()
    if proceeding is None:
        return _not_found()
    q = request.query_params
    named = [k for k in proof_services.SCOPES if q.get(k)]
    if len(named) != 1:
        return Response({"detail": "Choose one of argument, claim, element or inference.", "code": "invalid"},
                        status=400)
    try:
        text, filename = svc.export(proceeding, named[0], q[named[0]])
    except AnalysisError as exc:
        return _error(exc)
    resp = HttpResponse(text, content_type="text/plain; charset=utf-8")
    resp["Content-Disposition"] = f'attachment; filename="{filename}"'
    resp["Cache-Control"] = "no-store"
    resp["X-Content-Type-Options"] = "nosniff"
    return resp


@api_view(["POST"])
def import_argdown(request: Request, code: str) -> Response:
    proceeding = Proceeding.objects.filter(code=code).first()
    if proceeding is None:
        return _not_found()
    data = request.data if isinstance(request.data, dict) else {}
    unknown = set(data) - {"text", "dry_run"}
    if unknown:
        return Response({"detail": f"Unknown field(s): {', '.join(sorted(unknown))}.", "code": "invalid"}, status=400)
    dry_run = data.get("dry_run", False)
    if not isinstance(dry_run, bool):
        return Response({"detail": "'dry_run' must be true or false.", "code": "invalid"}, status=400)
    try:
        return Response(svc.import_text(proceeding, request.user, data.get("text"), dry_run=dry_run),
                        status=200 if dry_run else 201)
    except AnalysisError as exc:
        return _error(exc)
