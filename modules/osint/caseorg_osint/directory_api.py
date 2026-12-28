"""Read-only source directory. Grouping uses only metadata already in this investigation."""

from django.views.decorators.cache import never_cache
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.response import Response

from .api import _investigation
from .assessment_models import SourceAssessment
from .directory_service import directory_page


class DirectoryFields(serializers.Serializer):
    by = serializers.ChoiceField(choices=("publisher", "website"), default="publisher")
    q = serializers.CharField(max_length=160, allow_blank=True, default="")
    filter = serializers.ChoiceField(
        choices=("all", "captures", "bookmarks", "uncaptured", *SourceAssessment.Rating.values), default="all",
    )
    page = serializers.IntegerField(min_value=1, max_value=1_000_000, default=1)
    group = serializers.RegexField(r"^[a-f0-9]{64}$", required=False)
    series = serializers.UUIDField(required=False)
    bookmark = serializers.IntegerField(min_value=1, max_value=2**63 - 1, required=False)

    def validate(self, attrs):
        if sum(key in attrs for key in ("group", "series", "bookmark")) > 1:
            raise serializers.ValidationError("Choose one source, version history or bookmark.")
        return attrs


@never_cache
@api_view(["GET"])
def sources(request, investigation_id):
    inv = _investigation(request.user, investigation_id)
    fields = DirectoryFields(data=request.query_params)
    fields.is_valid(raise_exception=True)
    return Response(directory_page(inv, request.user, fields.validated_data))
