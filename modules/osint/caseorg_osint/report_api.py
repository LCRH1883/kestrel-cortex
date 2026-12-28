from django.db import transaction
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.views.decorators.cache import never_cache
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.response import Response

from .api import _investigation
from .assessment_models import assessment_map
from .report_models import MAX_REPORT_FINDINGS, Finding, FindingCitation, ReportRevision
from .report_pdf import render_pdf
from .reports import (
    finding_records, finding_repeats, preview_token, readable_findings, report_manifest, verified_sources, visible_revisions,
)


class CitationInput(serializers.Serializer):
    anchor_id = serializers.IntegerField(min_value=1)
    role = serializers.ChoiceField(choices=FindingCitation.Role.choices)


class FindingInput(serializers.Serializer):
    title = serializers.CharField(max_length=200)
    body = serializers.CharField(max_length=8000)
    confidence = serializers.ChoiceField(choices=Finding.Confidence.choices, default=Finding.Confidence.UNASSESSED)
    rationale = serializers.CharField(max_length=2000, allow_blank=True, default="")
    review_date = serializers.DateField(required=False, allow_null=True)
    citations = CitationInput(many=True, allow_empty=False, max_length=12)

    def validate_citations(self, value):
        if any(not {"anchor_id", "role"} <= entry.keys() for entry in value):
            raise serializers.ValidationError("Each citation needs an anchor and a role.")
        if len({entry["anchor_id"] for entry in value}) != len(value):
            raise serializers.ValidationError("Cite a passage only once per finding.")
        return value


class ReportInput(serializers.Serializer):
    template = serializers.ChoiceField(choices=["standard", "chronology", "illustrated"], default="standard")
    summary = serializers.CharField(max_length=4000, allow_blank=True, default="")
    title = serializers.CharField(max_length=200)
    finding_ids = serializers.ListField(child=serializers.IntegerField(min_value=1),
                                       min_length=1, max_length=MAX_REPORT_FINDINGS)

    def validate_finding_ids(self, value):
        if len(set(value)) != len(value):
            raise serializers.ValidationError("Select each finding once.")
        return value


class SourceSelection(serializers.Serializer):
    anchor_ids = serializers.ListField(child=serializers.IntegerField(min_value=1), max_length=12)


class FreezeInput(ReportInput):
    preview_token = serializers.RegexField(r"^[a-f0-9]{64}$")


@never_cache
@api_view(["GET", "POST"])
def findings(request, investigation_id):
    if request.method == "GET":
        investigation = _investigation(request.user, investigation_id)
        rows = readable_findings(investigation, request.user).order_by("id")
        return Response({"findings": finding_records(investigation, request.user, rows)})
    return _save_finding(request, investigation_id)


@never_cache
@api_view(["PATCH"])
def edit_finding(request, investigation_id, finding_id):
    return _save_finding(request, investigation_id, finding_id)


@never_cache
@api_view(["POST"])
def check_sources(request, investigation_id):
    investigation = _investigation(request.user, investigation_id)
    selection = SourceSelection(data=request.data)
    selection.is_valid(raise_exception=True)
    anchors = verified_sources(selection.validated_data["anchor_ids"], investigation, request.user, for_report=False)
    assessments = assessment_map({a.acquisition_id for a in anchors.values()})
    return Response({"repeats": finding_repeats(anchors.values(), assessments)})


@transaction.atomic
def _save_finding(request, investigation_id, finding_id=None):
    investigation = _investigation(request.user, investigation_id, lock=True)
    row = (get_object_or_404(readable_findings(investigation, request.user), pk=finding_id)
           if finding_id is not None else Finding(investigation=investigation))
    form = FindingInput(data=request.data, partial=finding_id is not None)
    form.is_valid(raise_exception=True)
    fields = dict(form.validated_data)
    citations = fields.pop("citations", None)
    if citations is not None:
        if row.archive_change_key:
            sides = dict(row.citations.exclude(capture_side="").values_list("anchor_id", "capture_side"))
            if not sides.keys() <= {citation["anchor_id"] for citation in citations}:
                raise serializers.ValidationError({"citations": "Keep both original citations on this finding."})
            for citation in citations:
                citation["capture_side"] = sides.get(citation["anchor_id"], "")
        verified_sources((citation["anchor_id"] for citation in citations), investigation, request.user, for_report=False)
    for field, value in fields.items():
        setattr(row, field, value)
    row.save()
    if citations is not None:
        row.citations.all().delete()
        FindingCitation.objects.bulk_create([FindingCitation(finding=row, **values) for values in citations])
    records = finding_records(investigation, request.user, Finding.objects.filter(pk=row.pk))
    return Response(records[0], status=201 if finding_id is None else 200)


def _revision_record(row):
    return {"id": row.pk, "title": row.manifest["title"], "created_at": row.created_at.isoformat(),
            "download_url": f"/api/investigations/{row.investigation_id}/reports/{row.pk}/pdf"}


@never_cache
@api_view(["GET"])
@transaction.atomic
def frozen_report(request, investigation_id, revision_id):
    investigation = _investigation(request.user, investigation_id, lock=True)
    row = get_object_or_404(ReportRevision.objects.defer("pdf"), pk=revision_id, investigation=investigation)
    verified_sources((s["anchor_id"] for s in row.manifest["sources"]), investigation, request.user, for_report=True)
    return Response({**_revision_record(row), "preview": {**row.manifest, "preview_token": row.preview_token}})


@never_cache
@api_view(["POST"])
@transaction.atomic
def preview(request, investigation_id):
    investigation = _investigation(request.user, investigation_id, lock=True)
    form = ReportInput(data=request.data)
    form.is_valid(raise_exception=True)
    manifest = report_manifest(investigation, request.user, **form.validated_data)
    return Response({**manifest, "preview_token": preview_token(manifest)})


@never_cache
@api_view(["GET", "POST"])
def reports(request, investigation_id):
    if request.method == "GET":
        investigation = _investigation(request.user, investigation_id)
        return Response({"reports": [_revision_record(row) for row in visible_revisions(investigation, request.user)]})
    with transaction.atomic():
        investigation = _investigation(request.user, investigation_id, lock=True)
        form = FreezeInput(data=request.data)
        form.is_valid(raise_exception=True)
        fields = dict(form.validated_data)
        expected = fields.pop("preview_token")
        regions = {}
        manifest = report_manifest(investigation, request.user, region_images=regions, **fields)
        token = preview_token(manifest)
        if expected != token:
            return Response({"detail": "The report changed. Review a fresh preview before saving it."}, status=409)
        revision = ReportRevision.objects.filter(investigation=investigation, preview_token=token).defer("pdf").first()
        if revision is not None:
            return Response(_revision_record(revision))
        revision = ReportRevision.objects.create(
            investigation=investigation, preview_token=token, manifest=manifest, pdf=render_pdf(manifest, regions),
        )
        return Response(_revision_record(revision), status=201)


@never_cache
@api_view(["GET"])
@transaction.atomic
def download(request, investigation_id, revision_id):
    investigation = _investigation(request.user, investigation_id, lock=True)
    revision = get_object_or_404(ReportRevision, pk=revision_id, investigation=investigation)
    verified_sources((s["anchor_id"] for s in revision.manifest["sources"]), investigation, request.user, for_report=True)
    response = HttpResponse(bytes(revision.pdf), content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="investigation-report-{revision.pk}.pdf"'
    return response
