"""Audio and video evidence: the transcript under the player (plan CF8). Scoped to the proceeding in the URL."""

from django.http import Http404
from django.shortcuts import get_object_or_404
from django.views.decorators.cache import never_cache
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding
from caseorg_core.review import policy

from . import media_peaks, media_transcribe, scope, volumes


class StartIn(serializers.Serializer):
    language = serializers.CharField(max_length=35, required=False, allow_blank=True, default="")
    model = serializers.CharField(max_length=40, required=False, allow_blank=True, default="")


class EditIn(serializers.Serializer):
    segment = serializers.IntegerField(min_value=0)
    word = serializers.IntegerField(min_value=0)
    text = serializers.CharField(max_length=200, allow_blank=True, trim_whitespace=False)


class ReviewIn(serializers.Serializer):
    status = serializers.ChoiceField(["checked", "candidate"], required=False)
    edit = EditIn(required=False)


def _recording(request: Request, code: str, label: str, number: int):
    proceeding = get_object_or_404(Proceeding, code=code)
    version = scope.version_or_404(proceeding, label, number)
    if not policy.decide(request.user, proceeding, version=version, destination=policy.UI).allowed:
        raise Http404
    if version.kind not in media_transcribe.MEDIA_KINDS:
        raise Http404("Not a recording")
    return proceeding, version


@never_cache
@api_view(["GET", "POST"])
def version_peaks(request: Request, code: str, label: str, number: int) -> Response:
    """GET: how loud the recording is over time {state, reason, per_second, duration_s, peaks}. POST: draw it, or try
    again (see ``media_peaks``)."""
    proceeding, version = _recording(request, code, label, number)
    if request.method == "POST":
        try:
            media_peaks.start(proceeding, version, request.user)
        except volumes.VolumeOffline as exc:
            return Response(volumes.offline_payload(exc), status=exc.status_code)
        return Response(media_peaks.payload(proceeding, version), status=202)
    return Response(media_peaks.payload(proceeding, version))


@never_cache
@api_view(["GET", "POST", "PATCH", "DELETE"])
def version_transcript(request: Request, code: str, label: str, number: int) -> Response:
    """GET: {engine_available, job, transcript}. POST {language?, model?}: start a transcript on this machine.
    PATCH {status: checked|candidate} marks the transcript checked (or not); PATCH {edit: {segment, word, text}}
    corrects one word as an overlay (blank text puts back what was heard). DELETE stops the run that is going on;
    the next start goes on from there."""
    proceeding, version = _recording(request, code, label, number)
    if request.method == "DELETE":
        try:
            media_transcribe.cancel(version, proceeding)
        except media_transcribe.TranscribeError as exc:
            return Response({"detail": str(exc)}, status=exc.status)
        return Response(media_transcribe.payload(proceeding, version))
    if request.method == "PATCH":
        form = ReviewIn(data=request.data)
        form.is_valid(raise_exception=True)
        t = media_transcribe.latest(version)
        if t is None:
            return Response({"detail": "There is no transcript to check yet."}, status=404)
        try:
            if "edit" in form.validated_data:
                e = form.validated_data["edit"]
                media_transcribe.edit_word(t, e["segment"], e["word"], e["text"])
            if "status" in form.validated_data:
                media_transcribe.set_checked(t, request.user, form.validated_data["status"] == "checked")
        except media_transcribe.TranscribeError as exc:
            return Response({"detail": str(exc)}, status=exc.status)
        return Response(media_transcribe.payload(proceeding, version))
    if request.method == "POST":
        form = StartIn(data=request.data)
        form.is_valid(raise_exception=True)
        try:
            media_transcribe.start(proceeding=proceeding, version=version, user=request.user,
                                   language=form.validated_data["language"],
                                   model=form.validated_data["model"] or None)
        except media_transcribe.TranscribeError as exc:
            return Response({"detail": str(exc)}, status=exc.status)
        return Response(media_transcribe.payload(proceeding, version), status=202)
    return Response(media_transcribe.payload(proceeding, version))
