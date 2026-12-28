"""Reviewer-selected redaction preview and copy creation."""

import math

from django.http import HttpResponse
from django.views.decorators.cache import never_cache
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.response import Response

from caseorg_core.documents import scope

from . import redaction, services
from .api import _error, _proceeding


class RectangleForm(serializers.Serializer):
    page = serializers.IntegerField(min_value=1)
    x = serializers.FloatField(min_value=0, max_value=1)
    y = serializers.FloatField(min_value=0, max_value=1)
    width = serializers.FloatField(min_value=0, max_value=1)
    height = serializers.FloatField(min_value=0, max_value=1)

    def validate(self, attrs):
        x, y, width, height = (attrs[key] for key in ("x", "y", "width", "height"))
        if (not all(math.isfinite(n) for n in (x, y, width, height))
                or not width or not height or x + width > 1 or y + height > 1):
            raise serializers.ValidationError("Each redaction must cover an area within the page.")
        return attrs


class RedactedCopyForm(serializers.Serializer):
    version = serializers.IntegerField(min_value=1)
    rectangles = RectangleForm(many=True, allow_empty=False, max_length=500)


@never_cache
@api_view(["GET"])
def preview_page(request, code, label, version, page):
    proceeding = _proceeding(code)
    source = scope.version_or_404(proceeding, label, version)
    try:
        image, count = redaction.preview(request.user, proceeding, source, page)
    except services.ProductionError as exc:
        return _error(exc)
    return HttpResponse(image, content_type="image/png", headers={"X-Page-Count": str(count)})


@api_view(["POST"])
def create_copy(request, code, label):
    proceeding = _proceeding(code)
    form = RedactedCopyForm(data=request.data)
    form.is_valid(raise_exception=True)
    source = scope.version_or_404(proceeding, label, form.validated_data["version"])
    try:
        copy = redaction.create_copy(request.user, proceeding, source, form.validated_data["rectangles"])
    except services.ProductionError as exc:
        return _error(exc)
    return Response({"version": copy.number, "source_version": source.number}, status=201)
