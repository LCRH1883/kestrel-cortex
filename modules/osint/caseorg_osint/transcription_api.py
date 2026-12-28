"""Local speech models and paginated, time-coded readings of scoped recordings."""

from django.db import transaction
from django.db.models import F, Q
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.views.decorators.cache import never_cache
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.response import Response

from . import speech_models, transcription
from .api import _investigation
from .documents import scope
from .original_models import Acquisition
from .recordings import MAX_MOMENT, media_type
from .transcription_models import TranscriptLine, Transcription, TranscriptionJob, stop_jobs

PAGE_SIZE = 60
State = TranscriptionJob.State
# Whisper multilingual tokens in the two pinned models (no large-v3 Cantonese token).
LANGUAGES = (
    "en ko af am ar as az ba be bg bn bo br bs ca cs cy da de el es et eu fa fi fo fr gl gu ha haw he hi hr ht "
    "hu hy id is it ja jw ka kk km kn la lb ln lo lt lv mg mi mk ml mn mr ms mt my ne nl nn no oc pa pl ps pt "
    "ro ru sa sd si sk sl sn so sq sr su sv sw ta te tg th tk tl tr tt uk ur uz vi yi yo zh"
).split()


class ModelAction(serializers.Serializer):
    action = serializers.ChoiceField(choices=("download", "pause"))
    model = serializers.ChoiceField(choices=tuple(speech_models.MODELS))


@never_cache
@api_view(["GET", "POST"])
def models(request):
    if request.method == "POST":
        form = ModelAction(data=request.data)
        form.is_valid(raise_exception=True)
        fields = form.validated_data
        if fields["action"] == "pause":
            speech_models.pause(fields["model"])
        else:
            speech_models.request_download(fields["model"])
    return Response({"models": [speech_models.status(name) for name in speech_models.MODELS], "languages": LANGUAGES})


class Start(serializers.Serializer):
    action = serializers.ChoiceField(choices=("start",))
    model = serializers.ChoiceField(choices=tuple(speech_models.MODELS))
    language = serializers.ChoiceField(choices=LANGUAGES, allow_blank=True, default="")


class Stop(serializers.Serializer):
    action = serializers.ChoiceField(choices=("stop",))
    reading = serializers.IntegerField(min_value=1, max_value=2**63 - 1)
    run = serializers.UUIDField()


class Query(serializers.Serializer):
    reading = serializers.IntegerField(min_value=1, max_value=2**63 - 1, required=False)
    line = serializers.IntegerField(min_value=1, max_value=2**63 - 1, required=False)
    at = serializers.IntegerField(min_value=0, max_value=MAX_MOMENT, required=False)
    page = serializers.IntegerField(min_value=1, max_value=2**31 - 1, default=1)
    q = serializers.CharField(max_length=160, allow_blank=True, default="")


def _summary(row):
    job = row.job
    return {"id": row.pk, "model": row.model_name, "revision": row.revision, "language": row.language,
            "created_at": row.created_at, "state": "stalled" if transcription.stalled(job) else job.state,
            "run": job.run, "detected": job.detected, "line_count": job.line_count, "error": job.error,
            "done_ms": job.done_ms, "total_ms": job.total_ms}


def _page(source, *, reading=None, line=None, page=1, q="", at=None):
    rows = Transcription.objects.filter(acquisition=source).select_related("job").order_by("-pk")
    readings = [_summary(row) for row in rows]
    if line is not None:
        target = get_object_or_404(TranscriptLine, transcription__acquisition=source, pk=line)
        reading = target.transcription_id
        page, q = 1 + (target.number - 1) // PAGE_SIZE, ""
    if reading is None and readings:
        reading = next((row["id"] for row in readings if row["state"] == State.RUNNING), readings[0]["id"])
    selected = next((row for row in readings if row["id"] == reading), None)
    lines, total, next_ms = [], 0, None
    if reading is not None:
        if not selected:
            raise Http404
        with scope.verified_stream(source, recent=True):
            matches = TranscriptLine.objects.filter(transcription_id=reading, number__lte=selected["line_count"])
            if q:
                matches = matches.filter(Q(text__icontains=q) | Q(review__speaker__icontains=q) |
                                         Q(review__correction__icontains=q))
            elif line is None and at is not None:
                # Playback can seek straight across several pages, including an interval of silence.
                number = matches.filter(start__lte=at).order_by("-number").values_list("number", flat=True).first()
                page = 1 + ((number or 1) - 1) // PAGE_SIZE
            total = matches.count() if q else selected["line_count"]
            page = min(page, max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE))
            offset = (page - 1) * PAGE_SIZE
            fields = matches.order_by("number").values(
                "id", "number", "start", "end", "text", speaker=F("review__speaker"),
                correction=F("review__correction"), revision=F("review__revision"))
            lines = list(fields[offset:offset + PAGE_SIZE + 1])
            if len(lines) > PAGE_SIZE:
                next_ms = lines.pop()["start"]
    return {"readings": readings, "selected": reading, "lines": lines, "page": page, "page_size": PAGE_SIZE,
            "total": total, "next_ms": next_ms}


def change_reading(source, user, data):
    stopping = isinstance(data, dict) and data.get("action") == "stop"
    form = Stop(data=data) if stopping else Start(data=data)
    form.is_valid(raise_exception=True)
    fields = form.validated_data
    if stopping:
        row = get_object_or_404(Transcription, acquisition=source, pk=fields["reading"])
        stop_jobs(transcription=row, run=fields["run"])
        return Response(_page(source, reading=row.pk))
    name, language = fields["model"], fields["language"]
    if not speech_models.installed(name):
        raise serializers.ValidationError({"model": "Download and verify this speech model before transcribing."})
    running = TranscriptionJob.objects.filter(transcription__acquisition=source, state=State.RUNNING)
    for job in running.select_related("transcription"):
        if transcription.stalled(job):
            stop_jobs(transcription=job.transcription, run=job.run)
        elif (job.transcription.model_name, job.transcription.language) != (name, language):
            raise serializers.ValidationError({"model": "Stop the current transcript before starting another."})
    with scope.verified_stream(source, recent=True):
        job, queued = transcription.start(source, user, name, language)
    return Response(_page(source, reading=job.pk), status=202 if queued else 200)


@never_cache
@api_view(["GET", "POST"])
@transaction.atomic
def transcript(request, investigation_id, source_id):
    writing = request.method == "POST"
    inv = _investigation(request.user, investigation_id, lock=writing)
    source = scope.original(source_id, inv, request.user, lock=writing)
    if source.kind != Acquisition.Kind.FILE or not media_type(source.filename):
        raise Http404
    if writing:
        return change_reading(source, request.user, request.data)
    form = Query(data=request.query_params)
    form.is_valid(raise_exception=True)
    return Response(_page(source, **form.validated_data))
