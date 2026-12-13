"""Merging two records of the same person or organization, and undoing it (see ``merge``).

- ``POST people/<id>/merge`` {into, note?, dry_run?}: move everything from this record to ``into``. With
  ``dry_run`` true nothing changes; the answer says what would move and what would stay.
- ``GET  people/<id>/merges``: merges this record was part of, newest first.
- ``POST people/merges/<merge_id>/undo``: put the moved rows back.
"""

from __future__ import annotations

from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import JSONParser
from rest_framework.request import Request
from rest_framework.response import Response

from . import merge as merging
from .models import Party, PartyMerge


class MergeIn(serializers.Serializer):
    into = serializers.IntegerField(min_value=1)
    note = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")
    dry_run = serializers.BooleanField(required=False, default=False)


@api_view(["POST"])
@parser_classes([JSONParser])
def person_merge(request: Request, party_id: int) -> Response:
    merged = get_object_or_404(Party, pk=party_id)
    form = MergeIn(data=request.data)
    form.is_valid(raise_exception=True)
    d = form.validated_data
    kept = get_object_or_404(Party, pk=d["into"])
    try:
        out = merging.merge(merged=merged, kept=kept, user=request.user, note=d["note"], dry_run=d["dry_run"])
    except merging.MergeError as exc:
        return Response({"detail": str(exc)}, status=400)
    return Response(out, status=200 if d["dry_run"] else 201)


@api_view(["GET"])
def person_merges(request: Request, party_id: int) -> Response:
    return Response(merging.history(get_object_or_404(Party, pk=party_id)))


@api_view(["POST"])
def merge_undo(request: Request, merge_id: int) -> Response:
    record = get_object_or_404(PartyMerge, pk=merge_id)
    try:
        return Response(merging.undo(record=record, user=request.user))
    except merging.MergeError as exc:
        return Response({"detail": str(exc)}, status=400)
