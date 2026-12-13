"""Deleting cases: move one to the Trash, list the Trash, restore a case, or erase one for good."""

from django.http import Http404
from django.shortcuts import get_object_or_404
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from . import trash
from .models import Proceeding


def _data(request: Request) -> dict:
    return request.data if isinstance(request.data, dict) else {}


def _trashed(code: str) -> Proceeding:
    proceeding = trash.trashed_case(code)
    if proceeding is None:
        raise Http404("No such case in the Trash")
    return proceeding


@api_view(["POST"])
def case_move_to_trash(request: Request, code: str) -> Response:
    """POST {reason?}: move the case to the Trash (hidden everywhere until restored)."""
    proceeding = get_object_or_404(Proceeding, code=code)
    try:
        trash.trash(proceeding, reason=_data(request).get("reason") or "", user=request.user)
    except trash.CaseTrashError as exc:
        return Response({"detail": str(exc)}, status=400)
    return Response({"code": proceeding.code})


@api_view(["GET"])
def case_trash_list(request: Request) -> Response:
    rows = [
        {
            "code": p.code,
            "label": p.display_label,
            "court_file_number": p.court_file_number,
            "trashed_at": p.trashed_at,
            "reason": p.trash_reason,
        }
        for p in trash.trashed()
    ]
    return Response(rows)


@api_view(["POST"])
def case_trash_restore(request: Request, code: str) -> Response:
    proceeding = trash.restore(_trashed(code), user=request.user)
    return Response({"code": proceeding.code})


def _backup(user):
    from caseorg_core.platform import backups
    from caseorg_core.platform.models import BackupRecord

    return lambda: backups.create_backup(trigger=BackupRecord.Trigger.BEFORE_ERASE, user=user)


@api_view(["GET", "POST"])
def case_trash_erase(request: Request, code: str) -> Response:
    """GET: what erasing would remove. POST {confirm: <case name>}: back up, then erase it for good."""
    proceeding = _trashed(code)
    try:
        if request.method == "GET":
            return Response(trash.preview(proceeding))
        return Response(trash.erase(proceeding, confirm=_data(request).get("confirm") or "", user=request.user,
                                    backup=_backup(request.user)))
    except trash.CaseTrashError as exc:
        return Response({"detail": str(exc)}, status=400)
