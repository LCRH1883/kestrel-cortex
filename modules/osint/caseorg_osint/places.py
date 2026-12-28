"""Map observations are visible only while all their supporting evidence is readable."""

from django.db.models import Exists, OuterRef, Q
from django.http import Http404
from django.shortcuts import get_object_or_404

from .documents import scope
from .entity_models import Entity
from .entity_scope import entity_evidence, readable_entities
from .place_models import PlaceCitation, PlaceObservation
from .relationships import citation_record
from .timeline import event_records, readable_events


def place_entities(inv, user):
    return readable_entities(inv, user).filter(kind=Entity.Kind.PLACE)


def readable_places(inv, user):
    refs = PlaceCitation.objects.filter(place_id=OuterRef("pk"))
    anchors = scope.source_anchors(inv, user)
    return PlaceObservation.objects.filter(
        Exists(refs), ~Exists(refs.exclude(anchor_id__in=anchors)),
        Q(entity__isnull=True) | Q(entity_id__in=place_entities(inv, user)),
        Q(event__isnull=True) | Q(event_id__in=readable_events(inv, user)),
        investigation=inv, retracted_at__isnull=True,
    )


def verify_place_links(inv, user, entity_ids, event_ids, checked):
    entities = {}
    events = {}
    if entity_ids:
        entities = place_entities(inv, user).in_bulk(entity_ids)
        if entities.keys() != entity_ids:
            raise Http404
        for entity in entities.values():
            entity_evidence(entity, inv, user, verified_originals=checked)
    if event_ids:
        rows = readable_events(inv, user).filter(pk__in=event_ids)
        events = {event["id"]: event for event in event_records(rows, inv, user, verified_originals=checked)}
        if events.keys() != event_ids:
            raise Http404
    return entities, events


def place_records(rows, inv, user, *, detail=False, checked=None):
    checked = set() if checked is None else checked
    places = list(rows.prefetch_related("citations"))
    entities, events = verify_place_links(inv, user, {row.entity_id for row in places if row.entity_id},
                                         {row.event_id for row in places if row.event_id}, checked)
    anchor_ids = {ref.anchor_id for row in places for ref in row.citations.all()}
    anchors = {pk: scope.verify_anchor(pk, inv, user, verified_originals=checked) for pk in anchor_ids}
    records = []
    for row in places:
        refs = list(row.citations.all())
        if not refs:
            raise Http404
        record = {"id": row.pk, "title": row.title, "precision": row.precision,
                  "latitude": row.latitude, "longitude": row.longitude, "radius_km": row.radius_km,
                  "confidence": row.confidence, "citation_count": len(refs),
                  "entity_id": row.entity_id, "event_id": row.event_id}
        if detail:
            entity, event = entities.get(row.entity_id), events.get(row.event_id)
            event_fields = ("id", "title", "precision", "date_start", "date_end", "approximate")
            record.update(
                note=row.note, citations=[citation_record(anchors[ref.anchor_id]) for ref in refs],
                entity={"id": entity.pk, "label": entity.label} if entity else None,
                event={key: event[key] for key in event_fields} if event else None,
            )
        records.append(record)
    return records


def place_detail(rows, inv, user, *, checked=None):
    records = place_records(rows, inv, user, detail=True, checked=checked)
    if not records:
        raise Http404
    return records[0]


def places_page(inv, user, fields):
    rows = readable_places(inv, user)
    filters = {}
    if original_id := fields.get("original_id"):
        scope.original(original_id, inv, user)
        filters["citations__anchor__acquisition_id"] = original_id
    if anchor_id := fields.get("anchor_id"):
        get_object_or_404(scope.source_anchors(inv, user), pk=anchor_id)
        filters["citations__anchor_id"] = anchor_id
    if entity_id := fields.get("entity_id"):
        get_object_or_404(place_entities(inv, user), pk=entity_id)
        filters["entity_id"] = entity_id
    if event_id := fields.get("event_id"):
        get_object_or_404(readable_events(inv, user), pk=event_id)
        filters["event_id"] = event_id
    if filters:
        rows = rows.filter(**filters).distinct()

    size, total = fields["page_size"], rows.count()
    page = min(fields["page"], max(1, (total + size - 1) // size))
    if place_id := fields.get("place_id"):
        selected = get_object_or_404(rows.only("pk", "title"), pk=place_id)
        preceding = Q(title__lt=selected.title) | Q(title=selected.title, pk__lt=selected.pk)
        page = rows.filter(preceding).count() // size + 1
    ordered = rows.order_by("title", "pk")
    records = place_records(ordered[(page - 1) * size:page * size], inv, user)
    if place_id and not any(record["id"] == place_id for record in records):
        raise Http404
    return {"places": records, "total": total, "page": page, "page_size": size}


def set_place_citations(place, anchor_ids, inv, user, checked):
    for pk in anchor_ids:
        scope.verify_anchor(pk, inv, user, verified_originals=checked)
    existing = set(place.citations.values_list("anchor_id", flat=True))
    place.citations.exclude(anchor_id__in=anchor_ids).delete()
    PlaceCitation.objects.bulk_create([
        PlaceCitation(place=place, anchor_id=pk) for pk in anchor_ids if pk not in existing
    ])
