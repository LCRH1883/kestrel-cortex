"""Transcripts of a chat's voice notes (plan C7f), and the speech models on this machine.

- ``GET  proceedings/<code>/chats/<label>/transcripts`` the transcript shown for each file, what is still missing,
  the newest run with its progress and the files it skipped.
- ``POST .../transcripts/start`` {media_ids?, include_video?, language?, model?, again?} queues a run (202): every
  voice note without a transcript, or exactly the files chosen. Videos only when asked.
- ``POST .../transcripts/cancel`` asks the run to stop.
- ``GET  .../transcripts/<id>`` one transcript with its review log.
- ``POST .../transcripts/<id>/text`` {text, checked?} corrects it (the machine's text is kept beside it).
- ``POST .../transcripts/<id>/decide`` {status: checked | rejected | candidate}.
- ``GET  settings/speech-models`` the models offered, the models folder, what is installed.
- ``POST settings/speech-models/<name>/download | cancel | check | remove``; ``check`` takes a model that was copied
  into the folder by hand into use.

The chat is resolved through api._source (documents.scope) and a transcript only through that chat's files, so a
proceeding that cannot see the chat gets 404 and nothing else. Sound is only ever given to the model on this
machine, and review.policy is asked (destination ``local_ai``) before a run starts and before every file.
"""

from __future__ import annotations

from django.http import Http404
from rest_framework import serializers
from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import JSONParser
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core import audit
from caseorg_core.audit import actions

from .api import _source
from .models import ChatTranscript
from .services import speech_models, transcribe_job, transcripts, visible


class StartIn(serializers.Serializer):
    media_ids = serializers.ListField(child=serializers.IntegerField(min_value=1), required=False, default=list,
                                      max_length=transcribe_job.MAX_CHOSEN)
    include_video = serializers.BooleanField(required=False, default=False)
    again = serializers.BooleanField(required=False, default=False)
    language = serializers.CharField(max_length=35, required=False, allow_blank=True, default="")
    model = serializers.CharField(max_length=40, required=False, allow_blank=True, default="")


class TextIn(serializers.Serializer):
    text = serializers.CharField(max_length=transcripts.MAX_TEXT, trim_whitespace=True)
    checked = serializers.BooleanField(required=False, default=False)


class DecideIn(serializers.Serializer):
    status = serializers.ChoiceField(choices=ChatTranscript.Status.values)


def _error(exc) -> Response:
    return Response({"detail": str(exc)}, status=exc.status)


def _transcript(code: str, label: str, transcript_id: int, request: Request) -> ChatTranscript:
    proceeding, source = _source(code, label, request)
    found = ChatTranscript.objects.filter(id=transcript_id, media__in=visible.media(proceeding).filter(source=source)).first()
    if found is None:
        raise Http404("No such transcript in this chat")
    return found


@api_view(["GET"])
def chat_transcripts(request: Request, code: str, label: str) -> Response:
    proceeding, source = _source(code, label, request)
    return Response(transcripts.listing(proceeding, source))


@api_view(["POST"])
@parser_classes([JSONParser])
def chat_transcripts_start(request: Request, code: str, label: str) -> Response:
    proceeding, source = _source(code, label, request)
    form = StartIn(data=request.data)
    form.is_valid(raise_exception=True)
    d = form.validated_data
    try:
        job = transcribe_job.start(proceeding=proceeding, source=source, user=request.user, media_ids=d["media_ids"],
                                   include_video=d["include_video"], language=d["language"],
                                   model=d["model"] or None, again=d["again"])
    except transcripts.TranscriptError as exc:
        return _error(exc)
    return Response(transcripts.job_out(job), status=202)


@api_view(["POST"])
def chat_transcripts_cancel(request: Request, code: str, label: str) -> Response:
    proceeding, source = _source(code, label, request)
    try:
        job = transcribe_job.cancel(proceeding, source)
    except transcripts.TranscriptError as exc:
        return _error(exc)
    return Response(transcripts.job_out(job))


@api_view(["GET"])
def chat_transcript(request: Request, code: str, label: str, transcript_id: int) -> Response:
    return Response(transcripts.detail(_transcript(code, label, transcript_id, request)))


@api_view(["POST"])
@parser_classes([JSONParser])
def chat_transcript_text(request: Request, code: str, label: str, transcript_id: int) -> Response:
    found = _transcript(code, label, transcript_id, request)
    form = TextIn(data=request.data)
    form.is_valid(raise_exception=True)
    try:
        row = transcripts.set_text(transcript_id=found.id, text=form.validated_data["text"], user=request.user,
                                   checked=form.validated_data["checked"])
    except transcripts.TranscriptError as exc:
        return _error(exc)
    return Response(transcripts.detail(row))


@api_view(["POST"])
@parser_classes([JSONParser])
def chat_transcript_decide(request: Request, code: str, label: str, transcript_id: int) -> Response:
    found = _transcript(code, label, transcript_id, request)
    form = DecideIn(data=request.data)
    form.is_valid(raise_exception=True)
    row = transcripts.decide(transcript_id=found.id, status=form.validated_data["status"], user=request.user)
    return Response(transcripts.detail(row))


# ------------------------------------------------------------------ speech models (Settings › Local AI › Speech)


@api_view(["GET"])
def speech_model_list(request: Request) -> Response:
    return Response(speech_models.listing())


@api_view(["POST"])
def speech_model_action(request: Request, name: str, action: str) -> Response:
    try:
        if action == "download":
            speech_models.start_download(name, request.user)
        elif action == "cancel":
            speech_models.cancel(name)
        elif action == "check":
            speech_models.adopt(name, request.user)
        elif action == "remove":
            speech_models.remove(name)
        else:
            raise Http404("No such action")
    except speech_models.ModelError as exc:
        return _error(exc)
    # One place for the four actions (remove and cancel have no user in the service).
    audit.record(request.user, actions.SETTINGS_SPEECH, target=("speech model", name, name), detail={"change": action})
    return Response(speech_models.listing(), status=202 if action == "download" else 200)
