"""Rolling version history, with optimistic concurrency per draft."""
from django.db import transaction
from django.views.decorators.cache import never_cache
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.response import Response

from .api import _investigation
from .report_models import MAX_REPORT_FINDINGS
from .reports import readable_findings
from .workspace_models import DraftVersion


class Draft(serializers.Serializer):
    draft = serializers.UUIDField()
    revision = serializers.IntegerField(min_value=0)
    title = serializers.CharField(max_length=200, allow_blank=True, trim_whitespace=False)
    template = serializers.ChoiceField(choices=("standard", "chronology", "illustrated"))
    summary = serializers.CharField(max_length=4000, allow_blank=True, trim_whitespace=False)
    findings = serializers.ListField(child=serializers.IntegerField(min_value=1, max_value=2**63-1), max_length=MAX_REPORT_FINDINGS)


@never_cache
@api_view(["GET", "POST"])
@transaction.atomic
def drafts(request, investigation_id):
    inv = _investigation(request.user, investigation_id, lock=request.method == "POST")
    rows = DraftVersion.objects.filter(investigation=inv)
    allowed = set(readable_findings(inv, request.user).values_list("pk", flat=True))
    if request.method == "POST":
        form = Draft(data=request.data)
        form.is_valid(raise_exception=True)
        values = form.validated_data
        key, revision = values.pop("draft"), values.pop("revision")
        last = rows.filter(draft=key).order_by("-revision").first()
        if (last.revision if last else 0) != revision:
            return Response({"detail": "Draft changed elsewhere. Save as a copy or reload."}, status=409)
        ids = values["findings"]
        if len(set(ids)) != len(ids) or not set(ids) <= allowed:
            raise serializers.ValidationError("Check the selected findings and their evidence.")
        row = rows.create(investigation=inv, draft=key, revision=revision + 1, content=values)
        rows.filter(draft=key, revision__lte=row.revision - 30).delete()
        return Response({"id": row.pk, "revision": row.revision}, status=201)
    key = request.query_params.get("draft")
    if key:
        rows = rows.filter(draft=serializers.UUIDField().run_validation(key)).order_by("-revision")
    else:
        rows = rows.order_by("draft", "-revision").distinct("draft")
    items = [dict(row.content, draft=row.draft, revision=row.revision, saved=row.created_at)
             for row in rows if set(row.content["findings"]) <= allowed]
    return Response({"items": sorted(items, key=lambda item: item["saved"], reverse=True)})
