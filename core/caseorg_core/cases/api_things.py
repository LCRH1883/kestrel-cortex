"""Places and things in a case (see ``things`` and ``things_merge``).

- ``GET/POST  proceedings/<code>/things``: list (with each one's event count) / add one to this case.
- ``GET/PATCH/DELETE proceedings/<code>/things/<id>``: its profile (events, documents, testimony) / edit / remove it
  from this case (the record is deleted only when nothing else uses it).
- ``POST proceedings/<code>/things/<id>/merge`` {into, note?, dry_run?}: merge it into another thing of this case.
- ``GET  proceedings/<code>/things/<id>/merges``: merges it was part of.
- ``POST proceedings/<code>/thing-merges/<merge_id>/undo``.
- ``GET/POST proceedings/<code>/events/<event_id>/things``: things linked to an event / link one.
- ``DELETE proceedings/<code>/event-things/<link_id>``: unlink.
"""

from __future__ import annotations

from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from . import things as svc
from . import things_merge as merging
from .models import Proceeding
from .thing_models import EventThing, Thing, ThingMerge


class ThingIn(serializers.Serializer):
    kind = serializers.ChoiceField(Thing.Kind.choices, required=False)
    name = serializers.CharField(max_length=300)
    short_name = serializers.CharField(max_length=120, required=False, allow_blank=True)
    aliases = serializers.ListField(child=serializers.CharField(max_length=200, allow_blank=True), required=False,
                                    max_length=50)
    address = serializers.CharField(max_length=2000, required=False, allow_blank=True)
    notes = serializers.CharField(max_length=10000, required=False, allow_blank=True)

    def validate_name(self, value: str) -> str:
        if not value.strip():
            raise serializers.ValidationError("Give it a name.")
        return value.strip()


class LinkIn(serializers.Serializer):
    thing_id = serializers.IntegerField(min_value=1)
    involvement = serializers.ChoiceField(EventThing.Involvement.choices, required=False,
                                          default=EventThing.Involvement.MENTIONED)
    note = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")


class MergeIn(serializers.Serializer):
    into = serializers.IntegerField(min_value=1)
    note = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")
    dry_run = serializers.BooleanField(required=False, default=False)


def _error(exc: svc.ThingError) -> Response:
    return Response({"detail": str(exc)}, status=exc.status)


def _options() -> dict:
    return {
        "kinds": [{"value": v, "label": label} for v, label in Thing.Kind.choices],
        "involvements": [{"value": v, "label": label} for v, label in EventThing.Involvement.choices],
    }


@api_view(["GET", "POST"])
def things(request: Request, code: str) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    if request.method == "POST":
        form = ThingIn(data=request.data)
        form.is_valid(raise_exception=True)
        data = dict(form.validated_data)
        data["aliases"] = svc.clean_aliases(data.get("aliases"))
        thing = svc.create(proceeding, data)
        return Response(svc.one(proceeding, thing), status=201)
    return Response({"things": svc.listing(proceeding), **_options()})


@api_view(["GET", "PATCH", "DELETE"])
def thing_detail(request: Request, code: str, thing_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    try:
        thing = svc.thing_or_404(proceeding, thing_id)
        if request.method == "DELETE":
            svc.remove(proceeding, thing)
            return Response(status=204)
        if request.method == "PATCH":
            form = ThingIn(data=request.data, partial=True)
            form.is_valid(raise_exception=True)
            svc.update(thing, dict(form.validated_data))
            return Response(svc.one(proceeding, thing))
        return Response(svc.profile(proceeding, thing))
    except svc.ThingError as exc:
        return _error(exc)


@api_view(["POST"])
def thing_merge(request: Request, code: str, thing_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    form = MergeIn(data=request.data)
    form.is_valid(raise_exception=True)
    d = form.validated_data
    try:
        merged = svc.thing_or_404(proceeding, thing_id)
        kept = svc.thing_or_404(proceeding, d["into"])
        out = merging.merge(merged=merged, kept=kept, user=request.user, note=d["note"], dry_run=d["dry_run"])
    except svc.ThingError as exc:
        return _error(exc)
    except merging.ThingMergeError as exc:
        return Response({"detail": str(exc)}, status=400)
    return Response(out, status=200 if d["dry_run"] else 201)


@api_view(["GET"])
def thing_merges(request: Request, code: str, thing_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    thing = get_object_or_404(Thing, pk=thing_id, proceeding_links__proceeding=proceeding)
    return Response(merging.history(thing))


@api_view(["POST"])
def thing_merge_undo(request: Request, code: str, merge_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    record = get_object_or_404(ThingMerge, pk=merge_id, kept__proceeding_links__proceeding=proceeding)
    try:
        return Response(merging.undo(record=record, user=request.user))
    except merging.ThingMergeError as exc:
        return Response({"detail": str(exc)}, status=400)


@api_view(["GET", "POST"])
def event_things(request: Request, code: str, event_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    try:
        if request.method == "POST":
            form = LinkIn(data=request.data)
            form.is_valid(raise_exception=True)
            svc.link_event(proceeding, event_id=event_id, **form.validated_data)
            return Response({"links": svc.event_things(proceeding, event_id)}, status=201)
        return Response({"links": svc.event_things(proceeding, event_id)})
    except svc.ThingError as exc:
        return _error(exc)


@api_view(["DELETE"])
def event_thing_detail(request: Request, code: str, link_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    try:
        svc.unlink_event(proceeding, link_id)
    except svc.ThingError as exc:
        return _error(exc)
    return Response(status=204)
