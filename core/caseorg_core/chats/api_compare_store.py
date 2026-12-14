"""Saved comparisons, row reviews and checks inside one export (plan §9.1–9.2).

- ``GET  proceedings/<code>/chats/comparisons``: the saved comparisons of the case.
- ``POST proceedings/<code>/chats/comparisons``: compare now and keep it (``a``, ``b``, optional ``offset``,
  ``tolerance`` as for the on-request comparison, and ``note``).
- ``GET  …/comparisons/<id>?start=&limit=``: one saved comparison, its stored rows and their reviews.
- ``GET  …/comparisons/<id>/report``: its discrepancy report (CSV) with the review of each row.
- ``GET  …/comparisons/<id>/report-pdf?notes=0``: the same report as a PDF; ``notes=0`` leaves review notes out.
- ``POST …/comparisons/<id>/rows/<row>/review``: ``decision`` (confirmed, rejected, rematched), ``note`` and, for a
  match by hand, ``target_side`` and ``target_seq``.
- ``GET  proceedings/<code>/chats/<label>/integrity``: flags inside one chat.

Chats and comparisons are resolved among the chats the case can see; anything else is 404.
"""

from __future__ import annotations

from django.http import HttpResponse
from django.utils import timezone
from django.shortcuts import get_object_or_404
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding

from . import api
from .api_compare import _int
from .services import compare_load, compare_pdf, compare_store, integrity


@api_view(["GET", "POST"])
def comparisons(request: Request, code: str):
    proceeding = get_object_or_404(Proceeding, code=code)
    if request.method == "GET":
        return Response({"comparisons": compare_store.listing(proceeding)})
    body = request.data if isinstance(request.data, dict) else {}
    data = {**request.query_params.dict(), **{k: body[k] for k in body}}
    la, lb = str(data.get("a") or ""), str(data.get("b") or "")
    if not la or not lb or la == lb:
        return Response({"detail": "Choose two different chats."}, status=400)
    a, b = api.latest_source(proceeding, la), api.latest_source(proceeding, lb)
    try:
        saved = compare_store.save(proceeding, a, b, snapshot=data.get("snapshot"),
                                   note=str(data.get("note") or ""), user=request.user,
                                   offset=_int(_raw(data.get("offset")), None, -14 * 86400, 14 * 86400),
                                   tolerance=_int(_raw(data.get("tolerance")), 120, 0, 86400))
    except compare_load.ComparisonChanged as exc:
        return Response({"detail": str(exc)}, status=409)
    except compare_load.CompareError as exc:
        return Response({"detail": str(exc)}, status=400)
    return Response(compare_store.listing_one(saved), status=201)


def _raw(value):
    return None if value is None else str(value)


@api_view(["GET"])
def comparison(request: Request, code: str, comparison_id: int):
    proceeding = get_object_or_404(Proceeding, code=code)
    found = compare_store.get_or_404(proceeding, comparison_id)
    try:
        start = _int(request.query_params.get("start"), 0, 0, None)
        limit = _int(request.query_params.get("limit"), 500, 1, compare_store.MAX_PAGE)
    except compare_load.CompareError:
        return Response({"detail": "Numbers only for start and limit."}, status=400)
    return Response(compare_store.detail(proceeding, found, start=start, limit=limit))


@api_view(["GET"])
def comparison_report(request: Request, code: str, comparison_id: int):
    proceeding = get_object_or_404(Proceeding, code=code)
    found = compare_store.get_or_404(proceeding, comparison_id)
    result = compare_store.detail(proceeding, found)
    resp = HttpResponse(compare_load.report_csv(result), content_type="text/csv; charset=utf-8")
    resp["Content-Disposition"] = (f'attachment; filename="comparison-{found.id}-{result["a"]["label"]}-'
                                   f'{result["b"]["label"]}.csv"')
    return resp


@api_view(["GET"])
def comparison_report_pdf(request: Request, code: str, comparison_id: int):
    proceeding = get_object_or_404(Proceeding, code=code)
    found = compare_store.get_or_404(proceeding, comparison_id)
    result = compare_store.detail(proceeding, found)
    notes = request.query_params.get("notes", "1") != "0"
    try:
        body = compare_pdf.render(result, case_label=proceeding.label or proceeding.code, notes=notes,
                                  made_at=timezone.now())
    except compare_pdf.TooLong as exc:
        return Response({"detail": str(exc)}, status=400)
    resp = HttpResponse(body, content_type="application/pdf")
    resp["Content-Disposition"] = (f'attachment; filename="comparison-{found.id}-{result["a"]["label"]}-'
                                   f'{result["b"]["label"]}{"" if notes else "-no-notes"}.pdf"')
    return resp


@api_view(["POST"])
def comparison_review(request: Request, code: str, comparison_id: int, row_id: int):
    proceeding = get_object_or_404(Proceeding, code=code)
    found = compare_store.get_or_404(proceeding, comparison_id)
    d = request.data if isinstance(request.data, dict) else {}
    try:
        row = compare_store.add_review(
            proceeding, found, row_id, decision=str(d.get("decision") or ""), note=str(d.get("note") or ""),
            target_side=str(d.get("target_side") or ""), target_seq=_int(_raw(d.get("target_seq")), None, 1, None),
            target_sha256=str(d.get("target_sha256") or ""), user=request.user)
    except (compare_store.ReviewError, compare_load.CompareError) as exc:
        return Response({"detail": str(exc)}, status=400)
    return Response(row, status=201)


@api_view(["GET"])
def chat_integrity(request: Request, code: str, label: str):
    proceeding, source = api._source(code, label, request)
    run = api._run(source, request)
    if run is None:
        return Response({"detail": f"{label} has not been read yet."}, status=400)
    version = source.version
    return Response({"label": version.evidence_item.label, "version": version.number, "generation": run.generation,
                     **integrity.check(run.id)})
