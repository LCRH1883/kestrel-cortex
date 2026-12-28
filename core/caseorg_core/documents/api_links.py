"""Case-specific links between evidence items, independent of grants and attachment provenance."""

from collections import defaultdict

from django.db import transaction
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core import audit
from caseorg_core.audit import actions
from caseorg_core.cases.models import Proceeding

from . import numbering, scope
from .models import EvidenceItem, EvidenceLink, EvidenceRelationship


def related_types(proceeding: Proceeding, item: EvidenceItem | None = None) -> dict[int, dict[str, str]]:
    """Read both directions in one query. An unavailable endpoint hides the entire link."""
    visible = scope.visible_items(proceeding).filter(area=numbering.EVIDENCE_AREA)
    links = EvidenceLink.objects.filter(proceeding=proceeding, first__in=visible, second__in=visible)
    if item is not None:
        links = links.filter(Q(first=item) | Q(second=item))
    related = defaultdict(dict)
    for first, second, a, b, relationship in links.values_list(
        "first_id", "second_id", "first__label", "second__label", "relationship",
    ):
        related[first][b] = relationship
        related[second][a] = EvidenceLink.inverse(relationship)
    return related


def link_summary(related: dict[str, str]) -> dict:
    return {"related_labels": sorted(related), "related_types": related}


class RelationshipForm(serializers.Serializer):
    relationship = serializers.ChoiceField(choices=EvidenceRelationship.choices)


class LinkForm(serializers.Serializer):
    relationship = serializers.ChoiceField(choices=EvidenceRelationship.choices, default=EvidenceRelationship.RELATED)
    label = serializers.CharField(max_length=30, required=False)
    labels = serializers.ListField(
        child=serializers.CharField(max_length=30), min_length=1, max_length=99, required=False,
    )

    def validate(self, attrs):
        if ("label" in attrs) == ("labels" in attrs):
            raise serializers.ValidationError({"detail": "Choose an evidence item or a list of items."})
        return attrs


def _pair(proceeding: Proceeding, item: EvidenceItem, other: EvidenceItem):
    if item.area != numbering.EVIDENCE_AREA or other.area != numbering.EVIDENCE_AREA:
        raise Http404("No such evidence in this proceeding")
    if item.pk == other.pk:
        raise serializers.ValidationError({"detail": "Choose a different evidence item to link."})
    first, second = sorted((item.pk, other.pk))
    return {"proceeding": proceeding, "first_id": first, "second_id": second}


def _orient(relationship: str, item: EvidenceItem, other: EvidenceItem) -> str:
    """Convert either way between the caller's perspective and the stored pair."""
    return relationship if item.pk < other.pk else EvidenceLink.inverse(relationship)


@api_view(["POST"])
@transaction.atomic
def link_evidence(request: Request, code: str, label: str) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    form = LinkForm(data=request.data)
    form.is_valid(raise_exception=True)
    data = form.validated_data
    item = scope.item_or_404(proceeding, label)
    if "labels" in data:
        # A batch comes from the current case list. Reject stale selections together.
        labels = list(dict.fromkeys(data["labels"]))
        visible = {
            row.label: row
            for row in scope.visible_items(proceeding).filter(area=numbering.EVIDENCE_AREA, label__in=labels)
        }
        if len(visible) != len(labels):
            raise Http404("One or more selected items are no longer available in this case.")
        others = [visible[key] for key in labels]
    else:
        # Individual references may use a historical label.
        others = [scope.item_or_404(proceeding, data["label"])]

    created, existing = [], []
    # Stable order for overlapping requests. Save each pair normally for sync and audit.
    for other in sorted(others, key=lambda row: row.pk):
        _, added = EvidenceLink.objects.get_or_create(
            **_pair(proceeding, item, other),
            defaults={"relationship": _orient(data["relationship"], item, other)},
        )
        if added:
            created.append(other.label)
            audit.record(request.user, actions.EVIDENCE_LINKED, target=item, proceeding=proceeding,
                         detail={"other": other.label, "relationship": data["relationship"]})
        else:
            existing.append(other.label)
    result = {"created": created, "existing": existing} if "labels" in data else {"created": bool(created)}
    return Response(result, status=201 if created else 200)


@api_view(["PATCH", "DELETE"])
@transaction.atomic
def evidence_link(request: Request, code: str, label: str, other_label: str) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    item = scope.item_or_404(proceeding, label)
    other = scope.item_or_404(proceeding, other_label)
    pair = _pair(proceeding, item, other)
    link = EvidenceLink.objects.select_for_update().filter(**pair).first()
    if link is None:
        if request.method == "DELETE":
            return Response(status=204)
        raise Http404("These items are no longer linked.")

    previous = _orient(link.relationship, item, other)
    if request.method == "DELETE":
        link.delete()
        audit.record(request.user, actions.EVIDENCE_UNLINKED, target=item, proceeding=proceeding,
                     detail={"other": other.label, "relationship": previous})
        return Response(status=204)

    form = RelationshipForm(data=request.data)
    form.is_valid(raise_exception=True)
    relationship = form.validated_data["relationship"]
    if previous != relationship:
        link.relationship = _orient(relationship, item, other)
        link.save(update_fields=["relationship"])
        audit.record(request.user, actions.EVIDENCE_LINK_CHANGED, target=item, proceeding=proceeding,
                     detail={"other": other.label, "previous": previous, "relationship": relationship})
    return Response({"relationship": relationship})
