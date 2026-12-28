"""Analyst annotations never change machine text or original time ranges."""
from html import escape

from django.db import transaction
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.views.decorators.cache import never_cache
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.response import Response

from .analyst_models import LineReview
from .api import _investigation
from .documents import scope
from .transcription_models import TranscriptLine, Transcription


class Edit(serializers.Serializer):
    speaker = serializers.CharField(max_length=100, allow_blank=True)
    correction = serializers.CharField(max_length=4000, allow_blank=True)
    revision = serializers.IntegerField(min_value=0)


@never_cache
@api_view(["POST"])
@transaction.atomic
def review(request, investigation_id, source_id, line_id):
    inv = _investigation(request.user, investigation_id, lock=True)
    source = scope.original(source_id, inv, request.user, lock=True)
    line = get_object_or_404(TranscriptLine, transcription__acquisition=source, pk=line_id)
    form = Edit(data=request.data)
    form.is_valid(raise_exception=True)
    fields = form.validated_data
    with scope.verified_stream(source, recent=True):
        current = LineReview.objects.filter(line=line).first()
        if fields["revision"] != (current.revision if current else 0):
            return Response({"detail": "This line changed. Reopen it before saving."}, status=409)
        fields["revision"] += 1
        LineReview.objects.update_or_create(line=line, defaults=fields)
    return Response(fields)


def timestamp(ms, fmt):
    seconds, fraction = divmod(ms, 1000)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    sep = "," if fmt == "srt" else "."
    return f"{hours:02}:{minutes:02}:{seconds:02}{sep}{fraction:03}"


@never_cache
@api_view(["GET"])
def export(request, investigation_id, source_id, reading_id):
    inv = _investigation(request.user, investigation_id)
    source = scope.original(source_id, inv, request.user)
    reading = get_object_or_404(Transcription, pk=reading_id, acquisition=source)
    fmt = serializers.ChoiceField(choices=["txt", "srt", "vtt"]).run_validation(request.GET.get("type"))
    machine = request.GET.get("original") == "1"
    with scope.verified_stream(source, recent=True):
        out = ["WEBVTT\n\n"] if fmt == "vtt" else []
        if fmt == "txt":
            out.append(f"{source.filename} · SHA-256 {source.sha256}\n{reading.model_name} · "
                       f"{'Machine text' if machine else 'Machine text with analyst edits'} · {reading.job.state}\n\n")
        for row in reading.lines.select_related("review").order_by("number").iterator():
            edit = None if machine else getattr(row, "review", None)
            who = f"{edit.speaker}: " if edit and edit.speaker else ""
            text = who + (edit.correction if edit and edit.correction else row.text)
            span = f"{timestamp(row.start, fmt)} --> {timestamp(row.end, fmt)}"
            if fmt == "txt":
                out.append(f"{span}\n{text}\n\n")
            else:
                clean = escape(" ".join(text.split()), quote=False)
                out.append(f"{row.number}\n{span}\n{clean}\n\n")
    response = HttpResponse("".join(out), content_type="text/vtt; charset=utf-8" if fmt == "vtt" else "text/plain; charset=utf-8")
    label = "machine" if machine else "annotated"
    response["Content-Disposition"] = f'attachment; filename="transcript-{reading.pk}-{label}.{fmt}"'
    return response
