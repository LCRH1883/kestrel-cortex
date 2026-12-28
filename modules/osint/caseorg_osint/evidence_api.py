from django.db import transaction
from django.http import FileResponse
from django.shortcuts import get_object_or_404
from django.views.decorators.cache import never_cache
from rest_framework import serializers
from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response

from . import acquisitions
from .api import ResearchSerializer, _investigation
from .assessment_models import SourceAssessment, assessment_map
from .documents import scope
from .local_search import source_returned
from .original_models import Acquisition, SourceAnchor, SourcePage
from .recordings import MAX_MOMENT, media_type
from .review import policy
from .page_watch import pause
from .workspace_models import stop_pending
from .transcription_models import stop_jobs
from .upload_limits import single_upload


class CaptureFields(serializers.Serializer):
    request_id = serializers.UUIDField()
    title = serializers.CharField(required=False, allow_blank=True, max_length=240)
    url = serializers.URLField(required=False, allow_blank=True, max_length=2048)
    publisher = serializers.CharField(required=False, allow_blank=True, max_length=240)
    limitations = serializers.CharField(required=False, allow_blank=True, max_length=4000)
    captured_at = serializers.DateTimeField(required=False)
    published_at = serializers.DateTimeField(required=False)
    observed_at = serializers.DateTimeField(required=False)
    previous = serializers.IntegerField(required=False, min_value=1)
    source_reference = serializers.IntegerField(required=False, min_value=1)
    validate_url = ResearchSerializer.validate_url


class ReceiptSerializer(serializers.ModelSerializer):
    collector = serializers.CharField(source="collector.username", read_only=True)

    class Meta:
        model = Acquisition
        fields = (
            "id", "kind", "title", "filename", "size", "sha256", "url", "publisher", "limitations", "previous",
            "source_reference", "version", "captured_at", "observed_at", "published_at", "collector",
            "created_at", "report_allowed", "read_allowed", "page_count", "text_status",
            "reading_note", "attached_to", "origin_note",
        )


class SearchReceiptSerializer(ReceiptSerializer):
    match_transcript = serializers.IntegerField(read_only=True, allow_null=True)
    match_visual = serializers.IntegerField(read_only=True, allow_null=True)
    match_page = serializers.IntegerField(read_only=True, allow_null=True)

    class Meta(ReceiptSerializer.Meta):
        fields = (*ReceiptSerializer.Meta.fields, "match_page", "match_visual", "match_transcript")


class GrantFields(serializers.Serializer):
    read_allowed = serializers.BooleanField(required=False)
    report_allowed = serializers.BooleanField(required=False)


class AssessmentFields(serializers.ModelSerializer):
    class Meta:
        model = SourceAssessment
        fields = ("rating", "rationale", "origin")


class AnchorFields(serializers.Serializer):
    kind = serializers.ChoiceField(choices=("text", "file", "media"))
    page = serializers.IntegerField(min_value=1, required=False)
    start = serializers.IntegerField(min_value=0, required=False)
    end = serializers.IntegerField(min_value=1, required=False)


class AnchorSerializer(serializers.ModelSerializer):
    class Meta:
        model = SourceAnchor
        fields = ("id", "acquisition", "kind", "page", "start", "end", "csv_record", "csv_column", "quote",
                  "locator", "region")


@never_cache
@api_view(["GET", "POST"])
@parser_classes([MultiPartParser])
def original_list(request, investigation_id):
    inv = _investigation(request.user, investigation_id)
    if request.method == "GET":
        query = request.query_params.get("q", "").strip()
        if len(query) > 160 or "\x00" in query:
            raise serializers.ValidationError({"q": "Enter up to 160 characters of search text."})
        if query:
            rows = scope.search_originals(inv, request.user, query)
            return Response({"originals": SearchReceiptSerializer(rows, many=True).data})
        return Response({"originals": ReceiptSerializer(scope.originals(inv, request.user), many=True).data})
    upload = single_upload(request, "Choose one original file.", recordings=True)
    fields = CaptureFields(data=request.data)
    fields.is_valid(raise_exception=True)
    bulk = request.query_params.get("bulk") == "1"
    if bulk and set(fields.validated_data) - {"request_id", "limitations"}:
        raise serializers.ValidationError("Use the single-file importer for another capture.")
    if bulk and request.query_params.get("background") == "1":
        from .processing import stage
        return stage(inv, request.user, upload, fields.validated_data)
    receipt, new = acquisitions.capture(inv, request.user, upload, fields.validated_data, skip_duplicate=bulk)
    if bulk:
        return Response({"id": receipt.pk, "saved": new or receipt.request_id == fields.validated_data["request_id"]},
                        status=201 if new else 200)
    return Response(ReceiptSerializer(receipt).data, status=201 if new else 200)


