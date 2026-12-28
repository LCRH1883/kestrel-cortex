"""Preview, preserve and cite local public-record CSV editions."""

from django.db import transaction
from django.shortcuts import get_object_or_404
from django.views.decorators.cache import never_cache
from rest_framework import serializers
from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response

from . import acquisitions
from .api import _investigation
from .dataset_models import PublicDataset, PublicRecordRow
from .documents import scope
from .evidence_api import AnchorSerializer, CaptureFields
from .original_models import SourceAnchor
from .public_csv import read_csv
from .upload_limits import single_upload


class ImportFields(CaptureFields):
    title = serializers.CharField(max_length=240)
    edition = serializers.CharField(max_length=160)
    preview_sha256 = serializers.RegexField(r"^[0-9a-f]{64}$")
    label_column = serializers.IntegerField(min_value=0)
    identifier_column = serializers.IntegerField(min_value=0, required=False)
    date_column = serializers.IntegerField(min_value=0, required=False)


class BrowseFields(serializers.Serializer):
    page = serializers.IntegerField(min_value=1, max_value=25_000, default=1)
    page_size = serializers.IntegerField(min_value=1, max_value=100, default=50)
    q = serializers.CharField(max_length=160, allow_blank=True, default="")
    row = serializers.IntegerField(min_value=2, max_value=2_147_483_647, required=False)


class CitationFields(serializers.Serializer):
    # Explicit null selects every column in the row. Each column index counts from zero.
    column = serializers.IntegerField(min_value=0, allow_null=True)


def dataset_record(dataset):
    source = dataset.acquisition
    return {
        "id": source.pk, "original_id": source.pk, "title": source.title, "edition": dataset.edition,
        "filename": source.filename, "version": source.version, "sha256": source.sha256,
        "publisher": source.publisher, "url": source.url, "previous": source.previous_id,
        "columns": dataset.columns, "mapping": dataset.mapping, "row_count": dataset.row_count,
    }


@never_cache
@api_view(["POST"])
@parser_classes([MultiPartParser])
def preview(request, investigation_id):
    _investigation(request.user, investigation_id)
    table = read_csv(single_upload(request, "Choose one public-record CSV."), preview=True)
    return Response({
        "columns": table.columns, "rows": [{"number": n, "values": v} for n, v in table.rows],
        "row_count": table.row_count, "sha256": table.sha256,
    })


@never_cache
@api_view(["GET", "POST"])
@parser_classes([MultiPartParser])
def datasets(request, investigation_id):
    inv = _investigation(request.user, investigation_id)
    if request.method == "GET":
        entries = scope.datasets(inv, request.user).order_by("-acquisition__created_at", "-pk")
        return Response({"datasets": [dataset_record(dataset) for dataset in entries]})

    upload = single_upload(request, "Choose one public-record CSV.")
    form = ImportFields(data=request.data)
    form.is_valid(raise_exception=True)
    fields = dict(form.validated_data)
    table = read_csv(upload)
    if table.sha256 != fields.pop("preview_sha256"):
        raise acquisitions.CaptureConflict("The file changed after preview. Preview it again before importing.")
    edition = fields.pop("edition")
    mapping = {key: fields.pop(key + "_column", None) for key in ("label", "identifier", "date")}
    if any(i is not None and i >= len(table.columns) for i in mapping.values()):
        raise serializers.ValidationError({"mapping": "Choose columns from the previewed file."})
    # The acquisition fingerprint includes the edition and mapping alongside the original bytes and provenance.
    fields.update(kind="dataset", public_dataset={"edition": edition, "mapping": mapping})
    with transaction.atomic():
        inv = _investigation(request.user, investigation_id, lock=True)
        if fields.get("previous"):
            get_object_or_404(scope.datasets(inv, request.user), pk=fields["previous"])
        source, created = acquisitions.capture(inv, request.user, upload, fields)
        if created:
            dataset = PublicDataset.objects.create(acquisition=source, columns=table.columns, edition=edition,
                                                   mapping=mapping, row_count=table.row_count)
            PublicRecordRow.objects.bulk_create(
                (PublicRecordRow(dataset=dataset, number=n, values=v) for n, v in table.rows), batch_size=250,
            )
        else:
            dataset = get_object_or_404(scope.datasets(inv, request.user), pk=source.pk)
    return Response(dataset_record(dataset), status=201 if created else 200)


def row_record(row, mapping):
    return {"number": row.number, "values": row.values,
            **{key: row.values[col] if col is not None else None for key, col in mapping.items()}}


@never_cache
@api_view(["GET"])
def detail(request, investigation_id, dataset_id):
    inv = _investigation(request.user, investigation_id)
    dataset = get_object_or_404(scope.datasets(inv, request.user), pk=dataset_id)
    browse = BrowseFields(data=request.query_params)
    browse.is_valid(raise_exception=True)
    fields = browse.validated_data
    page, size = fields["page"], fields["page_size"]
    with scope.verified_stream(dataset.acquisition):
        if "row" in fields:
            selected = [get_object_or_404(dataset.records, number=fields["row"])]
            total, page = 1, 1
        else:
            query = fields["q"]
            records = (scope.search_records(dataset, query) if query else dataset.records.all()).order_by("number")
            total = records.count() if query else dataset.row_count
            selected = records[(page - 1) * size:page * size]
        rows = [row_record(row, dataset.mapping) for row in selected]
    return Response({"dataset": dataset_record(dataset), "rows": rows, "page": page, "page_size": size, "total": total})


@never_cache
@api_view(["POST"])
@transaction.atomic
def cite(request, investigation_id, dataset_id, number):
    inv = _investigation(request.user, investigation_id)
    source = scope.original(dataset_id, inv, request.user, lock=True)
    dataset = get_object_or_404(scope.datasets(inv, request.user), pk=source.pk)
    form = CitationFields(data=request.data)
    form.is_valid(raise_exception=True)
    column = form.validated_data["column"]
    if column is not None and column >= len(dataset.columns):
        raise serializers.ValidationError({"column": "Choose a column from this edition."})
    with scope.verified_stream(source):
        row = get_object_or_404(dataset.records.select_related("dataset"), number=number)
        quote = row.excerpt(column)
        if not quote.strip() or len(quote) > 2000:
            raise serializers.ValidationError({"column": "Choose a nonempty record or cell of up to 2,000 characters."})
        anchor = SourceAnchor.objects.create(acquisition=source, kind="csv", csv_record=number, csv_column=column,
                                             quote=quote)
    return Response(AnchorSerializer(anchor).data, status=201)
