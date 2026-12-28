"""Selected-record CSV export, with a fresh verified read for each download."""

from urllib.parse import urlencode

from django.db import transaction
from django.http import HttpResponse
from django.urls import reverse
from django.views.decorators.cache import never_cache
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.response import Response

from .api import _investigation
from .export_csv import MAX_RECORDS, csv_bytes, export_table
from .export_selection import KINDS, choices


class ChoiceQuery(serializers.Serializer):
    kind = serializers.ChoiceField(choices=KINDS)
    q = serializers.CharField(max_length=160, allow_blank=True, default="")
    page = serializers.IntegerField(min_value=1, max_value=2_147_483_647, default=1)


class Selection(serializers.Serializer):
    kind = serializers.ChoiceField(choices=KINDS)
    ids = serializers.ListField(child=serializers.IntegerField(min_value=1, max_value=2**63 - 1),
                                min_length=1, max_length=MAX_RECORDS)

    def validate_ids(self, value):
        if len(set(value)) != len(value):
            raise serializers.ValidationError("Select each record only once.")
        return value


class Download(Selection):
    preview_token = serializers.RegexField(r"^[a-f0-9]{64}$")


@never_cache
@api_view(["GET"])
def records(request, investigation_id):
    inv = _investigation(request.user, investigation_id)
    form = ChoiceQuery(data=request.query_params)
    form.is_valid(raise_exception=True)
    return Response(choices(inv, request.user, **form.validated_data))


@never_cache
@api_view(["POST"])
@transaction.atomic
def preview(request, investigation_id):
    inv = _investigation(request.user, investigation_id, lock=True)
    form = Selection(data=request.data)
    form.is_valid(raise_exception=True)
    table = export_table(inv, request.user, **form.validated_data)
    path = reverse("osint-csv-download", kwargs={"investigation_id": inv.pk})
    params = urlencode({**form.validated_data, "preview_token": table["preview_token"]}, doseq=True)
    return Response({**table, "download_url": f"{path}?{params}"})


@never_cache
@api_view(["GET"])
@transaction.atomic
def download(request, investigation_id):
    inv = _investigation(request.user, investigation_id, lock=True)
    form = Download(data=request.query_params)
    form.is_valid(raise_exception=True)
    fields = dict(form.validated_data)
    expected = fields.pop("preview_token")
    table = export_table(inv, request.user, **fields)
    if table["preview_token"] != expected:
        return Response({"detail": "The selection changed. Preview the CSV again before downloading."}, status=409)
    response = HttpResponse(csv_bytes(table), content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="investigation-{inv.pk}-{fields["kind"]}.csv"'
    return response
