"""Investigation work with scoped citations and optimistic editing."""

from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.decorators.cache import never_cache
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.response import Response

from .api import _investigation
from .journal_service import entry_citations, readable_entries
from .work_fields import WorkFields, work_fingerprint
from .work_models import WorkItem
from .work_service import (
    CLOSED_STATUSES,
    detail_record,
    readable_work_items,
    replace_citations,
    verified_citations,
    work_detail,
    work_page,
)


class WorkQuery(serializers.Serializer):
    page = serializers.IntegerField(min_value=1, max_value=2_147_483_647, default=1)
    page_size = serializers.IntegerField(min_value=1, max_value=50, default=20)
    q = serializers.CharField(max_length=160, allow_blank=True, required=False)
    kind = serializers.ChoiceField(choices=WorkItem.Kind.choices, required=False)
    priority = serializers.ChoiceField(choices=WorkItem.Priority.choices, required=False)
    status = serializers.ChoiceField(choices=["active", "closed", "all", *WorkItem.Status.values], default="all")
    due = serializers.ChoiceField(choices=["overdue", "today", "upcoming", "follow_up", "unscheduled"], required=False)
    today = serializers.DateField(default=timezone.localdate)
    original_id = serializers.IntegerField(min_value=1, required=False)
    research_id = serializers.IntegerField(min_value=1, required=False)
    anchor_id = serializers.IntegerField(min_value=1, required=False)


class CreateWork(WorkFields):
    request_id = serializers.UUIDField()
    research_id = serializers.IntegerField(min_value=1, required=False)
    research_revision = serializers.IntegerField(min_value=1, required=False)

    def validate(self, fields):
        if ("research_id" in fields) != ("research_revision" in fields):
            raise serializers.ValidationError("Choose a saved research entry and its revision together.")
        return fields


class ChangeWork(WorkFields):
    revision = serializers.IntegerField(min_value=1)

    def validate(self, fields):
        if "revision" not in fields:
            raise serializers.ValidationError({"revision": "Reload this item before editing it."})
        if len(fields) == 1:
            raise serializers.ValidationError("Choose a field to update.")
        return fields


@never_cache
@api_view(["GET", "POST"])
def work(request, investigation_id):
    if request.method == "POST":
        return create_work(request, investigation_id)
    inv = _investigation(request.user, investigation_id)
    form = WorkQuery(data=request.query_params)
    form.is_valid(raise_exception=True)
    return Response(work_page(inv, request.user, form.validated_data))


@transaction.atomic
def create_work(request, investigation_id):
    inv = _investigation(request.user, investigation_id, lock=True)
    form = CreateWork(data=request.data)
    form.is_valid(raise_exception=True)
    fields = dict(form.validated_data)
    request_id = fields.pop("request_id")
    fingerprint = work_fingerprint(fields)
    prior = WorkItem.objects.filter(investigation=inv, request_id=request_id).values_list("pk", flat=True).first()
    if prior:
        row = get_object_or_404(readable_work_items(inv, request.user), pk=prior)
        if row.creation_fingerprint != fingerprint:
            return Response({"detail": "This request ID already belongs to a different task or lead."}, status=409)
        return Response(work_detail(row, inv, request.user))

    ids = fields.pop("anchor_ids")
    if "research_id" in fields:
        entry = get_object_or_404(readable_entries(inv, request.user).select_for_update(), pk=fields["research_id"])
        if entry.revision != fields["research_revision"]:
            return Response({"detail": "The journal entry changed. Reopen it to review its next step."}, status=409)
        refs = {item["anchor_id"]: item for item in entry_citations(inv, request.user, entry, ids, lock=True)}
    else:
        refs = verified_citations(inv, request.user, ids, lock=True)
    if fields["status"] in CLOSED_STATUSES:
        fields["closed_at"] = timezone.now()
    row = WorkItem.objects.create(
        investigation=inv, request_id=request_id, creation_fingerprint=fingerprint, **fields,
    )
    replace_citations(row, ids)
    return Response(detail_record(row, list(refs.values())), status=201)


@never_cache
@api_view(["GET", "PATCH"])
@transaction.atomic
def work_item(request, investigation_id, item_id):
    inv = _investigation(request.user, investigation_id, lock=request.method == "PATCH")
    row = get_object_or_404(readable_work_items(inv, request.user), pk=item_id)
    if request.method == "GET":
        return Response(work_detail(row, inv, request.user))

    form = ChangeWork(data=request.data, partial=True)
    form.is_valid(raise_exception=True)
    fields = dict(form.validated_data)
    if fields.pop("revision") != row.revision:
        return Response({"detail": "This item has changed. Reload it before saving your edits."}, status=409)

    if fields.get("kind", row.kind) != row.kind:
        if row.kind != WorkItem.Kind.LEAD:
            raise serializers.ValidationError({"kind": "Only a lead can be converted to a task."})
        row.converted_at = timezone.now()
    if fields.get("status", row.status) in CLOSED_STATUSES:
        row.closed_at = row.closed_at or timezone.now()
    else:
        row.closed_at = None

    # Verify existing citations too, even when a change would remove them.
    previous = list(row.citations.order_by("anchor_id").values_list("anchor_id", flat=True))
    ids = fields.pop("anchor_ids", previous)
    refs = verified_citations(inv, request.user, sorted(set(previous) | set(ids)), lock=True)
    if previous != ids:
        replace_citations(row, ids)
    for name, value in fields.items():
        setattr(row, name, value)
    row.revision += 1
    row.save()
    return Response(detail_record(row, [refs[pk] for pk in ids]))
