"""People CSV for one case: download the parties, or upload a file to preview and then import it."""

from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from . import people_csv
from .models import Proceeding


@api_view(["GET"])
def export(request: Request, code: str) -> HttpResponse:
    proceeding = get_object_or_404(Proceeding, code=code)
    response = HttpResponse(people_csv.export_csv(proceeding), content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{proceeding.code}-people.csv"'
    return response


@api_view(["POST"])
def import_people(request: Request, code: str) -> Response:
    """POST {csv, apply?, review_key?}. A preview supplies a review_key for applying the same changes."""
    proceeding = get_object_or_404(Proceeding, code=code)
    data = request.data if isinstance(request.data, dict) else {}
    try:
        if data.get("apply") is True:
            return Response(people_csv.apply(proceeding, data.get("csv"), expected=data.get("review_key")))
        rows = people_csv.plan(proceeding, data.get("csv"))
        return Response({"rows": rows, "review_key": people_csv.review_key(proceeding, rows)})
    except people_csv.StalePreview as exc:
        return Response({"detail": str(exc)}, status=409)
    except people_csv.CsvError as exc:
        return Response({"detail": str(exc)}, status=400)
