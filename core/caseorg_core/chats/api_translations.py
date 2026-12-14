"""Translation layers of one chat (plan §8): a translated text beside each message, never instead of it.

- ``GET  proceedings/<code>/chats/<label>/translations`` the chat's layers with counts and the newest batch run.
- ``POST .../translations`` {target_language, method, ai_profile?} makes a layer (manual, local_ai or hosted_ai).
- ``GET  .../translations/<id>`` one layer; polled for the progress of its batch run.
- ``POST .../translations/<id>/start`` queues a batch run for the messages without a translation (202).
- ``POST .../translations/<id>/cancel`` asks the run to stop after the chunk it is on.
- ``GET  .../translations/<id>/messages?from=&to=`` the translations of those messages (at most 500), by number.
- ``POST .../translations/<id>/text`` {seq, text} types or replaces the translation of one message.
- ``POST .../translations/<id>/decide`` {status, from_seq?, to_seq?} approves (no range: every candidate, and the
  layer's transcript translations still to review) or rejects; answers {decided, messages, transcripts}.
- ``POST .../translations/import`` multipart {file, target_language, status?} stores an earlier translation file
  (a Purview ``_trans.html`` of a Teams chat) as evidence and makes a ``manual`` layer from it, matched by Teams
  message id; what could not be matched is listed (services/translation_import.py).

- ``GET  .../translations/<id>/transcripts`` the layer's translations of the chat's checked voice-note transcripts.
- ``POST .../translations/<id>/transcripts/<transcript>/text`` {text} types or replaces one.
- ``POST .../translations/<id>/transcripts/<transcript>/decide`` {status} approves or rejects one.

The chat is resolved through api._source (documents.scope) and a layer only through its chat and proceeding, so a
proceeding that cannot see the chat gets 404 and nothing else. Sending to an AI is checked by review.policy.
"""

from __future__ import annotations

from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import JSONParser, MultiPartParser
from rest_framework.request import Request
from rest_framework.response import Response

from .api import _int, _run, _source
from .models import ChatTranslation, TranslationLayer
from .services import languages, transcript_translations, translate_job, translation_import, translations, visible


class LayerIn(serializers.Serializer):
    target_language = serializers.CharField(max_length=35)
    method = serializers.ChoiceField(choices=TranslationLayer.Method.values)
    ai_profile = serializers.IntegerField(required=False, allow_null=True, default=None)


class TextIn(serializers.Serializer):
    seq = serializers.IntegerField(min_value=1)
    text = serializers.CharField(max_length=20_000, trim_whitespace=True)


class DecideIn(serializers.Serializer):
    status = serializers.ChoiceField(choices=[ChatTranslation.Status.APPROVED, ChatTranslation.Status.REJECTED])
    from_seq = serializers.IntegerField(min_value=1, required=False, allow_null=True, default=None)
    to_seq = serializers.IntegerField(min_value=1, required=False, allow_null=True, default=None)


class ImportIn(serializers.Serializer):
    file = serializers.FileField(allow_empty_file=False)
    target_language = serializers.CharField(max_length=35)
    status = serializers.ChoiceField(choices=translation_import.STATUSES, required=False,
                                     default=ChatTranslation.Status.APPROVED)


def _error(exc: translations.TranslationError) -> Response:
    return Response({"detail": str(exc)}, status=exc.status)


def _layer(code: str, label: str, layer_id: int, request: Request):
    proceeding, source = _source(code, label, request)
    layer = get_object_or_404(visible.layers(proceeding).select_related("ai_profile", "source__version", "proceeding"),
                              id=layer_id, source=source)
    run = _run(source, request)
    return layer, (run.id if run else None)


@api_view(["GET", "POST"])
@parser_classes([JSONParser])
def chat_translations(request: Request, code: str, label: str) -> Response:
    proceeding, source = _source(code, label, request)
    run = _run(source, request)
    run_id = run.id if run else None
    if request.method == "POST":
        form = LayerIn(data=request.data)
        form.is_valid(raise_exception=True)
        d = form.validated_data
        try:
            layer = translations.create_layer(user=request.user, proceeding=proceeding, source=source,
                                              target_language=d["target_language"], method=d["method"],
                                              profile_id=d["ai_profile"])
        except translations.TranslationError as exc:
            return _error(exc)
        languages.queue(source)  # a new language to tell apart: rows made without it are worked out again
        return Response(translations.layer_out(layer, run_id), status=201)
    layers = (visible.layers(proceeding).filter(source=source).select_related("ai_profile")
              .prefetch_related("jobs"))
    return Response({"layers": [translations.layer_out(x, run_id) for x in layers]})


@api_view(["GET"])
def chat_translation(request: Request, code: str, label: str, layer_id: int) -> Response:
    layer, run_id = _layer(code, label, layer_id, request)
    return Response(translations.layer_out(layer, run_id))


@api_view(["POST"])
def chat_translation_start(request: Request, code: str, label: str, layer_id: int) -> Response:
    layer, run_id = _layer(code, label, layer_id, request)
    if run_id != layer.source.current_run_id:
        return Response({"detail": "Open the current reading to start an AI translation."}, status=409)
    try:
        job = translate_job.start(layer=layer, user=request.user)
    except translations.TranslationError as exc:
        return _error(exc)
    return Response(translations.job_out(job), status=202)


