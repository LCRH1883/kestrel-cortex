"""POST claim order: a full new order (drag) or one step up or down."""

from django.shortcuts import get_object_or_404
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from . import claim_order
from .models import Proceeding


@api_view(["POST"])
def claims_order(request: Request, code: str) -> Response:
    """POST {local_ids: [...]} sets the order; or {local_id, move: "up"|"down"} moves one claim one place."""
    proceeding = get_object_or_404(Proceeding, code=code)
    data = request.data if isinstance(request.data, dict) else {}
    try:
        if "move" in data:
            if data.get("move") not in ("up", "down"):
                return Response({"detail": "move must be up or down."}, status=400)
            order = claim_order.move(proceeding, str(data.get("local_id") or ""), -1 if data["move"] == "up" else 1)
        else:
            order = claim_order.set_order(proceeding, data.get("local_ids"))
    except claim_order.OrderError as exc:
        return Response({"detail": str(exc)}, status=400)
    return Response({"order": order})
