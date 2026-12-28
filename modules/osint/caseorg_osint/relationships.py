"""Resolve both endpoints and every cited original for the same investigation and audience."""

from django.db.models import Exists, OuterRef, Q
from django.http import Http404
from django.shortcuts import get_object_or_404

from .documents import scope
from .entity_scope import entity_evidence, readable_entities, resolved_ids
from .relationship_models import Relationship, RelationshipCitation


def readable_relationships(investigation, user, *, for_report=False):
    entities = readable_entities(investigation, user, for_report=for_report)
    anchors = scope.source_anchors(investigation, user, for_report=for_report)
    citations = RelationshipCitation.objects.filter(relationship_id=OuterRef("pk"))
    return Relationship.objects.filter(
        Exists(citations), ~Exists(citations.exclude(anchor_id__in=anchors)),
        investigation=investigation, retracted_at__isnull=True, source_id__in=entities, target_id__in=entities,
    )


def filter_relationships(rows, fields, investigation, user, resolved):
    if entity_id := fields.get("entity_id"):
        if entity_id not in resolved:
            raise Http404
        members = [pk for pk, group in resolved.items() if group == resolved[entity_id]]
        rows = rows.filter(Q(source_id__in=members) | Q(target_id__in=members))
    citation_filters = {}
    if anchor_id := fields.get("anchor_id"):
        get_object_or_404(scope.source_anchors(investigation, user), pk=anchor_id)
        citation_filters["citations__anchor_id"] = anchor_id
    if original_id := fields.get("original_id"):
        scope.original(original_id, investigation, user)
        citation_filters["citations__anchor__acquisition_id"] = original_id
    return rows.filter(**citation_filters).distinct()


def citation_record(anchor):
    original = anchor.acquisition
    return {"anchor_id": anchor.pk, "original_id": original.pk, "filename": original.filename,
            "title": original.title, "version": original.version, "sha256": original.sha256,
            "kind": anchor.kind, "locator": anchor.locator, "quote": anchor.quote}


def relationship_records(rows, investigation, user, *, resolved=None, for_report=False, verified_originals=None):
    rows = list(rows.prefetch_related("citations"))
    if not rows:
        return []
    if resolved is None:
        resolved = resolved_ids(investigation, user, for_report=for_report)
    endpoints = {pk for row in rows for pk in (row.source_id, row.target_id)}
    if not endpoints <= resolved.keys():
        raise Http404
    required = endpoints | {resolved[pk] for pk in endpoints}
    entities = readable_entities(investigation, user, for_report=for_report).in_bulk(required)
    if entities.keys() != required:
        raise Http404
    checked = set() if verified_originals is None else verified_originals
    for entity in entities.values():
        entity_evidence(entity, investigation, user, for_report=for_report, verified_originals=checked)
    anchor_ids = {cite.anchor_id for row in rows for cite in row.citations.all()}
    citations = {
        pk: citation_record(scope.verify_anchor(pk, investigation, user, for_report=for_report, verified_originals=checked))
        for pk in sorted(anchor_ids)
    }

    def endpoint(pk):
        group = resolved[pk]
        return {"id": pk, "label": entities[pk].label, "resolved_id": group, "resolved_label": entities[group].label}

    return [{
        "id": row.pk, "source": endpoint(row.source_id), "target": endpoint(row.target_id),
        "within_same_entity": resolved[row.source_id] == resolved[row.target_id],
        "kind": row.kind, "confidence": row.confidence, "note": row.note,
        "citations": [citations[cite.anchor_id] for cite in row.citations.all()],
    } for row in rows]


def replace_citations(row, anchor_ids, investigation, user, checked):
    for pk in sorted(anchor_ids):
        scope.verify_anchor(pk, investigation, user, verified_originals=checked)
    wanted = set(anchor_ids)
    existing = set(row.citations.values_list("anchor_id", flat=True))
    row.citations.filter(anchor_id__in=existing - wanted).delete()
    RelationshipCitation.objects.bulk_create([
        RelationshipCitation(relationship=row, anchor_id=pk) for pk in sorted(wanted - existing)
    ])
