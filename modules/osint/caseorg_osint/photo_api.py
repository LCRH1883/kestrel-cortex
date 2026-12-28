"""Show the camera, date and position stored inside a preserved image."""

import json
from pathlib import Path
import subprocess

from django.http import Http404
from django.views.decorators.cache import never_cache
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.response import Response

from .api import _investigation
from .documents import scope
from .original_models import Acquisition
from .read_original import run_reader

TYPES = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".webp", ".heic", ".heif", ".hif"}


@never_cache
@api_view(["GET"])
def photo_details(request, investigation_id, source_id):
    source = scope.original(source_id, _investigation(request.user, investigation_id), request.user)
    if source.kind != Acquisition.Kind.FILE or Path(source.filename).suffix.lower() not in TYPES:
        raise Http404
    with scope.verified_stream(source) as stream:
        try:
            return Response(json.loads(run_reader("photo_reading", timeout=8, stdin=stream)))
        except (ValueError, OSError, subprocess.SubprocessError) as exc:
            raise serializers.ValidationError("The details stored in this image could not be read.") from exc
