from django.urls import path
from django.views.decorators.cache import never_cache
from rest_framework.decorators import api_view
from rest_framework.response import Response

from .api import _investigation
from .documents import scope
from .repeat_evidence import source_matches


@never_cache
@api_view(["GET"])
def repeated_sources(request, investigation_id, source_id):
    investigation = _investigation(request.user, investigation_id)
    source = scope.original(source_id, investigation, request.user)
    return Response({"matches": source_matches(source, investigation, request.user)})


urlpatterns = [
    path("investigations/<int:investigation_id>/originals/<int:source_id>/repeats", repeated_sources),
]
