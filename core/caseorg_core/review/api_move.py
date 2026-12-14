"""Moving one evidence item: to another case or the Inbox, or between areas of this case (evidence, court
documents, correspondence)."""

from django.shortcuts import get_object_or_404
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import copies, placement, scope

from . import grants, move


@api_view(["POST"])
def evidence_move(request: Request, code: str, label: str) -> Response:
    """POST {to: <case code> | "inbox", reason}. Returns {label, to, kept}."""
    proceeding = get_object_or_404(Proceeding, code=code)
    item = scope.item_or_404(proceeding, label)
    data = request.data if isinstance(request.data, dict) else {}
    try:
        return Response(move.move_item(proceeding, item, to=str(data.get("to") or ""), reason=data.get("reason") or "",
                                       user=request.user))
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
    """POST {version?}: copy a court document or a letter into Evidence (a new EV- item that says where it came from).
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
    copy = copies.evidence_copy(item, user=request.user, proceeding=proceeding, version=version)
    return Response({"label": copy.label, "copied_from": item.label, "copied_from_version": version.number},
                    status=201)
