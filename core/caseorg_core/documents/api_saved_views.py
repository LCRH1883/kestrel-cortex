"""Saved evidence views for the signed-in person, per case. Each answer re-checks the case's evidence scope."""

from django.shortcuts import get_object_or_404
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding

from . import saved_views as sv


def _error(exc: sv.ViewError, request: Request, proceeding: Proceeding) -> Response:
    body = {"detail": str(exc)}
    if exc.view is not None:
        body["view"] = sv.payloads(request.user, proceeding, [exc.view])[0]
    return Response(body, status=exc.status)


def _data(request: Request) -> dict:
    return request.data if isinstance(request.data, dict) else {}


@api_view(["GET", "POST"])
def evidence_views(request: Request, code: str) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    if request.method == "GET":
        return Response(sv.payloads(request.user, proceeding))
    data = _data(request)
    try:
        view, created = sv.create_view(request.user, proceeding, name=data.get("name"),
                                       definition=data.get("definition"), client_key=data.get("client_key"))
    except sv.ViewError as exc:
        return _error(exc, request, proceeding)
    return Response(sv.payloads(request.user, proceeding, [view])[0], status=201 if created else 200)


@api_view(["POST"])
def import_evidence_views(request: Request, code: str) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    try:
        result = sv.import_views(request.user, proceeding, _data(request).get("views"))
    except sv.ViewError as exc:
        return _error(exc, request, proceeding)
    return Response({**result, "views": sv.payloads(request.user, proceeding)})


@api_view(["PATCH", "DELETE"])
def evidence_view(request: Request, code: str, view_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    try:
        if request.method == "DELETE":
            sv.delete_view(request.user, proceeding, view_id)
            return Response(status=204)
        data = _data(request)
        view = sv.update_view(request.user, proceeding, view_id, revision=data.get("revision"),
                              name=data.get("name"), definition=data.get("definition"))
    except sv.ViewError as exc:
        return _error(exc, request, proceeding)
    return Response(sv.payloads(request.user, proceeding, [view])[0])
