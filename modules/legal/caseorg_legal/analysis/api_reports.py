"""Reports (Print & share → Reports): preview and choices. Making a report uses ``POST exports`` with a report kind.

``POST reports/preview`` (kind, audience, filters, options) → the first page as safe HTML, the row count, how many
records the audience leaves out (shown in the app only) and how many undated events a date range leaves out.
Nothing is stored. ``GET reports/options`` → the people who take part in this proceeding's events.
"""

from rest_framework.decorators import api_view
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding

from .services import reports
from .services.common import AnalysisError

NOT_FOUND = {"detail": "No such record in this proceeding."}


@api_view(["POST"])
def report_preview(request, code):
    proceeding = Proceeding.objects.filter(code=code).first()
    if proceeding is None:
        return Response(NOT_FOUND, status=404)
    try:
        return Response(reports.preview(proceeding, request.user, request.data))
    except AnalysisError as exc:
        if exc.status == 404:
            return Response(NOT_FOUND, status=404)
        return Response({"detail": str(exc), "code": exc.code}, status=exc.status)


@api_view(["GET"])
def report_options(request, code):
    proceeding = Proceeding.objects.filter(code=code).first()
    if proceeding is None:
        return Response(NOT_FOUND, status=404)
    return Response({
        "kinds": [{"value": k, "label": reports.REPORT_LABELS[k], "formats": list(f)}
                  for k, f in reports.REPORT_KINDS.items()],
        "people": reports.people_options(proceeding),
    })
