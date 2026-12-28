"""Case stages API: list and customise the board's lanes, and move a case to a stage."""

from django.shortcuts import get_object_or_404
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from . import stages as svc
from .models import CaseStage, Proceeding


def _data(request: Request) -> dict:
    return request.data if isinstance(request.data, dict) else {}


@api_view(["GET", "POST"])
def case_stages(request: Request) -> Response:
    """GET: every stage, hidden ones too, in board order. POST {name}: add a stage at the end."""
    if request.method == "GET":
        return Response(svc.list_stages())
    try:
        stage = svc.add_stage(_data(request).get("name"), request.user)
    except svc.StageError as exc:
        return Response({"detail": str(exc)}, status=400)
    return Response(svc.stage_payload(stage), status=201)


@api_view(["PATCH"])
def case_stage_detail(request: Request, stage_id: int) -> Response:
    """PATCH {name?, hidden?}: rename, hide or show a stage."""
    stage = get_object_or_404(CaseStage, pk=stage_id)
    try:
        stage = svc.update_stage(stage, _data(request), request.user)
    except svc.StageError as exc:
        return Response({"detail": str(exc)}, status=400)
    return Response(svc.stage_payload(stage))


@api_view(["POST"])
def case_stages_order(request: Request) -> Response:
    """POST {ids: [...]}: every stage id once, in the new order."""
    try:
        return Response(svc.reorder(_data(request).get("ids"), request.user))
    except svc.StageError as exc:
        return Response({"detail": str(exc)}, status=400)


@api_view(["POST"])
def proceeding_stage(request: Request, code: str) -> Response:
    """POST {stage: id | null}: move the case to a stage. Only the stage changes; the move is in the activity log."""
    proceeding = get_object_or_404(Proceeding, code=code)
    try:
        proceeding = svc.move_case(proceeding, _data(request).get("stage"), request.user)
    except svc.StageError as exc:
        return Response({"detail": str(exc)}, status=400)
    return Response({"code": proceeding.code, "stage": proceeding.stage_id,
                     "stage_name": proceeding.stage.name if proceeding.stage_id else ""})
