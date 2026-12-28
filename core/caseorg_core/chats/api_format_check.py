"""Check how a chosen chat export would be read. Nothing is imported, stored or logged."""

from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import MultiPartParser
from rest_framework.request import Request
from rest_framework.response import Response

from .services.format_check import check


@api_view(["POST"])
@parser_classes([MultiPartParser])
def check_format(request: Request) -> Response:
    upload = request.FILES.get("file")
    if upload is None:
        return Response({"detail": "Choose a file to check."}, status=400)
    return Response(check(upload), headers={"Cache-Control": "private, no-store"})
