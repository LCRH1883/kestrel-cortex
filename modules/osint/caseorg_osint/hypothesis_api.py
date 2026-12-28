"""Investigation-scoped competing explanations and their finding assessments."""

from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.decorators.cache import never_cache
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.response import Response

from .api import _investigation
from .hypothesis_models import Hypothesis
from .hypothesis_service import (
    HypothesisConflict, assessment_options, hypothesis_detail, hypothesis_summaries, readable_hypotheses, replace_links,
    verify_edit,
)
from .report_models import Finding, FindingCitation
from .reports import preview_token


class AssessmentInput(serializers.Serializer):
    finding_id = serializers.IntegerField(min_value=1)
    role = serializers.ChoiceField(choices=FindingCitation.Role.choices)
    note = serializers.CharField(max_length=1000, allow_blank=True, default="")
    token = serializers.RegexField(r"^[0-9a-f]{64}$")


class HypothesisFields(serializers.Serializer):
    title = serializers.CharField(max_length=240, required=False)
    rationale = serializers.CharField(max_length=4000, allow_blank=True, required=False)
    gaps = serializers.CharField(max_length=2000, allow_blank=True, required=False)
    confidence = serializers.ChoiceField(choices=Finding.Confidence.choices, required=False)
    status = serializers.ChoiceField(choices=Hypothesis.Status.choices, required=False)
    links = AssessmentInput(many=True, required=False, max_length=40)

    def validate_links(self, value):
        if len({entry["finding_id"] for entry in value}) != len(value):
            raise serializers.ValidationError("Assess each finding once per hypothesis.")
        return value


class CreateHypothesis(HypothesisFields):
    title = serializers.CharField(max_length=240)
    request_id = serializers.UUIDField()


class RevisionInput(serializers.Serializer):
    revision = serializers.IntegerField(min_value=1)


class EditHypothesis(HypothesisFields, RevisionInput):
    def validate(self, attrs):
        if not attrs.keys() - {"revision"}:
            raise serializers.ValidationError("Supply a change to the hypothesis.")
        return attrs


@never_cache
@api_view(["GET"])
def choices(request, investigation_id):
    inv = _investigation(request.user, investigation_id)
    return Response({"findings": list(assessment_options(inv, request.user).values())})


@never_cache
@api_view(["GET", "POST"])
def hypotheses(request, investigation_id):
    if request.method == "GET":
        inv = _investigation(request.user, investigation_id)
        return Response({"hypotheses": hypothesis_summaries(inv, request.user)})
    with transaction.atomic():
        inv = _investigation(request.user, investigation_id, lock=True)
        form = CreateHypothesis(data=request.data)
        form.is_valid(raise_exception=True)
        fields = dict(form.validated_data)
        request_id = fields.pop("request_id")
        fingerprint = preview_token(fields)
        existing = Hypothesis.objects.filter(investigation=inv, request_id=request_id).first()
        if existing is not None:
            result = hypothesis_detail(inv, request.user, existing.pk)
            if existing.creation_fingerprint != fingerprint:
                raise HypothesisConflict("This request already created a different hypothesis.")
            return Response(result)
        links = fields.pop("links", [])
        verified = verify_edit(inv, request.user, None, links)
        row = Hypothesis.objects.create(
            investigation=inv, request_id=request_id, creation_fingerprint=fingerprint, **fields,
        )
        replace_links(row, inv, request.user, links)
        return Response(hypothesis_detail(inv, request.user, row.pk, verified=verified), status=201)


@never_cache
@api_view(["GET", "PATCH", "DELETE"])
def hypothesis(request, investigation_id, hypothesis_id):
    if request.method == "GET":
        inv = _investigation(request.user, investigation_id)
        return Response(hypothesis_detail(inv, request.user, hypothesis_id))
    with transaction.atomic():
        inv = _investigation(request.user, investigation_id, lock=True)
        row = get_object_or_404(readable_hypotheses(inv, request.user), pk=hypothesis_id)
        retract = request.method == "DELETE"
        form = RevisionInput(data=request.query_params) if retract else EditHypothesis(data=request.data)
        form.is_valid(raise_exception=True)
        fields = dict(form.validated_data)
        if row.revision != fields.pop("revision"):
            raise HypothesisConflict()
        links = fields.pop("links", None)
        verified = verify_edit(inv, request.user, row, links or [])
        row.revision += 1
        if retract:
            row.retracted_at = timezone.now()
            row.save()
            return Response(status=204)
        for field, value in fields.items():
            setattr(row, field, value)
        row.save()
        if links is not None:
            replace_links(row, inv, request.user, links)
        return Response(hypothesis_detail(inv, request.user, row.pk, verified=verified))
