import hashlib
import json

from django.core.serializers.json import DjangoJSONEncoder
from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.decorators.cache import never_cache
from rest_framework.decorators import api_view
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from .api import _investigation
from .relationships import readable_relationships
from .timeline import event_detail, readable_events, set_event_citations, timeline_page
from .timeline_csv import record_citations
from .timeline_fields import CreateEvent, EventFields, TimelineQuery, normalize_period
from .timeline_models import TimelineEvent


@never_cache
@api_view(["GET", "POST"])
def timeline(request, investigation_id):
    if request.method == "POST":
        return create_event(request, investigation_id)
    inv = _investigation(request.user, investigation_id)
    form = TimelineQuery(data=request.query_params)
    form.is_valid(raise_exception=True)
    return Response(timeline_page(inv, request.user, form.validated_data))


@transaction.atomic
def create_event(request, investigation_id):
    inv = _investigation(request.user, investigation_id, lock=True)
    form = CreateEvent(data=request.data)
    form.is_valid(raise_exception=True)
    fields = dict(form.validated_data)
    normalize_period(fields)
    request_id = fields.pop("request_id")
    fingerprint = hashlib.sha256(json.dumps(fields, sort_keys=True, cls=DjangoJSONEncoder).encode()).hexdigest()
    prior = TimelineEvent.objects.filter(investigation=inv, request_id=request_id).first()
    rows = readable_events(inv, request.user)
    if prior:
        record = event_detail(rows.filter(pk=prior.pk), inv, request.user)
        if prior.creation_fingerprint != fingerprint:
            return Response({"detail": "This request ID already belongs to a different event."}, status=409)
        return Response(record)

    checked = set()
    anchor_ids = fields.pop("anchor_ids")
    if "dataset_id" in fields:
        mapped = record_citations(inv, request.user, fields.pop("dataset_id"), fields.pop("row"), verified_originals=checked)
        anchor_ids = list(dict.fromkeys([*anchor_ids, *mapped]))
    if fields["relationship_id"]:
        get_object_or_404(readable_relationships(inv, request.user), pk=fields["relationship_id"])
    row = TimelineEvent.objects.create(investigation=inv, request_id=request_id, creation_fingerprint=fingerprint, **fields)
    set_event_citations(row, anchor_ids, inv, request.user, checked)
    return Response(event_detail(rows.filter(pk=row.pk), inv, request.user, verified_originals=checked), status=201)


@never_cache
@api_view(["GET", "PATCH", "DELETE"])
@transaction.atomic
def event(request, investigation_id, event_id):
    inv = _investigation(request.user, investigation_id, lock=request.method != "GET")
    rows = readable_events(inv, request.user).filter(pk=event_id)
    if request.method == "GET":
        return Response(event_detail(rows, inv, request.user))
    row = get_object_or_404(rows)
    if request.method == "DELETE":
        row.retracted_at = timezone.now()
        row.save(update_fields=["retracted_at"])
        return Response(status=204)

    form = EventFields(data=request.data, partial=True)
    form.is_valid(raise_exception=True)
    fields = dict(form.validated_data)
    if not fields:
        raise ValidationError("Choose an event field to update.")
    checked = set()
    event_detail(rows, inv, request.user, verified_originals=checked)
    if fields.get("relationship_id"):
        get_object_or_404(readable_relationships(inv, request.user), pk=fields["relationship_id"])
    if {"date_start", "date_end", "precision", "approximate"} & fields.keys():
        normalize_period(fields, row)
    if "anchor_ids" in fields:
        set_event_citations(row, fields.pop("anchor_ids"), inv, request.user, checked)
    for name, value in fields.items():
        setattr(row, name, value)
    row.save(update_fields=[*fields, "updated_at"])
    return Response(event_detail(rows, inv, request.user, verified_originals=checked))
