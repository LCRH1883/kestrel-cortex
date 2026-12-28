"""Personal saved searches, grouped inbox counts and manual recovery of pending checks."""

from collections import defaultdict

from django.db import transaction
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.decorators.cache import never_cache
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.response import Response

from .api import _investigation
from .documents import scope
from .local_search import after_import, check_pending, check_search, newest_id, personal_searches, visible_hits
from .review_alerts import SummaryFields, due_findings, due_flags
from .review_models import SavedSearch, SearchHit


class NewSearch(serializers.Serializer):
    name = serializers.CharField(max_length=100)
    query = serializers.CharField(max_length=160)
    target = serializers.ChoiceField(choices=SavedSearch.Target.choices)
    dataset_id = serializers.IntegerField(min_value=1, required=False)
    alert_existing = serializers.BooleanField(default=False)


class ChangeSearch(serializers.Serializer):
    name = serializers.CharField(max_length=100, required=False)
    active = serializers.BooleanField(required=False)


def search_info(row):
    return {"id": row.pk, "name": row.name, "target": row.target, "query": row.query,
            "active": row.active, "single_series": row.series is not None, "created_at": row.created_at,
            "checked_at": row.checked_at}


def summary(inv, user, params):
    form = SummaryFields(data=params)
    form.is_valid(raise_exception=True)
    today = form.validated_data["today"]
    searches = list(personal_searches(inv, user).order_by("name", "pk"))
    latest = newest_id(inv, user) if searches else 0
    counts = dict.fromkeys(SearchHit.State.values, 0)
    by_search = defaultdict(dict)
    due = 0
    series = {row.series for row in searches if row.series}
    titles = {}
    if series:
        editions = scope.datasets(inv, user).filter(acquisition__series__in=series).order_by("pk")
        titles = dict(editions.values_list("acquisition__series", "acquisition__title"))
    if searches:
        grouped = visible_hits(inv, user).values("search_id", "state").annotate(
            total=Count("pk"), due=Count("pk", filter=Q(follow_up_on__lte=today)),
        )
        for group in grouped:
            state, total = group["state"], group["total"]
            counts[state] += total
            by_search[group["search_id"]][state] = total
            due += group["due"]
    return {
        "searches": [{**search_info(row), "counts": by_search[row.pk],
                      "dataset_title": titles.get(row.series, "")} for row in searches],
        "counts": counts, "due": due,
        "flags_due": due_flags(inv, user, today).count(),
        "findings_due": due_findings(user, today).filter(investigation=inv).count(),
        "pending": any(row.active and row.checked_through < latest for row in searches),
    }


@never_cache
@api_view(["GET"])
def overview(request, investigation_id):
    return Response(summary(_investigation(request.user, investigation_id), request.user, request.query_params))


@never_cache
@api_view(["POST"])
def check(request, investigation_id):
    inv = _investigation(request.user, investigation_id)
    check_pending(inv.pk, request.user.pk)
    return Response(summary(inv, request.user, request.query_params))


def validate_name(rows, name):
    if rows.filter(name__iexact=name).exists():
        raise serializers.ValidationError({"name": "Choose a different name for this investigation."})


@never_cache
@api_view(["POST"])
@transaction.atomic
def save_search(request, investigation_id):
    user = request.user
    inv = _investigation(user, investigation_id, lock=True)
    form = NewSearch(data=request.data)
    form.is_valid(raise_exception=True)
    fields = dict(form.validated_data)
    series = None
    if dataset_id := fields.pop("dataset_id", None):
        if fields["target"] != SavedSearch.Target.RECORDS:
            raise serializers.ValidationError({"dataset_id": "Choose public records to follow a dataset."})
        series = get_object_or_404(scope.datasets(inv, user), pk=dataset_id).acquisition.series
    rows = personal_searches(inv, user)
    validate_name(rows, fields["name"])
    if rows.filter(target=fields["target"], series=series, query__iexact=fields["query"]).exists():
        raise serializers.ValidationError({"query": "You already saved this search. Open it in Saved searches."})
    latest = newest_id(inv, user)
    baseline = 0 if fields.pop("alert_existing") else latest
    search = SavedSearch.objects.create(investigation=inv, analyst=user, series=series, baseline=baseline, **fields)
    check_search(search, inv, user, latest)
    if search.checked_through < latest:
        after_import(inv, user)
    return Response(search_info(search), status=201)


@never_cache
@api_view(["PATCH", "DELETE"])
@transaction.atomic
def change_search(request, investigation_id, search_id):
    user = request.user
    inv = _investigation(user, investigation_id, lock=True)
    rows = personal_searches(inv, user)
    search = get_object_or_404(rows.select_for_update(of=("self",)), pk=search_id)
    if request.method == "DELETE":
        search.delete()
        return Response(status=204)
    form = ChangeSearch(data=request.data)
    form.is_valid(raise_exception=True)
    changes = form.validated_data
    if not changes or set(request.data) - changes.keys():
        raise serializers.ValidationError({"detail": "Only the name and active status can be changed."})
    if "name" in changes:
        validate_name(rows.exclude(pk=search.pk), changes["name"])
        search.name = changes["name"]
    if "active" in changes:
        search.active = changes["active"]
    search.save(update_fields=list(changes))
    if changes.get("active"):
        latest = newest_id(inv, user)
        if search.checked_through < latest:
            check_search(search, inv, user, latest)
            if search.checked_through < latest:
                after_import(inv, user)
        else:
            search.checked_at = timezone.now()
            search.save(update_fields=["checked_at"])
    return Response(search_info(search))
