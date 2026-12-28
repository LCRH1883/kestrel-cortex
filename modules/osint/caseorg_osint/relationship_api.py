import hashlib
import json

from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.decorators.cache import never_cache
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.response import Response

from .api import _investigation
from .entity_scope import resolved_ids
from .relationship_models import Relationship
from .report_models import Finding
from .relationships import filter_relationships, readable_relationships, relationship_records, replace_citations


class AssertionFields(serializers.Serializer):
    kind = serializers.CharField(max_length=80)
    confidence = serializers.ChoiceField(choices=Finding.Confidence.choices, default=Finding.Confidence.UNASSESSED)
    note = serializers.CharField(max_length=2000, allow_blank=True, default="")
    anchor_ids = serializers.ListField(child=serializers.IntegerField(min_value=1), min_length=1, max_length=12)

    def validate_anchor_ids(self, ids):
        if len(ids) != len(set(ids)):
            raise serializers.ValidationError("Select each citation once.")
        return sorted(ids)


class CreateAssertion(AssertionFields):
    request_id = serializers.UUIDField()
    source_id = serializers.IntegerField(min_value=1)
    target_id = serializers.IntegerField(min_value=1)


class FilterFields(serializers.Serializer):
    entity_id = serializers.IntegerField(min_value=1, required=False)
    anchor_id = serializers.IntegerField(min_value=1, required=False)
    original_id = serializers.IntegerField(min_value=1, required=False)
    page = serializers.IntegerField(min_value=1, max_value=2_147_483_647, default=1)
    page_size = serializers.IntegerField(min_value=1, max_value=50, default=20)


class GraphFields(FilterFields):
    confidence = serializers.ChoiceField(choices=Finding.Confidence.choices, required=False)
    edge_id = serializers.IntegerField(min_value=1, required=False)


def _filtered_relationships(inv, user, fields):
    resolved = resolved_ids(inv, user)
    rows = filter_relationships(readable_relationships(inv, user), fields, inv, user, resolved)
    return rows, resolved


def _detail(rows, inv, user, **checks):
    records = relationship_records(rows, inv, user, **checks)
    if not records:
        raise Http404
    return records[0]


@never_cache
@api_view(["GET", "POST"])
def relationships(request, investigation_id):
    if request.method == "POST":
        return create(request, investigation_id)
    inv = _investigation(request.user, investigation_id)
    form = FilterFields(data=request.query_params)
    form.is_valid(raise_exception=True)
    fields = form.validated_data
    rows, resolved = _filtered_relationships(inv, request.user, fields)
    page, size = fields["page"], fields["page_size"]
    total = rows.count()
    selected = rows.order_by("pk")[(page - 1) * size:page * size]
    return Response({"relationships": relationship_records(selected, inv, request.user, resolved=resolved),
                     "page": page, "page_size": size, "total": total})


@never_cache
@api_view(["GET"])
def graph(request, investigation_id):
    inv = _investigation(request.user, investigation_id)
    form = GraphFields(data=request.query_params)
    form.is_valid(raise_exception=True)
    fields = form.validated_data
    rows, resolved = _filtered_relationships(inv, request.user, fields)
    if confidence := fields.get("confidence"):
        rows = rows.filter(confidence=confidence)
    size, total = fields["page_size"], rows.count()
    page = min(fields["page"], max(1, (total + size - 1) // size))
    edge_id = fields.get("edge_id")
    if edge_id is not None:
        if not rows.filter(pk=edge_id).exists():
            raise Http404
        page = rows.filter(pk__lt=edge_id).count() // size + 1

    selected = rows.order_by("pk")[(page - 1) * size:page * size]
    records = relationship_records(selected, inv, request.user, resolved=resolved)
    if edge_id is not None and not any(record["id"] == edge_id for record in records):
        raise Http404
    nodes = {}
    edges = []
    for record in records:
        source, target = record["source"], record["target"]
        for endpoint in (source, target):
            nodes[endpoint["resolved_id"]] = endpoint["resolved_label"]
        edges.append({"id": record["id"], "source": source["resolved_id"], "target": target["resolved_id"],
                      "kind": record["kind"], "confidence": record["confidence"],
                      "citation_count": len(record["citations"])})
    return Response({"nodes": [{"id": pk, "label": nodes[pk]} for pk in sorted(nodes)], "edges": edges,
                     "total": total, "page": page, "page_size": size})


@transaction.atomic
def create(request, investigation_id):
    inv = _investigation(request.user, investigation_id, lock=True)
    form = CreateAssertion(data=request.data)
    form.is_valid(raise_exception=True)
    fields = dict(form.validated_data)
    request_id = fields.pop("request_id")
    fingerprint = hashlib.sha256(json.dumps(fields, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
    prior = Relationship.objects.filter(investigation=inv, request_id=request_id).first()
    rows = readable_relationships(inv, request.user)
    if prior:
        record = _detail(rows.filter(pk=prior.pk), inv, request.user)
        if prior.creation_fingerprint != fingerprint:
            return Response({"detail": "This request ID already belongs to a different assertion."}, status=409)
        return Response(record)
    resolved = resolved_ids(inv, request.user)
    source, target = fields["source_id"], fields["target_id"]
    if source not in resolved or target not in resolved:
        raise Http404
    if resolved[source] == resolved[target]:
        raise serializers.ValidationError({"target_id": "Choose two distinct entities for this relationship."})
    anchors = fields.pop("anchor_ids")
    row = Relationship.objects.create(investigation=inv, request_id=request_id, creation_fingerprint=fingerprint, **fields)
    checked = set()
    replace_citations(row, anchors, inv, request.user, checked)
    record = _detail(rows.filter(pk=row.pk), inv, request.user, resolved=resolved, verified_originals=checked)
    return Response(record, status=201)


@never_cache
@api_view(["GET", "PATCH", "DELETE"])
@transaction.atomic
def relationship(request, investigation_id, relationship_id):
    inv = _investigation(request.user, investigation_id, lock=request.method != "GET")
    rows = readable_relationships(inv, request.user).filter(pk=relationship_id)
    row = get_object_or_404(rows)
    if request.method == "DELETE":
        row.retracted_at = timezone.now()
        row.save(update_fields=["retracted_at"])
        return Response(status=204)
    checked = set()
    if request.method == "PATCH":
        form = AssertionFields(data=request.data, partial=True)
        form.is_valid(raise_exception=True)
        fields = dict(form.validated_data)
        if not fields:
            raise serializers.ValidationError("Choose an assertion field to update.")
        changes = ["citations" if key == "anchor_ids" else key for key in sorted(fields)]
        if "confidence" in fields:
            changes[changes.index("confidence")] = f"confidence {row.confidence} → {fields['confidence']}"
        request._request.audit_action = "Update · relationships · " + ", ".join(changes)
        if "anchor_ids" in fields:
            replace_citations(row, fields.pop("anchor_ids"), inv, request.user, checked)
        for key, value in fields.items():
            setattr(row, key, value)
        row.save(update_fields=[*fields, "updated_at"])
    return Response(_detail(rows, inv, request.user, verified_originals=checked))
