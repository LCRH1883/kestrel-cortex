"""Moving one evidence item: to another case or the Inbox, or between areas of this case (evidence, court
documents, correspondence)."""

from django.shortcuts import get_object_or_404
from django.views.decorators.cache import never_cache
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import copies, placement, scope

from . import grants, move


@never_cache
@api_view(["GET", "POST"])
def evidence_move(request: Request, code: str, label: str) -> Response:
    """POST {to: <case code> | "inbox", reason}. Returns {label, to, kept}, with ``new_label``
    in another case, or ``released`` and ``not_released`` (why it can't be filed elsewhere yet) in the Inbox."""
    proceeding = get_object_or_404(Proceeding, code=code)
    item = scope.item_or_404(proceeding, label)
    data = request.data if isinstance(request.data, dict) else {}
    try:
        if request.method == "GET":
            return Response(move.preview(proceeding, item, request.query_params.get("to", ""), request.user))
        if "preview" in data and not isinstance(data["preview"], str):
            return Response({"detail": "Invalid filing preview."}, status=400)
        return Response(move.move_item(proceeding, item, to=str(data.get("to") or ""), reason=data.get("reason") or "",
                                       user=request.user, preview_token=data.get("preview")))
    except (move.MoveError, grants.GrantChangeError) as exc:
        return Response({"detail": str(exc)}, status=400)


@api_view(["PATCH"])
def evidence_placement(request: Request, code: str, label: str) -> Response:
    """PATCH {placed_in: <area> | ""}: where the item belongs in this case ("" = the evidence list)."""
    proceeding = get_object_or_404(Proceeding, code=code)
    item = scope.item_or_404(proceeding, label)
    data = request.data if isinstance(request.data, dict) else {}
    try:
        area = placement.place(proceeding, item, str(data.get("placed_in") or ""), user=request.user)
    except ValueError as exc:
        return Response({"detail": str(exc)}, status=400)
    return Response({"label": item.label, "placed_in": area})


@api_view(["POST"])
def mark_as_evidence(request: Request, code: str, label: str) -> Response:
    """POST {version?, acquisition_id?}: copy a court document or a letter into Evidence.
    The original stays as it is. Returns {label} of the evidence copy."""
    proceeding = get_object_or_404(Proceeding, code=code)
    item = scope.item_or_404(proceeding, label)
    if not item.area:
        return Response({"detail": f"{item.label} is already evidence."}, status=400)
    data = request.data if isinstance(request.data, dict) else {}
    visible = scope.visible_versions(proceeding, item).order_by("number")
    number = data.get("version")
    version = visible.filter(number=number).first() if number else visible.last()
    if version is None:
        return Response({"detail": "No such version."}, status=404)
    acquisition_id = None
    if "acquisition_id" in data:
        acquisition_id = serializers.IntegerField(min_value=1, max_value=2**63 - 1).run_validation(data["acquisition_id"])
    try:
        copy = copies.evidence_copy(item, user=request.user, proceeding=proceeding, version=version,
                                    acquisition_id=acquisition_id)
    except copies.CopyProvenanceUnavailable:
        return Response({"detail": "The selected copy could not be recorded. Try again."}, status=503)
    return Response({"label": copy.label, "copied_from": item.label, "copied_from_version": version.number},
                    status=201)
