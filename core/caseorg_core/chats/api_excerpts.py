"""Excerpts: time slices across chats, kept in this proceeding.

- ``GET  proceedings/<code>/chats/excerpts`` lists them (newest slice last, in time order).
- ``POST proceedings/<code>/chats/excerpts`` {sources: [labels], start, end, title?, note?, display_tz?} keeps a
  slice. Every chat resolves through documents.scope like a timeline column; one that isn't visible here
  makes the request 404 without saying which.
- ``GET / PATCH {title?, note?} / DELETE proceedings/<code>/chats/excerpts/<id>``. Deleting an excerpt keeps the
  anchors (notes or evidence on them stay).
"""

from __future__ import annotations

from datetime import UTC

from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import JSONParser
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding

from .api_timeline import MAX_COLUMNS, _columns
from .models import ChatExcerpt
from .services import excerpts as svc


class ExcerptIn(serializers.Serializer):
    readings = serializers.ListField(child=serializers.ListField(child=serializers.IntegerField(allow_null=True),
                                                                 min_length=3, max_length=3), required=False)
    sources = serializers.ListField(child=serializers.CharField(max_length=40), min_length=1, max_length=MAX_COLUMNS)
    start = serializers.DateTimeField()
    end = serializers.DateTimeField()
    title = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")
    note = serializers.CharField(max_length=10000, required=False, allow_blank=True, default="")
    display_tz = serializers.CharField(max_length=64, required=False, allow_blank=True, default="")

    def validate_sources(self, value):
        if len(set(value)) != len(value):
            raise serializers.ValidationError("Each chat can appear only once.")
        return value


class ExcerptPatch(serializers.Serializer):
    title = serializers.CharField(max_length=200, required=False, allow_blank=True)
    note = serializers.CharField(max_length=10000, required=False, allow_blank=True)


@api_view(["GET", "POST"])
@parser_classes([JSONParser])
def excerpts(request: Request, code: str) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    if request.method == "GET":
        rows = ChatExcerpt.objects.filter(proceeding=proceeding).select_related("created_by")
        out = [svc.excerpt_payload(proceeding, e) for e in rows]
        return Response([e for e in out if e["parts"]])
    form = ExcerptIn(data=request.data)
    form.is_valid(raise_exception=True)
    d = form.validated_data
    columns = _columns(proceeding, d["sources"])
    if "readings" in d:
        actual = [[c.source.version.number, c.source.current_run.generation if c.run_id else None,
                   c.source.clock_offset_seconds] for c in columns]
        if d["readings"] != actual:
            return Response({"detail": "The timeline changed. Reload and select the slice again."}, status=409)
    try:
        excerpt = svc.create_excerpt(
            proceeding=proceeding, columns=columns, start=d["start"].astimezone(UTC), end=d["end"].astimezone(UTC),
            user=request.user, title=d["title"], note=d["note"], display_tz=d["display_tz"],
        )
    except svc.ExcerptError as exc:
        return Response({"detail": str(exc)}, status=exc.status)
    return Response(svc.excerpt_payload(proceeding, excerpt), status=201)


@api_view(["GET", "PATCH", "DELETE"])
@parser_classes([JSONParser])
def excerpt_detail(request: Request, code: str, excerpt_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    excerpt = get_object_or_404(ChatExcerpt, pk=excerpt_id, proceeding=proceeding)
    if request.method == "DELETE":
        excerpt.delete()
        return Response(status=204)
    if request.method == "PATCH":
        form = ExcerptPatch(data=request.data, partial=True)
        form.is_valid(raise_exception=True)
        for k, v in form.validated_data.items():
            setattr(excerpt, k, v.strip())
        excerpt.save(update_fields=list(form.validated_data))
    payload = svc.excerpt_payload(proceeding, excerpt)
    if not payload["parts"]:
        return Response({"detail": "No such excerpt"}, status=404)
    return Response(payload)
