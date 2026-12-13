"""Compare two chats of a case (plan §9): ``GET proceedings/<code>/chats/compare?a=<label>&b=<label>`` with optional
``offset`` (seconds, B's clock minus A's; leave it out to use the proposed one) and ``tolerance`` (seconds). With
``report=csv`` the answer is the discrepancy report. Both chats are resolved among the chats the case can see."""

from __future__ import annotations

from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding

from .api import latest_source
from .services import compare_load


def _int(raw, default=None, lo=None, hi=None):
    if raw in (None, ""):
        return default
    try:
        n = int(raw)
    except ValueError:
        raise compare_load.CompareError("Numbers only for the offset and tolerance.") from None
    if (lo is not None and n < lo) or (hi is not None and n > hi):
        raise compare_load.CompareError("The offset or tolerance is out of range.")
    return n


@api_view(["GET"])
def chat_compare(request: Request, code: str):
    proceeding = get_object_or_404(Proceeding, code=code)
    qp = request.query_params
    la, lb = qp.get("a", ""), qp.get("b", "")
    if not la or not lb or la == lb:
        return Response({"detail": "Choose two different chats."}, status=400)
    a, b = latest_source(proceeding, la), latest_source(proceeding, lb)
    try:
        result = compare_load.run(proceeding, a, b,
                                  offset=_int(qp.get("offset"), None, -14 * 86400, 14 * 86400),
                                  tolerance=_int(qp.get("tolerance"), 120, 0, 86400))
        compare_load.check_snapshot(result, qp.get("snapshot"))
    except compare_load.ComparisonChanged as exc:
        return Response({"detail": str(exc)}, status=409)
    except compare_load.CompareError as exc:
        return Response({"detail": str(exc)}, status=400)
    if qp.get("report") == "csv":
        resp = HttpResponse(compare_load.report_csv(result), content_type="text/csv; charset=utf-8")
        resp["Content-Disposition"] = f'attachment; filename="comparison-{la}-{lb}.csv"'
        return resp
    return Response(result)
