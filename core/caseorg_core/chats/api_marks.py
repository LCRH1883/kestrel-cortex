"""Runs of messages marked "not for court" inside one chat (plan C7d).

- ``GET    proceedings/<code>/chats/<label>/marks`` (?gen=) the marks in force, where each is in this reading, the
  numbers of every marked message, and the log of every setting and removal.
- ``POST   .../marks`` {from_seq, to_seq, gen?, reason?, name?} marks those whole messages (201).
- ``PATCH  .../marks/<id>`` {name} renames a mark (logged). The name shows in the chat timeline list.
- ``DELETE .../marks/<id>`` {reason?} takes one mark off. The row and the log stay.

The chat is resolved through api._source (documents.scope), so a proceeding that cannot see the chat gets 404. A mark
belongs to the chat, not to one case: it means the same wherever the chat is used. What it stops is decided in
review.policy, not here and not in the page.
"""

from __future__ import annotations

from rest_framework import serializers
from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import JSONParser
from rest_framework.request import Request
from rest_framework.response import Response

from .api import _run, _source
from .api_anchors import _run_for
from .services import marks


class MarkIn(serializers.Serializer):
    from_seq = serializers.IntegerField(min_value=1)
    to_seq = serializers.IntegerField(min_value=1)
    gen = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    reason = serializers.CharField(max_length=marks.MAX_REASON, required=False, allow_blank=True, default="")
    name = serializers.CharField(max_length=marks.MAX_NAME, required=False, allow_blank=True, default="")


class RenameIn(serializers.Serializer):
    name = serializers.CharField(max_length=marks.MAX_NAME, allow_blank=True)


class RemoveIn(serializers.Serializer):
    reason = serializers.CharField(max_length=marks.MAX_REASON, required=False, allow_blank=True, default="")


@api_view(["GET", "POST"])
@parser_classes([JSONParser])
def chat_marks(request: Request, code: str, label: str) -> Response:
    _, source = _source(code, label, request)
    if request.method == "GET":
        return Response(marks.payload(source, _run(source, request)))
    form = MarkIn(data=request.data)
    form.is_valid(raise_exception=True)
    d = form.validated_data
    run = _run_for(source, d.get("gen"))
    if run is None:
        return Response({"detail": "This chat has not been read yet. Try again when processing finishes."}, status=409)
    try:
        mark = marks.set_mark(source=source, run=run, from_seq=d["from_seq"], to_seq=d["to_seq"], user=request.user,
                              reason=d["reason"], name=d["name"])
    except marks.MarkError as exc:
        return Response({"detail": str(exc)}, status=exc.status)
    return Response({"id": mark.id, **marks.payload(source, run)}, status=201)


@api_view(["PATCH", "DELETE"])
@parser_classes([JSONParser])
def chat_mark(request: Request, code: str, label: str, mark_id: int) -> Response:
    _, source = _source(code, label, request)
    if request.method == "PATCH":
        form = RenameIn(data=request.data)
        form.is_valid(raise_exception=True)
        try:
            marks.rename(source=source, mark_id=mark_id, user=request.user, name=form.validated_data["name"])
        except marks.MarkError as exc:
            return Response({"detail": str(exc)}, status=exc.status)
        return Response(marks.payload(source, _run(source, request)))
    form = RemoveIn(data=request.data if isinstance(request.data, dict) else {})
    form.is_valid(raise_exception=True)
    try:
        marks.remove(source=source, mark_id=mark_id, user=request.user, reason=form.validated_data["reason"])
    except marks.MarkError as exc:
        return Response({"detail": str(exc)}, status=exc.status)
    return Response(marks.payload(source, _run(source, request)))
