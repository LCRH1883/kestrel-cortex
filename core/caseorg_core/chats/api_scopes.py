"""Case scope windows (scope_models): Included / Excluded stretches of time across every chat of a case.

- ``GET    proceedings/<code>/chats/scopes`` the windows (not removed) and the log, newest first.
- ``POST   proceedings/<code>/chats/scopes`` {mode, start?, end?, name?, enabled?} adds one.
- ``PATCH  proceedings/<code>/chats/scopes/<id>`` any of those fields; ``{enabled}`` alone switches it on or off.
- ``DELETE proceedings/<code>/chats/scopes/<id>`` removes it (the row and the log are kept).

Times are ISO instants; give at least one of start and end, start before end.
"""

from __future__ import annotations

from datetime import UTC

from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import JSONParser
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding

from .models import ChatScope, ChatScopeLog
from .services import case_scope as svc

NO_STORE = {"Cache-Control": "private, no-store"}
LOG_SHOWN = 200


class Window(serializers.Serializer):
    name = serializers.CharField(max_length=200, allow_blank=True, required=False)
    mode = serializers.ChoiceField(choices=ChatScope.Mode.choices, required=False)
    start = serializers.DateTimeField(allow_null=True, required=False)
    end = serializers.DateTimeField(allow_null=True, required=False)
    enabled = serializers.BooleanField(required=False)

    def validate_start(self, value):
        return value.astimezone(UTC) if value else value

    def validate_end(self, value):
        return value.astimezone(UTC) if value else value

    def validate(self, data):
        current = self.instance
        start = data["start"] if "start" in data else getattr(current, "start", None)
        end = data["end"] if "end" in data else getattr(current, "end", None)
        if current is None and "mode" not in data:
            raise serializers.ValidationError({"mode": "Choose Included or Excluded."})
        if start is None and end is None:
            raise serializers.ValidationError("Give a start, an end or both.")
        if start is not None and end is not None and start >= end:
            raise serializers.ValidationError("The start must be before the end.")
        return data


def _all(case) -> Response:
    scopes = ChatScope.objects.filter(proceeding=case, removed_at__isnull=True).order_by("start", "id")
    log = (ChatScopeLog.objects.filter(scope__proceeding=case).select_related("created_by")
           .order_by("-id")[:LOG_SHOWN])
    return Response({"scopes": [svc.payload(s) for s in scopes], "log": [svc.log_payload(e) for e in log]},
                    headers=NO_STORE)


@api_view(["GET", "POST"])
@parser_classes([JSONParser])
def scopes(request, code):
    case = get_object_or_404(Proceeding, code=code)
    if request.method == "GET":
        return _all(case)
    form = Window(data=request.data)
    form.is_valid(raise_exception=True)
    d = form.validated_data
    scope = svc.add(case, request.user, mode=d["mode"], start=d.get("start"), end=d.get("end"),
                    name=d.get("name", ""), enabled=d.get("enabled", True))
    return Response(svc.payload(scope), status=201, headers=NO_STORE)


@api_view(["PATCH", "DELETE"])
@parser_classes([JSONParser])
def scope(request, code, scope_id):
    case = get_object_or_404(Proceeding, code=code)
    with transaction.atomic():
        found = get_object_or_404(ChatScope.objects.select_for_update(), pk=scope_id, proceeding=case,
                                  removed_at__isnull=True)
        if request.method == "DELETE":
            svc.remove(found, request.user)
            return Response(status=204)
        form = Window(found, data=request.data, partial=True)
        form.is_valid(raise_exception=True)
        svc.change(found, request.user, **form.validated_data)
    return Response(svc.payload(found), headers=NO_STORE)


def index_entries(case) -> list[dict]:
    """The windows as entries of the chat timeline list (api_sections.index)."""
    return [{"kind": "scope", "key": f"scope:{s.id}", "id": s.id, "review": None, "chat": "", "label": s.name,
             "name": s.name, "mode": s.mode, "enabled": s.enabled, "count": 0, "start": s.start, "end": s.end,
             "msg": None, "ranges": []}
            for s in ChatScope.objects.filter(proceeding=case, removed_at__isnull=True)]
