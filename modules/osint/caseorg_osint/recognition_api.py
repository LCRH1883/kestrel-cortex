"""Start, follow and stop text recognition for a whole file."""

from datetime import timedelta
from pathlib import Path

from django.db import transaction
from django.http import Http404
from django.utils import timezone
from django.views.decorators.cache import never_cache
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.response import Response

from .api import _investigation
from .documents import scope
from .original_models import Acquisition
from .recognition import MAX_PAGES, start
from .recognition_models import TextRecognition

TYPES = {".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".webp"}
# Longer than a queued job plus its redelivery.
STALLED = timedelta(minutes=4)
State = TextRecognition.State


class Action(serializers.Serializer):
    action = serializers.ChoiceField(choices=("start", "stop"))


def _progress(row):
    if row is None:
        return {"state": "none"}
    stalled = row.state == State.RUNNING and timezone.now() - row.updated_at > STALLED
    return {"state": "stalled" if stalled else row.state, "page_count": row.page_count, "done": row.next_page - 1,
            "with_text": row.with_text, "blank": row.blank, "failed": row.failed,
            "limited": bool(row.page_count and row.page_count > MAX_PAGES)}


@never_cache
@api_view(["GET", "POST"])
@transaction.atomic
def file_text(request, investigation_id, source_id):
    writing = request.method == "POST"
    inv = _investigation(request.user, investigation_id, lock=writing)
    source = scope.original(source_id, inv, request.user, lock=writing)
    if source.kind != Acquisition.Kind.FILE or Path(source.filename).suffix.lower() not in TYPES:
        raise Http404
    rows = TextRecognition.objects.filter(acquisition=source)
    if not writing:
        return Response(_progress(rows.first()))
    form = Action(data=request.data)
    form.is_valid(raise_exception=True)
    if form.validated_data["action"] == "stop":
        rows.filter(state=State.RUNNING).update(state=State.STOPPED, updated_at=timezone.now())
        return Response(_progress(rows.first()))
    row = rows.first()
    if row and _progress(row)["state"] == State.RUNNING:
        return Response(_progress(row))
    return Response(_progress(start(inv, request.user, source)), status=202)
