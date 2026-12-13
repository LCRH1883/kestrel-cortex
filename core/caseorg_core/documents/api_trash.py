"""The Trash of one case: put an item in it, list it, restore an item, or erase one for good."""

from django.http import Http404
from django.shortcuts import get_object_or_404
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding

from . import scope, trash


def _data(request: Request) -> dict:
    return request.data if isinstance(request.data, dict) else {}


def _trashed(code: str, label: str):
    proceeding = get_object_or_404(Proceeding, code=code)
    item = trash.trashed_or_none(proceeding, label)
    if item is None:
        raise Http404("No such item in this case's Trash")
    return proceeding, item


@api_view(["POST"])
def evidence_trash(request: Request, code: str, label: str) -> Response:
    """POST {reason}: move the item to the Trash (hidden in every case until restored)."""
    proceeding = get_object_or_404(Proceeding, code=code)
    item = scope.item_or_404(proceeding, label)
    try:
        trash.trash(proceeding, item, reason=_data(request).get("reason") or "", user=request.user)
    except trash.TrashError as exc:
        return Response({"detail": str(exc)}, status=400)
    return Response({"label": item.label})


@api_view(["GET"])
def trash_list(request: Request, code: str) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    rows = [
        {"label": i.label, "title": i.title, "trashed_at": i.trashed_at, "reason": i.trash_reason}
        for i in trash.in_case(proceeding).order_by("-trashed_at")
    ]
    return Response(rows)


@api_view(["POST"])
def trash_restore(request: Request, code: str, label: str) -> Response:
    proceeding, item = _trashed(code, label)
    trash.restore(proceeding, item, user=request.user)
    return Response({"label": item.label})


@api_view(["GET", "POST"])
def trash_erase(request: Request, code: str, label: str) -> Response:
    """GET: what erasing would remove. POST {confirm: <label>}: erase it for good."""
    proceeding, item = _trashed(code, label)
    try:
        if request.method == "GET":
            return Response(trash.preview(item))
        return Response(trash.erase(proceeding, item, confirm=_data(request).get("confirm") or "", user=request.user))
    except trash.TrashError as exc:
        return Response({"detail": str(exc)}, status=400)
