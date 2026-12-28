"""Resolve a profile without moving attributes when an identity review changes."""

from django.db.models import Count, Exists, OuterRef, Q
from django.db.models.functions import Lower
from django.http import Http404
from django.shortcuts import get_object_or_404

from .documents import scope
from .entity_scope import entity_evidence, readable_entities, resolved_ids
from .profile_models import AttributeCitation, EntityAttribute
from .relationships import citation_record


def readable_attributes(investigation, user, *, for_report=False):
    """Require the origin record and *every* citation to be readable for the same audience."""
    entities = readable_entities(investigation, user, for_report=for_report)
    anchors = scope.source_anchors(investigation, user, for_report=for_report)
    citations = AttributeCitation.objects.filter(attribute_id=OuterRef("pk"))
    return EntityAttribute.objects.filter(
        Exists(citations), ~Exists(citations.exclude(anchor_id__in=anchors)),
        investigation=investigation, retracted_at__isnull=True, entity_id__in=entities,
    )


class EntityProfile:
    """Request-local identity membership and verification cache."""

    def __init__(self, investigation, user, entity_id):
        self.investigation = investigation
        self.user = user
        self.entity_id = entity_id
        self.checked = set()
        self.catalogs = {}
        self.citations = {}
        resolved = resolved_ids(investigation, user)
        if entity_id not in resolved:
            raise Http404
        members = {pk for pk, root in resolved.items() if root == resolved[entity_id]}
        self.entities = readable_entities(investigation, user).in_bulk(members)
        if self.entities.keys() != members:
            raise Http404
        for entity in self.entities.values():
            entity_evidence(entity, investigation, user, verified_originals=self.checked)
        self.rows = readable_attributes(investigation, user).filter(entity_id__in=members).annotate(
            field_name=Lower("name"),
        )

    def citation(self, anchor_id):
        if anchor_id not in self.citations:
            anchor = scope.verify_anchor(anchor_id, self.investigation, self.user,
                                         verified_originals=self.checked, archive_catalogs=self.catalogs)
            self.citations[anchor_id] = citation_record(anchor)
        return self.citations[anchor_id]

    def origin_attribute(self, attribute_id):
        # A merged profile is a view. The original record remains the only write address.
        row = get_object_or_404(self.rows, pk=attribute_id, entity_id=self.entity_id)
        for cite in row.citations.all():
            self.citation(cite.anchor_id)
        return row

    def replace_citations(self, row, anchor_ids):
        for pk in anchor_ids:
            self.citation(pk)
        wanted = set(anchor_ids)
        existing = set(row.citations.values_list("anchor_id", flat=True))
        row.citations.filter(anchor_id__in=existing - wanted).delete()
        AttributeCitation.objects.bulk_create([
            AttributeCitation(attribute=row, anchor_id=pk) for pk in sorted(wanted - existing)
        ])

    def records(self, rows):
        rows = list(rows.prefetch_related("citations"))
        # Compare across pages but never flag a difference derived from a hidden source.
        names = {row.field_name for row in rows}
        variants = set(self.rows.filter(field_name__in=names).values("field_name")
                       .annotate(variants=Count("value", distinct=True)).filter(variants__gt=1)
                       .values_list("field_name", flat=True))
        return [{
            "id": row.pk, "entity_id": row.entity_id, "entity_label": self.entities[row.entity_id].label,
            "name": row.name, "value": row.value, "multiple_values": row.field_name in variants,
            "confidence": row.confidence, "note": row.note, "revision": row.revision, "updated_at": row.updated_at,
            "citations": [self.citation(cite.anchor_id) for cite in row.citations.all()],
        } for row in rows]

    def detail(self, attribute_id):
        records = self.records(self.rows.filter(pk=attribute_id, entity_id=self.entity_id))
        if not records:
            raise Http404
        return records[0]

    def page(self, page, page_size, attribute_id=None):
        total = self.rows.count()
        page = min(page, max(1, (total + page_size - 1) // page_size))
        if attribute_id is not None:
            selected = get_object_or_404(self.rows, pk=attribute_id)
            before = Q(field_name__lt=selected.field_name) | Q(field_name=selected.field_name, pk__lt=attribute_id)
            page = self.rows.filter(before).count() // page_size + 1
        window = self.rows.order_by("field_name", "pk")[(page - 1) * page_size:page * page_size]
        records = self.records(window)
        if attribute_id is not None and not any(row["id"] == attribute_id for row in records):
            raise Http404
        return {"attributes": records, "total": total, "page": page, "page_size": page_size}
