"""Investigation-scoped entity evidence, manual comparisons and reversible reviews."""
from django.db import transaction
from django.db.models import Q, TextField
from django.db.models.functions import Cast
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.views.decorators.cache import never_cache
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.response import Response

from . import entity_service
from .api import _investigation
from .documents import scope
from .entity_models import Entity, EntityMatch
from .entity_scope import entity_evidence, match_groups, readable_entities, readable_matches


class ManualFields(serializers.Serializer):
    request_id = serializers.UUIDField()
    kind = serializers.ChoiceField(choices=Entity.Kind)
    label = serializers.CharField(max_length=240)
    aliases = serializers.ListField(child=serializers.CharField(max_length=240), max_length=20, default=list)
    anchor_id = serializers.IntegerField(min_value=1)
    namespace = serializers.CharField(max_length=512, allow_blank=True, default="")
    identifier = serializers.CharField(max_length=240, allow_blank=True, default="")
    identifier_anchor_id = serializers.IntegerField(min_value=1, allow_null=True, required=False)


class RecordFields(serializers.Serializer):
    dataset_id = serializers.IntegerField(min_value=1)
    record = serializers.IntegerField(min_value=2)
    kind = serializers.ChoiceField(choices=Entity.Kind)
    namespace = serializers.CharField(max_length=512, allow_blank=True, default="")


class ListFields(serializers.Serializer):
    original_id = serializers.IntegerField(min_value=1, required=False)
    anchor_id = serializers.IntegerField(min_value=1, required=False)
    page = serializers.IntegerField(min_value=1, max_value=2147483647, default=1)
    page_size = serializers.IntegerField(min_value=1, max_value=100, default=25)
    q = serializers.CharField(max_length=240, allow_blank=True, default="")


class CompareFields(serializers.Serializer):
    compare = serializers.IntegerField(min_value=1, required=False)


class MatchFields(serializers.Serializer):
    other_id = serializers.IntegerField(min_value=1)
    decision = serializers.ChoiceField(choices=EntityMatch.Decision)
    reason = serializers.CharField(max_length=500, allow_blank=True, default="")


def fields(form_type, data):
    form = form_type(data=data)
    form.is_valid(raise_exception=True)
    return form.validated_data


def entity_record(entity, investigation, user, groups, checked):
    if entity.pk not in groups.resolved:
        raise Http404
    evidence = entity_evidence(entity, investigation, user, verified_originals=checked)
    return {
        "id": entity.pk, "kind": entity.kind, "label": entity.label, "aliases": entity.aliases,
        "namespace": entity.namespace, "identifier": entity.identifier, "resolved_id": groups.resolved[entity.pk],
        "citations": [{"id": anchor.pk, "original_id": anchor.acquisition_id, "filename": anchor.acquisition.filename,
                       "version": anchor.acquisition.version, "locator": anchor.locator, "quote": anchor.quote}
                      for anchor in evidence],
    }


def review_record(row, groups):
    if row.left_id not in groups.resolved or row.right_id not in groups.resolved:
        raise Http404
    return {
        "id": row.pk, "left_id": row.left_id, "right_id": row.right_id, "decision": row.decision,
        "reason": row.reason, "created_at": row.created_at, "undone_at": row.undone_at,
        "effective": row.undone_at is None and row.pk not in groups.blocked,
    }


def create_response(entity, new, investigation, user):
    groups = match_groups(investigation, user)
    return Response(entity_record(entity, investigation, user, groups, set()), status=201 if new else 200)


@never_cache
@api_view(["GET", "POST"])
def entities(request, investigation_id):
    user = request.user
    if request.method == "POST":
        args = fields(ManualFields, request.data)
        with transaction.atomic():
            inv = _investigation(user, investigation_id, lock=True)
            entity, new = entity_service.from_anchor(inv, user, **args)
            return create_response(entity, new, inv, user)
    inv = _investigation(user, investigation_id)
    allowed = readable_entities(inv, user)
    params = fields(ListFields, request.query_params)
    if original_id := params.get("original_id"):
        scope.original(original_id, inv, user)
        allowed = allowed.filter(Q(anchor__acquisition_id=original_id) | Q(identifier_anchor__acquisition_id=original_id))
    if anchor_id := params.get("anchor_id"):
        anchors = scope.source_anchors(inv, user)
        if original_id:
            anchors = anchors.filter(acquisition_id=original_id)
        get_object_or_404(anchors, pk=anchor_id)
        allowed = allowed.filter(Q(anchor_id=anchor_id) | Q(identifier_anchor_id=anchor_id))
    if query := params["q"]:
        allowed = allowed.annotate(alias_text=Cast("aliases", TextField())).filter(
            Q(label__icontains=query) | Q(alias_text__icontains=query) | Q(identifier__icontains=query)
            | Q(name_keys__contains=[entity_service.name_key(query)]),
        )
    page, size = params["page"], params["page_size"]
    groups = match_groups(inv, user)
    checked = set()
    selected = allowed.order_by("label", "pk")[(page - 1) * size:page * size]
    return Response({"entities": [entity_record(e, inv, user, groups, checked) for e in selected],
                     "total": allowed.count(), "page": page, "page_size": size})


@never_cache
@api_view(["POST"])
@transaction.atomic
def from_record(request, investigation_id):
    inv = _investigation(request.user, investigation_id, lock=True)
    entity, new = entity_service.from_record(inv, request.user, **fields(RecordFields, request.data))
    return create_response(entity, new, inv, request.user)


@never_cache
@api_view(["GET"])
def detail(request, investigation_id, entity_id):
    user = request.user
    inv = _investigation(user, investigation_id)
    allowed = readable_entities(inv, user)
    entity = get_object_or_404(allowed, pk=entity_id)
    reviews = readable_matches(inv, allowed).filter(Q(left=entity) | Q(right=entity)).order_by("-pk")
    groups = match_groups(inv, user)
    checked = set()
    record = entity_record(entity, inv, user, groups, checked)
    root = groups.resolved[entity.pk]
    member_ids = [pk for pk, representative in groups.resolved.items() if representative == root]
    members = allowed.filter(pk__in=member_ids).order_by("pk")
    params = fields(CompareFields, request.query_params)
    if other := params.get("compare"):
        if other == entity.pk:
            raise serializers.ValidationError({"compare": "Choose a second entity."})
        comparisons = [get_object_or_404(allowed, pk=other)]
    else:
        comparisons = entity_service.possible_matches(entity, allowed, groups, reviews)
    candidates = []
    for other in comparisons:
        reasons, conflict = entity_service.compare(entity, other)
        candidates.append({"entity": entity_record(other, inv, user, groups, checked),
                           "reasons": reasons, "identifier_conflict": conflict})
    return Response({"entity": record, "members": [entity_record(e, inv, user, groups, checked) for e in members],
                     "candidates": candidates, "decisions": [review_record(r, groups) for r in reviews]})


@never_cache
@api_view(["POST"])
@transaction.atomic
def match(request, investigation_id, entity_id):
    inv = _investigation(request.user, investigation_id, lock=True)
    row, created = entity_service.decide(inv, request.user, entity_id, **fields(MatchFields, request.data))
    return Response(review_record(row, match_groups(inv, request.user)), status=201 if created else 200)


@never_cache
@api_view(["POST"])
@transaction.atomic
def undo(request, investigation_id, entity_id, decision_id):
    inv = _investigation(request.user, investigation_id, lock=True)
    row = entity_service.undo(inv, request.user, entity_id, decision_id)
    return Response(review_record(row, match_groups(inv, request.user)))
