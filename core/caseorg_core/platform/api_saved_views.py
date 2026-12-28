"""Saved views of one list for the signed-in person, per case: /api/proceedings/<code>/views/<surface>."""

from django.shortcuts import get_object_or_404
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding

from . import saved_views as sv


def _data(request: Request) -> dict:
    return request.data if isinstance(request.data, dict) else {}


@api_view(["GET", "POST"])
def saved_views(request: Request, code: str, surface: str) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    try:
        if request.method == "GET":
            return Response(sv.payloads(request.user, proceeding, surface))
        data = _data(request)
        view, created = sv.create_view(request.user, proceeding, surface, title=data.get("name"),
                                       definition=data.get("definition"), client_key=data.get("client_key"))
    except sv.ViewError as exc:
        return Response({"detail": str(exc)}, status=exc.status)
    return Response(sv.payload(view), status=201 if created else 200)


@api_view(["PATCH", "DELETE"])
def saved_view(request: Request, code: str, surface: str, view_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    try:
        if request.method == "DELETE":
            sv.delete_view(request.user, proceeding, surface, view_id)
            return Response(status=204)
        data = _data(request)
        view = sv.update_view(request.user, proceeding, surface, view_id, revision=data.get("revision"),
                              title=data.get("name"), definition=data.get("definition"))
    except sv.ViewError as exc:
        return Response({"detail": str(exc)}, status=exc.status)
    return Response(sv.payload(view))