@never_cache
@api_view(["GET", "PATCH"])
def original_record(request, investigation_id, source_id):
    inv = _investigation(request.user, investigation_id)
    if request.method == "GET":
        return Response(ReceiptSerializer(scope.original(source_id, inv, request.user)).data)
    change = GrantFields(data=request.data)
    change.is_valid(raise_exception=True)
    if not change.validated_data:
        raise serializers.ValidationError("Specify the source access to change.")
    with transaction.atomic():
        source = get_object_or_404(policy.owned_acquisitions(inv, request.user).select_for_update(of=("self",)),
                                   pk=source_id, trashed_at__isnull=True)
        was_readable = source.read_allowed
        for key, value in change.validated_data.items():
            setattr(source, key, value)
        if not source.read_allowed:
            source.report_allowed = False
        source.save(update_fields=["read_allowed", "report_allowed"])
        if not source.read_allowed:
            pause(source)
            stop_pending(acquisition=source)
            stop_jobs(transcription__acquisition=source)
            return Response({"id": source.pk, "read_allowed": False, "report_allowed": False})
        if not was_readable:
            source_returned(inv, request.user, source.pk)
        return Response(ReceiptSerializer(source).data)


@never_cache
@api_view(["GET", "PATCH"])
@transaction.atomic
def original_assessment(request, investigation_id, source_id):
    writing = request.method == "PATCH"
    inv = _investigation(request.user, investigation_id, lock=writing)
    source = scope.original(source_id, inv, request.user, lock=writing)
    if writing:
        change = AssessmentFields(data=request.data, partial=True)
        change.is_valid(raise_exception=True)
        if not change.validated_data:
            raise serializers.ValidationError("Specify a rating, rationale or common evidence origin.")
        SourceAssessment.objects.update_or_create(
            acquisition=source, defaults={**change.validated_data, "assessed_by": request.user},
        )
    return Response(assessment_map([source.pk])[source.pk])


@never_cache
@api_view(["GET"])
def original_file(request, investigation_id, source_id):
    source = scope.original(source_id, _investigation(request.user, investigation_id), request.user)
    response = FileResponse(scope.verified_stream(source), as_attachment=True, filename=source.filename,
                            content_type="application/octet-stream")
    response["Content-Security-Policy"] = "default-src 'none'; sandbox"
    response["X-Content-Type-Options"] = "nosniff"
    return response


@never_cache
@api_view(["GET"])
def original_page(request, investigation_id, source_id, number):
    source = scope.original(source_id, _investigation(request.user, investigation_id), request.user)
    with scope.verified_stream(source):
        page = get_object_or_404(SourcePage, acquisition=source, number=number)
        return Response({"number": number, "text": page.text, "label": page.label})


@never_cache
@api_view(["GET", "POST"])
def anchors(request, investigation_id, source_id):
    inv = _investigation(request.user, investigation_id)
    with transaction.atomic():
        source = scope.original(source_id, inv, request.user, lock=request.method == "POST")
        with scope.verified_stream(source):
            if request.method == "GET":
                rows = scope.source_anchors(inv, request.user).filter(acquisition=source).order_by("pk")
                return Response({"anchors": AnchorSerializer(rows, many=True).data})
            fields = AnchorFields(data=request.data)
            fields.is_valid(raise_exception=True)
            args = fields.validated_data
            if args["kind"] == "text":
                if set(args) != {"kind", "page", "start", "end"}:
                    raise serializers.ValidationError("Select a passage on one page.")
                page = get_object_or_404(SourcePage, acquisition=source, number=args["page"])
                start, end = args["start"], args["end"]
                if not (0 <= start < end <= len(page.text) and end - start <= 2000 and page.text[start:end].strip()):
                    raise serializers.ValidationError("Select up to 2,000 characters of the page text.")
                args["quote"] = page.text[start:end]
            elif args["kind"] == "media":
                if source.kind != Acquisition.Kind.FILE or media_type(source.filename) is None:
                    raise serializers.ValidationError("Only an audio or video file has moments to cite.")
                if set(args) != {"kind", "start", "end"} or not args["start"] < args["end"] <= MAX_MOMENT:
                    raise serializers.ValidationError("Choose an end that comes after the start.")
                same = scope.source_anchors(inv, request.user).filter(acquisition=source, **args).order_by("pk").first()
                if same:
                    return Response(AnchorSerializer(same).data)
            elif set(args) != {"kind"}:
                raise serializers.ValidationError("A whole-file citation has no passage offsets.")
            anchor = SourceAnchor.objects.create(acquisition=source, **args)
            return Response(AnchorSerializer(anchor).data, status=201)
