import hashlib
import json

from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.decorators.cache import never_cache
from rest_framework.decorators import api_view
from rest_framework.response import Response

from .api import _investigation
from .place_fields import CreatePlace, PlaceFields, PlacesQuery
from .place_models import PlaceObservation
from .places import place_detail, place_records, places_page, readable_places, set_place_citations, verify_place_links


def verify_requested_links(fields, inv, user, checked):
    entity_id, event_id = fields.get("entity_id"), fields.get("event_id")
    verify_place_links(inv, user, {entity_id} if entity_id else set(), {event_id} if event_id else set(), checked)


@never_cache
@api_view(["GET", "POST"])
def places(request, investigation_id):
    if request.method == "POST":
        return create_place(request, investigation_id)
    inv = _investigation(request.user, investigation_id)
    form = PlacesQuery(data=request.query_params)
    form.is_valid(raise_exception=True)
    return Response(places_page(inv, request.user, form.validated_data))


@transaction.atomic
def create_place(request, investigation_id):
    inv = _investigation(request.user, investigation_id, lock=True)
    form = CreatePlace(data=request.data)
    form.is_valid(raise_exception=True)
    fields = dict(form.validated_data)
    request_id = fields.pop("request_id")
    fingerprint = hashlib.sha256(json.dumps(fields, sort_keys=True).encode()).hexdigest()
    rows = readable_places(inv, request.user)
    prior = PlaceObservation.objects.filter(investigation=inv, request_id=request_id).first()
    if prior:
        record = place_detail(rows.filter(pk=prior.pk), inv, request.user)
        if prior.creation_fingerprint != fingerprint:
            return Response({"detail": "This request ID already belongs to a different place."}, status=409)
        return Response(record)

    checked = set()
    verify_requested_links(fields, inv, request.user, checked)
    anchor_ids = fields.pop("anchor_ids")
    row = PlaceObservation.objects.create(investigation=inv, request_id=request_id, creation_fingerprint=fingerprint, **fields)
    set_place_citations(row, anchor_ids, inv, request.user, checked)
    return Response(place_detail(rows.filter(pk=row.pk), inv, request.user, checked=checked), status=201)


@never_cache
@api_view(["GET", "PATCH", "DELETE"])
@transaction.atomic
def place(request, investigation_id, place_id):
    inv = _investigation(request.user, investigation_id, lock=request.method != "GET")
    rows = readable_places(inv, request.user).filter(pk=place_id)
    checked = set()
    record = place_detail(rows, inv, request.user, checked=checked)
    if request.method == "GET":
        return Response(record)
    row = get_object_or_404(rows)
    if request.method == "DELETE":
        row.retracted_at = timezone.now()
        row.save(update_fields=["retracted_at"])
        return Response(status=204)

    form = PlaceFields(row, data=request.data, partial=True)
    form.is_valid(raise_exception=True)
    fields = dict(form.validated_data)
    verify_requested_links(fields, inv, request.user, checked)
    if "anchor_ids" in fields:
        set_place_citations(row, fields.pop("anchor_ids"), inv, request.user, checked)
    for name, value in fields.items():
        setattr(row, name, value)
    row.save(update_fields=[*fields, "updated_at"])
    return Response(place_detail(rows, inv, request.user, checked=checked))


@never_cache
@api_view(["GET"])
def spatial(request, investigation_id):
    inv = _investigation(request.user, investigation_id)
    rows = readable_places(inv, request.user).exclude(precision="unknown").order_by("pk")
    # Never quietly calculate a partial sequence or proximity result.
    if rows.count() > 1000:
        return Response({"detail": "Spatial analysis supports up to 1,000 mapped places."}, status=400)
    checked = set()
    result = []
    for place in place_records(rows, inv, request.user, detail=True, checked=checked):
        result.append({key: place[key] for key in ("id", "title", "latitude", "longitude", "radius_km", "event")})
    return Response({"places": result})
