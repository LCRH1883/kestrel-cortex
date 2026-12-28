"""Settings → Diagnostics: files with a problem, and where each is used."""

from rest_framework.decorators import api_view
from rest_framework.exceptions import PermissionDenied
from rest_framework.request import Request
from rest_framework.response import Response

from . import file_problems


@api_view(["GET"])
def file_problem_list(request: Request) -> Response:
    if not request.user.is_staff:
        raise PermissionDenied("Only staff can see diagnostics.")
    return Response(file_problems.listing(request.user))
