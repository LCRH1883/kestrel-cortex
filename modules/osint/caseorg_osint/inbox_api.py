"""Inbox pagination, source inspection, citations and atomic personal review decisions."""

from collections import defaultdict

from django.db import transaction
from django.db.models import F
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.decorators.cache import never_cache
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.response import Response

from .api import _investigation
from .audit import record
from .documents import scope
from .evidence_api import AnchorSerializer
from .local_search import personal_searches, visible_hits
from .review_match import match_context, pin_match
from .review_models import SearchHit

PAGE_SIZE = 25


class InboxFields(serializers.Serializer):
    state = serializers.ChoiceField(choices=[*SearchHit.State.values, "all"], default="new")
    search = serializers.IntegerField(min_value=1, required=False)
    page = serializers.IntegerField(min_value=1, max_value=2_147_483_647, default=1)


class Revision(serializers.Serializer):
    id = serializers.IntegerField(min_value=1)
    revision = serializers.IntegerField(min_value=1)


class Decision(serializers.Serializer):
    hits = Revision(many=True, min_length=1, max_length=PAGE_SIZE)
    state = serializers.ChoiceField(choices=("new", "following", "reviewed", "dismissed"))
    note = serializers.CharField(max_length=1200, allow_blank=True, required=False)
    follow_up_on = serializers.DateField(required=False, allow_null=True)

    def validate(self, fields):
        items = fields["hits"]
        if len({item["id"] for item in items}) != len(items):
            raise serializers.ValidationError("Select each match once.")
        if len(items) > 1 and "note" in fields:
            raise serializers.ValidationError("Edit one review note at a time.")
        if fields.get("follow_up_on") and fields["state"] != SearchHit.State.FOLLOWING:
            raise serializers.ValidationError("Choose Follow up to set a reminder date.")
        return fields


def hit_record(hit):
    source = hit.acquisition
    return {
        "id": hit.pk, "search_id": hit.search_id, "name": hit.search.name, "state": hit.state,
        "note": hit.note, "revision": hit.revision, "follow_up_on": hit.follow_up_on, "updated_at": hit.updated_at,
        "original_id": hit.acquisition_id, "title": source.title, "filename": source.filename,
        "version": source.version, "imported_at": source.created_at, "page": hit.page, "visual_page": hit.visual_page,
        "transcript_line": hit.transcript_line,
        "record": hit.record.number if hit.record_id else None,
        "edition": source.public_dataset.edition if hit.record_id else None,
    }


def inbox(inv, user):
    return visible_hits(inv, user).select_related(
        "search", "acquisition__public_dataset", "record",
    ).defer("record__values", "acquisition__public_dataset__columns", "acquisition__public_dataset__mapping")


def _page_items(rows, inv, user):
    # Verify each distinct CSV once per page. Even a max-size row needs only a short label
    # and identifier here. An unavailable edition must not block review of other originals.
    requested = defaultdict(set)
    for row in rows:
        if row.record_id:
            requested[row.acquisition_id].add(row.record_id)
    labels = {}
    for dataset in scope.datasets(inv, user).filter(pk__in=requested):
        try:
            with scope.verified_stream(dataset.acquisition):
                mapped = [dataset.mapping[key] for key in ("label", "identifier") if dataset.mapping.get(key) is not None]
                fields = [f"values__{index}" for index in dict.fromkeys(mapped)]
                for pk, *values in dataset.records.filter(pk__in=requested[dataset.pk]).values_list("pk", *fields):
                    labels[pk] = " · ".join(v if len(v) <= 100 else v[:99] + "…" for v in values if v)
        except scope.SourceUnavailable:
            continue
    return [{**hit_record(row), "record_label": labels.get(row.record_id)} for row in rows]


@never_cache
@api_view(["GET"])
def matches(request, investigation_id):
    inv = _investigation(request.user, investigation_id)
    form = InboxFields(data=request.query_params)
    form.is_valid(raise_exception=True)
    fields = form.validated_data
    rows = inbox(inv, request.user)
    if search_id := fields.get("search"):
        search = get_object_or_404(personal_searches(inv, request.user), pk=search_id)
        rows = rows.filter(search=search)
    if fields["state"] != "all":
        rows = rows.filter(state=fields["state"])
    order = ["-acquisition_id", "record__number", "pk"]
    if fields["state"] == SearchHit.State.FOLLOWING:
        order.insert(0, F("follow_up_on").asc(nulls_last=True))
    total = rows.count()
    page = min(fields["page"], max(1, (total + PAGE_SIZE - 1) // PAGE_SIZE))
    start = (page - 1) * PAGE_SIZE
    items = list(rows.order_by(*order)[start:start + PAGE_SIZE])
    return Response({"matches": _page_items(items, inv, request.user),
                     "total": total, "page": page, "page_size": PAGE_SIZE})


@never_cache
@api_view(["GET"])
def inspect_match(request, investigation_id, hit_id):
    inv = _investigation(request.user, investigation_id)
    hit = get_object_or_404(inbox(inv, request.user), pk=hit_id)
    context = match_context(hit, inv, request.user)
    return Response({**hit_record(hit), "context": context, "sha256": hit.acquisition.sha256})


@never_cache
@api_view(["POST"])
@transaction.atomic
def cite(request, investigation_id, hit_id):
    inv = _investigation(request.user, investigation_id, lock=True)
    hit = get_object_or_404(visible_hits(inv, request.user).select_related("search"), pk=hit_id)
    return Response(AnchorSerializer(pin_match(hit, inv, request.user)).data)


@never_cache
@api_view(["POST"])
@transaction.atomic
def decide(request, investigation_id):
    inv = _investigation(request.user, investigation_id, lock=True)
    form = Decision(data=request.data)
    form.is_valid(raise_exception=True)
    fields = form.validated_data
    versions = {item["id"]: item["revision"] for item in fields["hits"]}
    rows = list(visible_hits(inv, request.user).filter(pk__in=versions).select_related("acquisition")
                .select_for_update(of=("self", "acquisition")).order_by("acquisition_id", "pk"))
    if len(rows) != len(versions):
        raise Http404
    if any(versions[row.pk] != row.revision for row in rows):
        return Response({"detail": "A review changed in another window. Refresh the queue before saving."}, status=409)
    now = timezone.now()
    for row in rows:
        row.state = fields["state"]
        row.note = fields.get("note", row.note)
        row.follow_up_on = (fields.get("follow_up_on", row.follow_up_on)
                            if row.state == SearchHit.State.FOLLOWING else None)
        row.revision += 1
        row.updated_at = now
    SearchHit.objects.bulk_update(rows, ["state", "note", "follow_up_on", "revision", "updated_at"])
    for row in rows:
        record(request.user, inv.pk, "Review · " + row.state, hit_id=row.pk)
    request._request.action_recorded = True
    return Response({"updated": len(rows)})