@api_view(["POST"])
def chat_translation_cancel(request: Request, code: str, label: str, layer_id: int) -> Response:
    layer, _ = _layer(code, label, layer_id, request)
    try:
        job = translate_job.cancel(layer)
    except translations.TranslationError as exc:
        return _error(exc)
    return Response(translations.job_out(job))


@api_view(["GET"])
def chat_translation_messages(request: Request, code: str, label: str, layer_id: int) -> Response:
    layer, run_id = _layer(code, label, layer_id, request)
    lo = _int(request.query_params.get("from"))
    hi = _int(request.query_params.get("to"), lo)
    if lo is None or lo < 1 or hi < lo:
        return Response({"detail": "Give the messages as ?from=<number>&to=<number>."}, status=400)
    rows = translations.page(layer, run_id, lo, hi) if run_id else []
    return Response({"layer": layer.id, "target_language": layer.target_language, "method": layer.method,
                     "method_label": translations.method_label(layer, translations.origin(layer)),
                     "translations": rows})


@api_view(["POST"])
@parser_classes([JSONParser])
def chat_translation_text(request: Request, code: str, label: str, layer_id: int) -> Response:
    layer, run_id = _layer(code, label, layer_id, request)
    form = TextIn(data=request.data)
    form.is_valid(raise_exception=True)
    try:
        row = translations.set_text(layer=layer, run_id=run_id, seq=form.validated_data["seq"],
                                    text=form.validated_data["text"], user=request.user)
    except translations.TranslationError as exc:
        return _error(exc)
    return Response(row)


@api_view(["POST"])
@parser_classes([JSONParser])
def chat_translation_decide(request: Request, code: str, label: str, layer_id: int) -> Response:
    layer, run_id = _layer(code, label, layer_id, request)
    form = DecideIn(data=request.data)
    form.is_valid(raise_exception=True)
    d = form.validated_data
    whole = d["from_seq"] is None and d["to_seq"] is None
    try:
        with transaction.atomic():
            n = translations.decide(layer=layer, run_id=run_id, status=d["status"], from_seq=d["from_seq"],
                                    to_seq=d["to_seq"], user=request.user)
            # "Approve all" is of the layer: its transcript translations still to review are part of it.
            voice = transcript_translations.approve_all(layer=layer, user=request.user) if whole else 0
    except translations.TranslationError as exc:
        return _error(exc)
    return Response({"decided": n + voice, "messages": n, "transcripts": voice})


@api_view(["POST"])
@parser_classes([MultiPartParser])
def chat_translation_import(request: Request, code: str, label: str) -> Response:
    """An earlier translation file becomes evidence and a layer of this chat (201). Nothing is stored when the chat
    is not a Teams chat, the file is not a transcript, or none of its messages is in the chat."""
    proceeding, source = _source(code, label, request)
    run = _run(source, request)
    form = ImportIn(data=request.data)
    form.is_valid(raise_exception=True)
    d = form.validated_data
    try:
        out = translation_import.import_transcript(
            user=request.user, proceeding=proceeding, source=source, run_id=run.id if run else None,
            upload=d["file"], filename=d["file"].name,
            target_language=d["target_language"], status=d["status"])
    except translations.TranslationError as exc:
        return _error(exc)
    return Response(out, status=201)


# ------------------------------------------------------------------ translations of checked voice-note transcripts


class TranscriptTextIn(serializers.Serializer):
    text = serializers.CharField(max_length=transcript_translations.MAX_TEXT, trim_whitespace=True)


class TranscriptDecideIn(serializers.Serializer):
    status = serializers.ChoiceField(choices=[ChatTranslation.Status.APPROVED, ChatTranslation.Status.REJECTED])


@api_view(["GET"])
def chat_translation_transcripts(request: Request, code: str, label: str, layer_id: int) -> Response:
    layer, _ = _layer(code, label, layer_id, request)
    return Response(transcript_translations.listing(layer))


@api_view(["POST"])
@parser_classes([JSONParser])
def chat_translation_transcript_text(request: Request, code: str, label: str, layer_id: int,
                                     transcript_id: int) -> Response:
    layer, _ = _layer(code, label, layer_id, request)
    form = TranscriptTextIn(data=request.data)
    form.is_valid(raise_exception=True)
    try:
        return Response(transcript_translations.set_text(layer=layer, transcript_id=transcript_id,
                                                         text=form.validated_data["text"], user=request.user))
    except translations.TranslationError as exc:
        return _error(exc)


@api_view(["POST"])
@parser_classes([JSONParser])
def chat_translation_transcript_decide(request: Request, code: str, label: str, layer_id: int,
                                       transcript_id: int) -> Response:
    layer, _ = _layer(code, label, layer_id, request)
    form = TranscriptDecideIn(data=request.data)
    form.is_valid(raise_exception=True)
    try:
        return Response(transcript_translations.decide(layer=layer, transcript_id=transcript_id,
                                                       status=form.validated_data["status"], user=request.user))
    except translations.TranslationError as exc:
        return _error(exc)
