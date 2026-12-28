"""Claim templates API: the library, applying one to a case as a new claim, and saving a claim as a template."""

from django.shortcuts import get_object_or_404
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.cases.models import ClaimIssue, Proceeding

from .services import templates as svc
from .services.common import AnalysisError


def _error(exc: AnalysisError) -> Response:
    return Response({"detail": str(exc), "code": exc.code}, status=exc.status)


def _data(request: Request) -> dict:
    return request.data if isinstance(request.data, dict) else {}


@api_view(["GET"])
def templates(request: Request) -> Response:
    """Built-in checklists first, then the user's own, each with its element tree for the preview."""
    return Response(svc.list_templates())


@api_view(["PATCH", "DELETE"])
def template_detail(request: Request, template_id: int) -> Response:
    try:
        template = svc.template_or_404(template_id)
        if request.method == "DELETE":
            svc.delete_template(template)
            return Response(status=204)
        return Response(svc.template_payload(svc.update_template(template, _data(request))))
    except AnalysisError as exc:
        return _error(exc)


@api_view(["POST"])
def apply(request: Request, code: str, template_id: int) -> Response:
    """POST {confirm?, title?}: add the template as a new claim. 409 ``already_applied`` asks before a second copy."""
    proceeding = get_object_or_404(Proceeding, code=code)
    data = _data(request)
    try:
        template = svc.template_or_404(template_id)
        claim = svc.apply_template(proceeding=proceeding, template=template, user=request.user,
                                   confirm=data.get("confirm") is True, title=data.get("title") or None)
    except AnalysisError as exc:
        return _error(exc)
    return Response({"local_id": claim.local_id, "title": claim.title, "elements": claim.elements.count()},
                    status=201)


@api_view(["POST"])
def save_as(request: Request, code: str, local_id: str) -> Response:
    """POST {name, add_to_new_cases?}: a template of one's own from this claim's elements."""
    claim = get_object_or_404(ClaimIssue, proceeding__code=code, local_id=local_id)
    data = _data(request)
    try:
        template = svc.save_as_template(claim=claim, name=data.get("name") if isinstance(data.get("name"), str) else "",
                                        add_to_new_cases=data.get("add_to_new_cases") is True)
    except AnalysisError as exc:
        return _error(exc)
    return Response(svc.template_payload(template), status=201)
