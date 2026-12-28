"""Capture API for the reader's New event form (CF2): prefill from a selection, case people, recent events."""

from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding

from . import capture, services


class PrefillIn(serializers.Serializer):
    text = serializers.CharField(max_length=capture.MAX_PREFILL, allow_blank=True, trim_whitespace=False)


@api_view(["POST"])
def prefill(request: Request, code: str) -> Response:
    """POST {text}: date wording and known names in the selected text, as suggestions to check."""
    proceeding = get_object_or_404(Proceeding, code=code)
    form = PrefillIn(data=request.data)
    form.is_valid(raise_exception=True)
    return Response(capture.prefill(proceeding, form.validated_data["text"]))


@api_view(["GET"])
def people(request: Request, code: str) -> Response:
    """The case's people and organisations with their roles and side (the @ picker and hover panel)."""
    proceeding = get_object_or_404(Proceeding, code=code)
    return Response(capture.people(proceeding))


@api_view(["GET"])
def recent_events(request: Request, code: str) -> Response:
    """GET ?q=&limit=: events this case can see, most recently added first (default five)."""
    proceeding = get_object_or_404(Proceeding, code=code)
    raw = request.query_params.get("limit") or "5"
    limit = min(int(raw), 25) if raw.isascii() and raw.isdigit() and int(raw) > 0 else 5
    return Response(capture.recent_events(proceeding, request.query_params.get("q", ""), limit))


class NewNameIn(serializers.Serializer):
    name = serializers.CharField(max_length=300, allow_blank=True)
    kind = serializers.CharField(max_length=30)


@api_view(["POST"])
def new_name(request: Request, code: str) -> Response:
    """POST {name, kind}: a new person, organisation, place or thing of this case, from words in a passage."""
    proceeding = get_object_or_404(Proceeding, code=code)
    form = NewNameIn(data=request.data)
    form.is_valid(raise_exception=True)
    try:
        made = capture.new_name(proceeding, user=request.user, **form.validated_data)
    except services.ChronologyError as exc:
        return Response({"detail": str(exc)}, status=400)
    return Response(made, status=201)
