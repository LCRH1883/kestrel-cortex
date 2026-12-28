"""Investigation-only navigation. No external services, query history or secondary search index."""

from django.db.models import Count, F, Q, Window
from django.db.models.functions import Coalesce
from django.http import Http404
from django.utils import timezone
from django.views.decorators.cache import never_cache
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.response import Response

from .api import _investigation
from .documents import scope
from .explorer import (
    ACTIVITY_KINDS, BACKLINK_KINDS, CREATED, SEARCH_FIELDS, Results, group, related_rows, scoped_rows, search_rows,
)
from .review.policy import open_investigations
from .work_service import ACTIVE_STATUSES, readable_work_items, work_page


class SearchFields(serializers.Serializer):
    q = serializers.CharField(max_length=160)
    kind = serializers.ChoiceField(choices=tuple(SEARCH_FIELDS), required=False)
    page = serializers.IntegerField(min_value=1, max_value=1_000_000, default=1)

    def validate_q(self, value):
        if any(ord(c) < 32 for c in value):
            raise serializers.ValidationError("Use a single line of text.")
        return value


class BacklinkFields(serializers.Serializer):
    anchor_id = serializers.IntegerField(min_value=1, max_value=2**63-1, required=False)
    kind = serializers.ChoiceField(choices=BACKLINK_KINDS, required=False)
    page = serializers.IntegerField(min_value=1, max_value=1_000_000, default=1)


class DayFields(serializers.Serializer):
    today = serializers.DateField(default=timezone.localdate)


@never_cache
@api_view(["GET"])
def search(request, investigation_id):
    inv = _investigation(request.user, investigation_id)
    form = SearchFields(data=request.query_params)
    form.is_valid(raise_exception=True)
    fields = form.validated_data
    return Response(_matches(inv, request.user, fields))


def _matches(inv, user, fields):
    results = Results(inv, user, fields["q"])
    selected = fields.get("kind")
    groups = []
    for kind in ([selected] if selected else SEARCH_FIELDS):
        matches = search_rows(kind, inv, user, results.query)
        page = group(results, kind, matches, fields["page"] if selected else 1, 20 if selected else 3)
        if page["total"]:
            groups.append(page)
    return {"groups": groups, "total": sum(g["total"] for g in groups)}


@never_cache
@api_view(["GET"])
def workspace_search(request):
    form = SearchFields(data=request.query_params)
    form.is_valid(raise_exception=True)
    fields = form.validated_data
    # Bound verification work per request, even for a common search across many large vaults.
    rows = open_investigations(request.user).order_by("title", "pk")
    size = 5
    total = rows.count()
    page = min(fields["page"], max(1, (total + size - 1) // size))
    start = (page - 1) * size
    matches = []
    for inv in rows[start:start + size]:
        result = _matches(inv, request.user, {**fields, "page": 1})
        if result["total"]:
            matches.append({"id": inv.pk, "title": inv.title, **result})
    return Response({"matches": matches, "page": page, "page_size": size, "total": total})


@never_cache
@api_view(["GET"])
def backlinks(request, investigation_id, source_id):
    inv = _investigation(request.user, investigation_id)
    form = BacklinkFields(data=request.query_params)
    form.is_valid(raise_exception=True)
    fields = form.validated_data
    anchor_id = fields.get("anchor_id")
    source = scope.original(source_id, inv, request.user)
    results = Results(inv, request.user)
    if anchor_id:
        if not scope.source_anchors(inv, request.user).filter(pk=anchor_id, acquisition=source).exists():
            raise Http404
        scope.verify_anchor(anchor_id, inv, request.user)
    else:
        results.check(source)
    kinds = [fields["kind"]] if "kind" in fields else BACKLINK_KINDS
    return Response({"groups": [
        group(results, kind, related_rows(kind, inv, request.user, source_id, anchor_id), fields["page"], 10)
        for kind in kinds
    ]})


def _recent(rows, kind, limit):
    if kind == "reports":
        return len(rows), [(r.created_at, kind, r) for r in rows[:limit]]
    field = F("created_at") if kind in CREATED else F("updated_at")
    if kind in ("research", "references"):
        field = Coalesce("updated_at", "created_at")
    # Include old undated rows in the totals, but never assign them an invented edit date.
    recent = list(rows.annotate(activity_at=field, n_rows=Window(Count("pk")))
                  .order_by(F("activity_at").desc(nulls_last=True), "-pk")[:limit])
    return (recent[0].n_rows if recent else 0), [(r.activity_at, kind, r) for r in recent if r.activity_at]


@never_cache
@api_view(["GET"])
def dashboard(request, investigation_id):
    inv = _investigation(request.user, investigation_id)
    form = DayFields(data=request.query_params)
    form.is_valid(raise_exception=True)
    today = form.validated_data["today"]
    results = Results(inv, request.user)
    counts, recent = {}, []
    limit = 8
    for kind in ACTIVITY_KINDS:
        counts[kind], candidates = _recent(scoped_rows(kind, inv, request.user), kind, limit)
        recent.extend(candidates)
    recent.sort(key=lambda item: item[0], reverse=True)
    items = [{**results.describe(kind, row), "at": at} for at, kind, row in recent[:limit]]
    work = work_page(inv, request.user, {"status": "active", "page": 1, "page_size": 5})
    metrics = readable_work_items(inv, request.user).filter(status__in=ACTIVE_STATUSES).aggregate(
        overdue=Count("pk", filter=Q(due_on__lt=today)),
        due_today=Count("pk", filter=Q(due_on=today)),
        follow_up=Count("pk", filter=Q(follow_up_on__lte=today)),
    )
    findings = scoped_rows("findings", inv, request.user)
    hypotheses = scoped_rows("hypotheses", inv, request.user).exclude(status="rejected")
    attention = {}
    for label, kind, rows in (
        ("Unresolved leads", "work", readable_work_items(inv, request.user).filter(kind="lead", status__in=ACTIVE_STATUSES)),
        ("Overdue work", "work", readable_work_items(inv, request.user).filter(status__in=ACTIVE_STATUSES, due_on__lt=today)),
        ("Contradictory citations", "findings", findings.filter(citations__role="contradicts")),
        ("Findings without citations", "findings", findings.filter(citations__isnull=True)),
        ("Evidence gaps", "hypotheses", hypotheses.exclude(gaps="")),
    ):
        attention[label] = group(results, kind, rows.distinct(), 1, 3)
    return Response({"counts": counts, "recent": items, "attention": attention,
                     "work": {"total": work["total"], "items": work["items"], **metrics}})
