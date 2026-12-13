"""Chats that are the same conversation (plan §5.6 "Sorting a batch").

- ``GET  proceedings/<code>/chats/groups`` saved groups, chats said not to be the same, and what the local check
  (file hashes, Teams message ids, shared messages) suggests now. ``?saved=1`` leaves the check out (the chat list).
- ``POST proceedings/<code>/chats/groups`` {labels, label, note?, same?, origin?, run_id?} names the chats as one
  conversation, or with ``same`` false records that they are not.
- ``DELETE proceedings/<code>/chats/groups/<id>`` removes that label or decision.

Asking an AI for more is the assist kind ``import_grouping`` (api_assist, from any chat of the case). Every chat is
resolved among the chats the proceeding can see; nothing is merged and no chat changes.
"""

from __future__ import annotations

from django.http import Http404
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import JSONParser
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding

from .services import group_store


class GroupIn(serializers.Serializer):
    labels = serializers.ListField(child=serializers.CharField(max_length=60), min_length=2, max_length=300)
    label = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")
    note = serializers.CharField(max_length=2000, required=False, allow_blank=True, default="")
    same = serializers.BooleanField(required=False, default=True)
    origin = serializers.ChoiceField(choices=group_store.ORIGINS, required=False, default="local")
    run_id = serializers.UUIDField(required=False, allow_null=True, default=None)


@api_view(["GET", "POST"])
@parser_classes([JSONParser])
def chat_groups(request: Request, code: str) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    if request.method == "GET":
        return Response(group_store.listing(proceeding, with_candidates=request.query_params.get("saved") != "1"))
    form = GroupIn(data=request.data)
    form.is_valid(raise_exception=True)
    d = form.validated_data
    try:
        group = group_store.save(proceeding=proceeding, labels=d["labels"], label=d["label"], note=d["note"],
                                 same=d["same"], origin=d["origin"], run_id=str(d["run_id"] or ""),
                                 user=request.user)
    except group_store.GroupError as exc:
        return Response({"detail": str(exc)}, status=400)
    return Response(group, status=201)


@api_view(["DELETE"])
def chat_group(request: Request, code: str, group_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    if not group_store.remove(proceeding, group_id):
        raise Http404("No such group")
    return Response(status=204)
