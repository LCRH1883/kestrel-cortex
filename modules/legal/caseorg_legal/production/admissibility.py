"""Case-private, source-backed admissibility history. Production never changes it."""
from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import scope
from caseorg_core.documents.models import EvidenceItem

from .models import AdmissibilityRecord


class RecordForm(serializers.Serializer):
    status = serializers.ChoiceField(AdmissibilityRecord.Status.choices)
    source_label = serializers.CharField(max_length=100)
    source_version = serializers.IntegerField(min_value=1)
    pinpoint = serializers.CharField(max_length=160, allow_blank=True, default="")
    previous = serializers.IntegerField(min_value=1, allow_null=True)


def sync_visible(ids):
    result = set()
    rows = AdmissibilityRecord.objects.filter(pk__in=ids)
    for case in Proceeding.objects.filter(pk__in=rows.values("proceeding_id")):
        result.update(rows.filter(proceeding=case, item__in=scope.visible_items(case),
                                  source__in=scope.all_visible_versions(case)).values_list("pk", flat=True))
    return result


def _history(case, item):
    rows = AdmissibilityRecord.objects.filter(proceeding=case, item=item).select_related(
        "source__evidence_item", "recorded_by"
    ).order_by("-recorded_at", "-pk")
    visible = set(scope.all_visible_versions(case).filter(pk__in=rows.values("source_id")).values_list("pk", flat=True))
    return [{"id": row.pk, "available": False} if row.source_id not in visible else {
        "id": row.pk, "available": True, "status": row.status, "source_label": row.source.evidence_item.label,
        "source_version": row.source.number, "pinpoint": row.pinpoint,
        "recorded_by": row.recorded_by.get_username(), "recorded_at": row.recorded_at,
    } for row in rows]


@api_view(["GET", "POST"])
def records(request, code, label):
    case = get_object_or_404(Proceeding, code=code)
    item = scope.item_or_404(case, label)
    if request.method == "GET":
        return Response(_history(case, item))
    form = RecordForm(data=request.data)
    form.is_valid(raise_exception=True)
    data = form.validated_data
    with transaction.atomic():
        EvidenceItem.objects.select_for_update().get(pk=item.pk)
        scope.item_or_404(case, label)
        source = scope.version_or_404(case, data["source_label"], data["source_version"])
        latest = AdmissibilityRecord.objects.filter(proceeding=case, item=item).order_by("-recorded_at", "-pk").first()
        values = dict(status=data["status"], source=source, pinpoint=data["pinpoint"])
        if latest and latest.status == data["status"] and latest.source_id == source.pk and latest.pinpoint == data["pinpoint"]:
            return Response(_history(case, item))
        if data["previous"] != (latest.pk if latest else None):
            return Response({"detail": "The status changed. Review the latest record and try again."}, status=409)
        AdmissibilityRecord.objects.create(proceeding=case, item=item, recorded_by=request.user, **values)
    return Response(_history(case, item), status=201)
