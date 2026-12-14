"""Names of the case's people found in chat message text (plan §10.3 stage 2).

- ``GET  proceedings/<code>/chats/mentions`` the review list, by person: ``?status=`` and ``?party=`` (0 = names
  that fit several people) narrow it.
- ``POST proceedings/<code>/chats/mentions/scan`` looks for the recorded names and aliases of the case's parties
  in every chat the case can see (local, no AI) and adds what is new as candidates.
- ``POST proceedings/<code>/chats/mentions/decide`` {ids, status, party?} confirms, rejects or reopens mentions.
- ``POST proceedings/<code>/chats/mentions/name`` {term, action, party?} decides a new name (proposed by an AI, assist
  kind ``name_proposals``) everywhere it was proposed: ``person`` adds a person to the case as mentioned only,
  ``alias`` records it as an alias of ``party``, ``reject`` rejects it so it is not proposed again.
"""

from __future__ import annotations

from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import JSONParser
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding

from .models import ChatMention
from .services import mentions, name_scan


class DecideIn(serializers.Serializer):
    ids = serializers.ListField(child=serializers.IntegerField(min_value=1), min_length=1, max_length=2000)
    status = serializers.ChoiceField(choices=ChatMention.Status.values)
    party = serializers.IntegerField(required=False, allow_null=True, default=None)


class NameIn(serializers.Serializer):
    term = serializers.CharField(max_length=200)
    action = serializers.ChoiceField(choices=mentions.NAME_ACTIONS)
    party = serializers.IntegerField(required=False, allow_null=True, default=None)


@api_view(["GET"])
def chat_mentions(request: Request, code: str) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    status = request.query_params.get("status", "")
    if status and status not in ChatMention.Status.values:
        return Response({"detail": "Unknown status."}, status=400)
    raw = request.query_params.get("party", "")
    if raw and not raw.isdigit():
        return Response({"detail": "Unknown person."}, status=400)
    return Response(mentions.listing(proceeding, status=status, party=int(raw) if raw else None))


@api_view(["POST"])
def chat_mentions_scan(request: Request, code: str) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    return Response(name_scan.scan(proceeding))


@api_view(["POST"])
@parser_classes([JSONParser])
def chat_mentions_decide(request: Request, code: str) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    form = DecideIn(data=request.data)
    form.is_valid(raise_exception=True)
    d = form.validated_data
    try:
        n = mentions.decide(proceeding=proceeding, ids=d["ids"], status=d["status"], party=d["party"],
                            user=request.user)
    except mentions.MentionError as exc:
        return Response({"detail": str(exc)}, status=400)
    return Response({"decided": n})


@api_view(["POST"])
@parser_classes([JSONParser])
def chat_mentions_name(request: Request, code: str) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    form = NameIn(data=request.data)
    form.is_valid(raise_exception=True)
    d = form.validated_data
    try:
        out = mentions.resolve_name(proceeding=proceeding, term=d["term"], action=d["action"], party=d["party"],
                                    user=request.user)
    except mentions.MentionError as exc:
        return Response({"detail": str(exc)}, status=400)
    return Response(out)
