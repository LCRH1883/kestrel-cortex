"""List and edit this proceeding's importance flags."""

from django.db import transaction
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding
from caseorg_core.transcripts import places

from . import flags, scope
from .models import EvidenceFlag, EvidenceItem


class FlagQuery(serializers.Serializer):
    q = serializers.CharField(required=False, allow_blank=True, max_length=5000)
    importance = serializers.ChoiceField(EvidenceFlag.Importance.choices, required=False)
    kind = serializers.ChoiceField(["file", "passage"], required=False)
    label = serializers.CharField(required=False, max_length=30)
    page = serializers.IntegerField(min_value=1, max_value=2**31 - 1, default=1)
    page_size = serializers.IntegerField(min_value=1, max_value=500, default=50)
    linked = serializers.ChoiceField(["yes", "no"], required=False)
    direction = serializers.ChoiceField(["supports", "contradicts", "context"], required=False)
    target = serializers.CharField(required=False, max_length=20)


class FlagInput(serializers.Serializer):
    label = serializers.CharField(max_length=30)
    anchor_id = serializers.IntegerField(min_value=1, max_value=2**63 - 1, allow_null=True)
    importance = serializers.ChoiceField(EvidenceFlag.Importance.choices, allow_null=True)
    note = serializers.CharField(required=False, allow_blank=True, max_length=5000, trim_whitespace=False)


def _payload(flag: EvidenceFlag) -> dict:
    anchor = flag.anchor
    return {
        "label": flag.evidence_item.label,
        "title": flag.evidence_item.title,
        "anchor_id": flag.anchor_id,
        "version": anchor.version.number if anchor else None,
        "page_start": anchor.page_start if anchor else None,
        "quote": anchor.quote if anchor else "",
        **(places.words_field(anchor) if anchor else {}),
        "importance": flag.importance,
        "note": flag.note,
    }


def _list_flags(proceeding: Proceeding, params) -> dict:
    form = FlagQuery(data=params)
    form.is_valid(raise_exception=True)
    data = form.validated_data
    rows = flags.visible_flags(proceeding).filter(importance__isnull=False)
    if label := data.get("label"):
        try:
            item = scope.item_or_404(proceeding, label)
        except Http404:
            return {"results": [], "count": 0}
        rows = rows.filter(evidence_item=item)
    if importance := data.get("importance"):
        rows = rows.filter(importance=importance)
    if kind := data.get("kind"):
        rows = rows.filter(anchor__isnull=kind == "file")
    if q := data.get("q"):
        rows = rows.filter(
            Q(evidence_item__title__icontains=q)
            | Q(evidence_item__label__icontains=q)
            | Q(anchor__quote__icontains=q)
            | Q(note__icontains=q)
        )
    rows = flags.filter_links(
        rows, proceeding, linked=data.get("linked"), direction=data.get("direction"), target=data.get("target"),
    ).select_related("evidence_item", "anchor__version").order_by("evidence_item__label", "anchor_id", "pk")
    start = (data["page"] - 1) * data["page_size"]
    page = list(rows[start:start + data["page_size"]])
    places.prime([flag.anchor for flag in page])  # a transcript's words, looked up together
    return {"results": [_payload(flag) for flag in page], "count": rows.count()}


@transaction.atomic
def _set_flag(proceeding: Proceeding, data: dict) -> None:
    item = scope.item_or_404(proceeding, data["label"])
    # Serialize writes to an item so a concurrent clear and upsert use the same key.
    get_object_or_404(EvidenceItem.objects.select_for_update(no_key=True), pk=item.pk)
    get_object_or_404(scope.visible_items(proceeding), pk=item.pk)
    if data["anchor_id"] is not None:
        get_object_or_404(
            flags.visible_anchors(proceeding), pk=data["anchor_id"], version__evidence_item=item,
        )
    key = {"proceeding": proceeding, "evidence_item": item, "anchor_id": data["anchor_id"]}
    if data["importance"] is None:
        EvidenceFlag.objects.filter(importance__isnull=False, **key).update(importance=None, note="")
    else:
        defaults = {"importance": data["importance"]}
        if "note" in data:
            defaults["note"] = data["note"]
        EvidenceFlag.objects.update_or_create(**key, defaults=defaults)


@api_view(["GET", "POST"])
@permission_classes([IsAuthenticated])
def evidence_flags(request, code: str) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    if request.method == "GET":
        return Response(_list_flags(proceeding, request.query_params))
    form = FlagInput(data=request.data)
    form.is_valid(raise_exception=True)
    _set_flag(proceeding, form.validated_data)
    return Response(status=204)
