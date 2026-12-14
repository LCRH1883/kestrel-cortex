"""AI import assistant for one chat (plan §5.6): format proposals, timezone hints, the same person in other chats.

- ``POST proceedings/<code>/chats/<label>/assist`` {ai_profile?, kind?} starts a run (202) with exactly what it sends.
- ``GET  .../assist`` the chat's recent runs; ``GET .../assist/<run_id>`` one run (polled while it works).
- ``POST .../assist/<run_id>/accept`` {label?} keeps the proposal as your copy of a format (origin "ai").
- ``POST .../assist/<run_id>/reject`` records that it was not used.

- ``GET  .../matches`` matches with other chats from identical numbers, accounts or names (no AI).
- ``POST .../matches/apply`` {this, other_label, other, display_name, party?, run_id?, accept?} gives both senders
  the same name or party (or records a turned-down AI match on its run).

The chat is resolved through api._source (documents.scope), a run only through its chat, and the other chat of a
match only among the chats the same proceeding can see.
"""

from __future__ import annotations

from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import JSONParser
from rest_framework.request import Request
from rest_framework.response import Response

from .api import _source
from .models import ChatAssistRun
from .parsers import spec as specs
from .services import assist, matches, visible
from .services import profiles as user_profiles

RECENT = 10


class StartIn(serializers.Serializer):
    ai_profile = serializers.IntegerField(required=False, allow_null=True, default=None)
    kind = serializers.ChoiceField(choices=assist.KINDS, required=False, default=assist.KINDS[0])
    model_id = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")
    reasoning_effort = serializers.CharField(max_length=16, required=False, allow_blank=True, default="")
    fast_mode = serializers.BooleanField(required=False, default=False)


class Sender(serializers.Serializer):
    name = serializers.CharField(max_length=200)
    phone = serializers.CharField(max_length=40, required=False, allow_blank=True, default="")


class ApplyIn(serializers.Serializer):
    this = Sender()
    other_label = serializers.CharField(max_length=60)
    other = Sender()
    display_name = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")
    party = serializers.IntegerField(required=False, allow_null=True, default=None)
    run_id = serializers.UUIDField(required=False, allow_null=True, default=None)
    accept = serializers.BooleanField(required=False, default=True)


class AcceptIn(serializers.Serializer):
    label = serializers.CharField(max_length=120, required=False, allow_blank=True, default="")


def _error(exc: assist.AssistError) -> Response:
    return Response({"detail": str(exc)}, status=exc.status)


@api_view(["GET", "POST"])
@parser_classes([JSONParser])
def chat_assist(request: Request, code: str, label: str) -> Response:
    proceeding, source = _source(code, label, request)
    if request.method == "GET":
        runs = ChatAssistRun.objects.filter(source=source, proceeding=proceeding)[:RECENT]
        return Response({"runs": [assist.out(r) for r in runs]})
    form = StartIn(data=request.data)
    form.is_valid(raise_exception=True)
    try:
        run = assist.start(
            user=request.user, proceeding=proceeding, source=source,
            profile_id=form.validated_data["ai_profile"], kind=form.validated_data["kind"],
            model_id=form.validated_data["model_id"], reasoning_effort=form.validated_data["reasoning_effort"],
            fast_mode=form.validated_data["fast_mode"],
        )
    except assist.AssistError as exc:
        return _error(exc)
    return Response(assist.out(run), status=202)


def _run(code: str, label: str, run_id: str, request: Request) -> ChatAssistRun:
    proceeding, source = _source(code, label, request)
    return get_object_or_404(ChatAssistRun, run_id=run_id, source=source, proceeding=proceeding)


@api_view(["GET"])
def chat_assist_run(request: Request, code: str, label: str, run_id: str) -> Response:
    return Response(assist.out(_run(code, label, run_id, request)))


@api_view(["POST"])
@parser_classes([JSONParser])
def chat_assist_accept(request: Request, code: str, label: str, run_id: str) -> Response:
    run = _run(code, label, run_id, request)
    form = AcceptIn(data=request.data)
    form.is_valid(raise_exception=True)
    try:
        profile = assist.accept(run, request.user, form.validated_data["label"])
    except assist.AssistError as exc:
        return _error(exc)
    except specs.SpecError as exc:
        return Response({"detail": "The proposal no longer passes the checks.", "errors": exc.errors}, status=400)
    run.refresh_from_db()
    return Response({"run": assist.out(run), "profile": user_profiles.detail(profile.key) if profile else None})


@api_view(["POST"])
def chat_assist_reject(request: Request, code: str, label: str, run_id: str) -> Response:
    run = _run(code, label, run_id, request)
    try:
        assist.reject(run)
    except assist.AssistError as exc:
        return _error(exc)
    run.refresh_from_db()
    return Response(assist.out(run))


@api_view(["GET"])
def chat_matches(request: Request, code: str, label: str) -> Response:
    proceeding, source = _source(code, label, request)
    others = [s for s in visible.sources(proceeding) if s.id != source.id]
    people = matches.senders([source, *others])
    return Response({"matches": matches.local(source, people), "chats": len(others)})


@api_view(["POST"])
@parser_classes([JSONParser])
def chat_matches_apply(request: Request, code: str, label: str) -> Response:
    proceeding, source = _source(code, label, request)
    form = ApplyIn(data=request.data)
    form.is_valid(raise_exception=True)
    d = form.validated_data
    run = None
    if d["run_id"]:
        run = get_object_or_404(ChatAssistRun, run_id=str(d["run_id"]), source=source, proceeding=proceeding,
                                kind=matches.KIND)
    try:
        matches.apply(proceeding=proceeding, this=source, mine=d["this"], other_label=d["other_label"],
                      theirs=d["other"], display_name=d["display_name"], party_id=d["party"], user=request.user,
                      run=run, accept=d["accept"])
    except matches.MatchError as exc:
        return Response({"detail": str(exc)}, status=400)
    return Response({"ok": True})
