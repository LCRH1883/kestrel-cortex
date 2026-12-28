"""Scope timeline assertions and verify the original evidence behind their dates."""

from django.db.models import Exists, F, OuterRef, Q
from django.http import Http404
from django.shortcuts import get_object_or_404
from rest_framework.exceptions import ValidationError

from .documents import scope
from .relationships import citation_record, readable_relationships, relationship_records
from .timeline_models import TimelineEvent, TimelineEventCitation


def readable_events(investigation, user):
    anchors = scope.source_anchors(investigation, user)
    citations = TimelineEventCitation.objects.filter(event_id=OuterRef("pk"))
    relationships = readable_relationships(investigation, user)
    return TimelineEvent.objects.filter(
        Exists(citations), ~Exists(citations.exclude(anchor_id__in=anchors)),
        Q(relationship__isnull=True) | Q(relationship_id__in=relationships),
        investigation=investigation, retracted_at__isnull=True,
    )


def event_records(rows, investigation, user, *, detail=False, verified_originals=None):
    events = list(rows.prefetch_related("citations"))
    checked = set() if verified_originals is None else verified_originals
    related_ids = {row.relationship_id for row in events if row.relationship_id is not None}
    if related_ids:
        related = readable_relationships(investigation, user).filter(pk__in=related_ids)
        assertions = relationship_records(related, investigation, user, verified_originals=checked)
        if {entry["id"] for entry in assertions} != related_ids:
            raise Http404
    anchor_ids = {reference.anchor_id for row in events for reference in row.citations.all()}
    verified = {pk: scope.verify_anchor(pk, investigation, user, verified_originals=checked) for pk in anchor_ids}
    records = []
    for row in events:
        refs = list(row.citations.all())
        if not refs:
            raise Http404
        record = {"id": row.pk, "title": row.title, "precision": row.precision, "date_start": row.date_start,
                  "date_end": row.date_end, "approximate": row.approximate, "confidence": row.confidence,
                  "relationship_id": row.relationship_id, "citation_count": len(refs)}
        if detail:
            record.update(note=row.note, citations=[citation_record(verified[ref.anchor_id]) for ref in refs])
        records.append(record)
    return records


def event_detail(rows, investigation, user, **checks):
    records = event_records(rows, investigation, user, detail=True, **checks)
    if not records:
        raise Http404
    return records[0]


def timeline_page(investigation, user, fields):
    rows = readable_events(investigation, user)
    filters = {}
    if fields.get("original_id"):
        scope.original(fields["original_id"], investigation, user)
        filters["citations__anchor__acquisition_id"] = fields["original_id"]
    if fields.get("anchor_id"):
        get_object_or_404(scope.source_anchors(investigation, user), pk=fields["anchor_id"])
        filters["citations__anchor_id"] = fields["anchor_id"]
    if fields.get("relationship_id"):
        get_object_or_404(readable_relationships(investigation, user), pk=fields["relationship_id"])
        filters["relationship_id"] = fields["relationship_id"]
    if filters:
        rows = rows.filter(**filters).distinct()
    size, total = fields["page_size"], rows.count()
    page = min(fields["page"], max(1, (total + size - 1) // size))
    event_id = fields.get("event_id")
    if event_id is not None:
        selected = get_object_or_404(rows.only("pk", "date_start"), pk=event_id)
        earlier_dates = Q(date_start__lt=selected.date_start) if selected.date_start else Q(date_start__isnull=False)
        same_date = Q(date_start=selected.date_start, pk__lt=selected.pk)
        page = rows.filter(earlier_dates | same_date).count() // size + 1
    ordered = rows.order_by(F("date_start").asc(nulls_last=True), "pk")
    records = event_records(ordered[(page - 1) * size:page * size], investigation, user)
    if event_id is not None and not any(record["id"] == event_id for record in records):
        raise Http404
    return {"events": records, "total": total, "page": page, "page_size": size}


def set_event_citations(event, anchor_ids, inv, user, checked):
    if not 1 <= len(anchor_ids) <= 12:
        raise ValidationError({"anchor_ids": "Choose between one and twelve citations, including mapped CSV cells."})
    for pk in anchor_ids:
        scope.verify_anchor(pk, inv, user, verified_originals=checked)
    existing = set(event.citations.values_list("anchor_id", flat=True))
    event.citations.exclude(anchor_id__in=anchor_ids).delete()
    TimelineEventCitation.objects.bulk_create([
        TimelineEventCitation(event=event, anchor_id=pk) for pk in anchor_ids if pk not in existing
    ])
