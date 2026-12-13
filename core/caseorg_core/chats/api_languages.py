"""The language of a chat's messages, and words in its voice-note transcripts.

- ``GET  proceedings/<code>/chats/<label>/languages`` how many messages are in each language, how many are still
  to look at, and whether the detector is on this installation.
- ``POST .../languages`` queues the detection for this chat (202): after a chat read before detection existed, or
  after the set of languages changed. It only does what is missing.
- ``GET  .../transcripts/search?q=`` the voice notes whose transcript contains the words, each with the message
  that sent it. Rejected transcripts are not searched.
- ``GET  settings/chat-languages`` the languages the detector tells apart: what it can tell, what was chosen, the
  default set, and how many chats were read with another set.
- ``PUT  settings/chat-languages`` {languages: [codes]} chooses them (at least two); ``DELETE`` goes back to the
  default set. Neither changes a message or a stored language row.
- ``POST settings/chat-languages/detect`` queues the detection again for every chat that has been read (202).

The chat is resolved through api._source (documents.scope), so a proceeding that cannot see it gets 404 and
nothing else. The detector runs on this machine; nothing is sent anywhere.
"""

from __future__ import annotations

from rest_framework import serializers
from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import JSONParser
from rest_framework.request import Request
from rest_framework.response import Response

from .api import _run, _source
from .services import language_settings, languages, transcript_search


@api_view(["GET", "POST"])
def chat_languages(request: Request, code: str, label: str) -> Response:
    _, source = _source(code, label, request)
    if request.method == "POST":
        out = languages.summary(source)
        if not out["available"]:
            return Response({"detail": "Language detection is not installed on this installation."}, status=409)
        if source.current_run_id is None:
            return Response({"detail": "This chat has not been read yet."}, status=409)
        languages.queue(source)
        return Response(out, status=202)
    run = _run(source, request)
    return Response(languages.summary(source, run.id if run else None))


@api_view(["GET"])
def chat_transcript_search(request: Request, code: str, label: str) -> Response:
    proceeding, source = _source(code, label, request)
    q = (request.query_params.get("q") or "").strip()
    if len(q) < 2:
        return Response({"detail": "Search for at least 2 characters."}, status=400)
    run = _run(source, request)
    hits = transcript_search.in_chat(proceeding, source, q, run.id if run else None)
    return Response({"hits": hits, "total": len(hits)})


# ------------------------------------------------------------------ the languages told apart (Settings)


class LanguagesIn(serializers.Serializer):
    languages = serializers.ListField(child=serializers.CharField(max_length=8), max_length=200)


@api_view(["GET", "PUT", "DELETE"])
@parser_classes([JSONParser])
def chat_language_setting(request: Request) -> Response:
    if request.method == "GET":
        return Response(language_settings.state())
    try:
        if request.method == "DELETE":
            return Response(language_settings.clear(request.user))
        form = LanguagesIn(data=request.data)
        form.is_valid(raise_exception=True)
        return Response(language_settings.save(form.validated_data["languages"], request.user))
    except language_settings.SettingError as exc:
        return Response({"detail": str(exc)}, status=exc.status)


@api_view(["POST"])
def chat_language_detect(request: Request) -> Response:
    try:
        queued = language_settings.detect_again()
    except language_settings.SettingError as exc:
        return Response({"detail": str(exc)}, status=exc.status)
    return Response({"queued": queued, **language_settings.state()}, status=202)
