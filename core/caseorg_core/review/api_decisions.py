"""Review decisions, privilege assessments and restrictions on an item."""

from __future__ import annotations

from django.http import Http404
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.exceptions import APIException
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import scope
from caseorg_core.documents.models import Acquisition, DocumentVersion, EvidenceItem

from . import copy_protection, restrictions as restriction_service, services
from .models import PrivilegeAssessment, Restriction, ReviewDecision
from .api_common import _user


# ---------------------------------------------------------------- decisions


class AmbiguousItem(APIException):
    status_code = 409
    default_detail = "More than one case has a document with this number. Open it from its case and try again."


class ItemLocator(serializers.Serializer):
    """Which item a label means, as labels repeat between cases. Separate from ``proceeding``, which limits what is
    being recorded: a privilege claim made inside a case can still apply everywhere the item is used."""

    case = serializers.SlugField(required=False, allow_null=True, allow_blank=True, default=None)
    via_acquisition = serializers.IntegerField(required=False, allow_null=True, default=None)


def _locate(data, label: str, *, proceeding_code: str | None = None, acquisition_id: int | None = None) -> EvidenceItem:
    form = ItemLocator(data={k: data.get(k) for k in ("case", "via_acquisition")})
    form.is_valid(raise_exception=True)
    where = form.validated_data
    return _item(label, proceeding_code=where["case"] or proceeding_code,
                 acquisition_id=where["via_acquisition"] or acquisition_id)


def _item(label: str, *, proceeding_code: str | None = None, acquisition_id: int | None = None) -> EvidenceItem:
    """The one item meant by a label and its context. Never guesses between cases."""
    if acquisition_id is not None:
        acq = get_object_or_404(Acquisition.objects.select_related("evidence_item"), pk=acquisition_id)
        if acq.evidence_item.label != label:
            raise Http404("No such evidence item")
        return acq.evidence_item
    if proceeding_code:
        proceeding = get_object_or_404(Proceeding, code=proceeding_code)
        item = EvidenceItem.objects.filter(proceeding=proceeding, label=label).first()
        if item is not None:
            return item
        return scope.item_or_404(proceeding, label, review_mode=True)
    found = list(EvidenceItem.objects.filter(label=label)[:2])
    if not found:
        raise Http404("No such evidence item")
    if len(found) > 1:
        raise AmbiguousItem()
    return found[0]


def _proceeding_for(item: EvidenceItem, code: str | None) -> Proceeding | None:
    """A decision scoped to a proceeding requires the item to be in that proceeding
    (review mode: sealed items still count)."""
    if not code:
        return None
    proceeding = get_object_or_404(Proceeding, code=code)
    scope.require_item(proceeding, item, review_mode=True)
    return proceeding


def _version(item: EvidenceItem, number: int | None) -> DocumentVersion | None:
    if number is None:
        return None
    return get_object_or_404(DocumentVersion, evidence_item=item, number=number)


class DecisionForm(serializers.Serializer):
    label = serializers.CharField(max_length=30)
    version = serializers.IntegerField(required=False, allow_null=True, default=None)
    proceeding = serializers.SlugField(required=False, allow_null=True, allow_blank=True, default=None)
    purpose = serializers.CharField(required=False, allow_blank=True, max_length=40, default="")
    relevance = serializers.ChoiceField(ReviewDecision.Relevance.choices)
    rationale = serializers.CharField(required=False, allow_blank=True, default="")


def _decision_json(d: ReviewDecision) -> dict:
    return {
        "id": d.id,
        "version": d.version.number if d.version else None,
        "proceeding": d.proceeding.code if d.proceeding else None,
        "purpose": d.purpose,
        "relevance": d.relevance,
        "relevance_label": d.get_relevance_display(),
        "rationale": d.rationale,
        "reviewer": _user(d.reviewer),
        "reviewed_at": d.reviewed_at,
        "supersedes": d.supersedes_id,
        "current": _is_current(d),
    }


def _is_current(row) -> bool:
    try:
        row.superseded_by
    except type(row).DoesNotExist:
        return True
    return False


@api_view(["POST"])
def review_decisions(request: Request) -> Response:
    form = DecisionForm(data=request.data)
    form.is_valid(raise_exception=True)
    d = form.validated_data
    item = _locate(request.data, d["label"], proceeding_code=d["proceeding"])
    decision = services.record_decision(
        item=item, user=request.user, relevance=d["relevance"], version=_version(item, d["version"]),
        proceeding=_proceeding_for(item, d["proceeding"]), purpose=d["purpose"], rationale=d["rationale"],
    )
    return Response(_decision_json(decision), status=201)


class AssessmentForm(serializers.Serializer):
    label = serializers.CharField(max_length=30)
    version = serializers.IntegerField(required=False, allow_null=True, default=None)
    acquisition = serializers.IntegerField(required=False, allow_null=True, default=None)
    proceeding = serializers.SlugField(required=False, allow_null=True, allow_blank=True, default=None)
    state = serializers.ChoiceField(PrivilegeAssessment.State.choices)
    grounds = serializers.ListField(
        child=serializers.ChoiceField(PrivilegeAssessment.Ground.choices), required=False, default=list
    )
    other_ground = serializers.CharField(required=False, allow_blank=True, max_length=200, default="")
    private_rationale = serializers.CharField(required=False, allow_blank=True, default="")
    approved_public_description = serializers.CharField(required=False, allow_blank=True, default="")

    def validate(self, attrs):
        if PrivilegeAssessment.Ground.OTHER in attrs["grounds"] and not attrs["other_ground"].strip():
            raise serializers.ValidationError({"other_ground": "Describe the other ground"})
        if attrs["state"] == PrivilegeAssessment.State.ASSERTED and not attrs["grounds"]:
            raise serializers.ValidationError({"grounds": "A privilege claim needs at least one ground"})
        return attrs


def _assessment_json(a: PrivilegeAssessment) -> dict:
    labels = dict(PrivilegeAssessment.Ground.choices)
    return {
        "id": a.id,
        "version": a.version.number if a.version else None,
        "acquisition": a.acquisition_id,
        "proceeding": a.proceeding.code if a.proceeding else None,
        "state": a.state,
        "state_label": a.get_state_display(),
        "grounds": a.grounds,
        "grounds_labels": [labels.get(g, g) for g in a.grounds],
        "other_ground": a.other_ground,
        "private_rationale": a.private_rationale,
        "approved_public_description": a.approved_public_description,
        "reviewer": _user(a.reviewer),
        "reviewed_at": a.reviewed_at,
        "supersedes": a.supersedes_id,
        "current": _is_current(a),
    }


@api_view(["POST"])
def privilege_assessments(request: Request) -> Response:
    form = AssessmentForm(data=request.data)
    form.is_valid(raise_exception=True)
    d = form.validated_data
    item = _locate(request.data, d["label"], proceeding_code=d["proceeding"], acquisition_id=d["acquisition"])
    acquisition = None
    if d["acquisition"] is not None:
        acquisition = get_object_or_404(Acquisition, pk=d["acquisition"], evidence_item=item)
    a = services.record_assessment(
        item=item, user=request.user, state=d["state"], grounds=d["grounds"], other_ground=d["other_ground"],
        private_rationale=d["private_rationale"], approved_public_description=d["approved_public_description"],
        version=_version(item, d["version"]), acquisition=acquisition,
        proceeding=_proceeding_for(item, d["proceeding"]),
    )
    # Copies in the case that were tagged with it, or that keep the tag it no longer has.
    return Response(_assessment_json(a) | {"copies": a.passed_to, "copies_still": copy_protection.still_privileged(a)},
                    status=201)


class RestrictionForm(serializers.Serializer):
    label = serializers.CharField(max_length=30, required=False, allow_blank=True, default="")
    acquisition = serializers.IntegerField(required=False, allow_null=True, default=None)
    category = serializers.ChoiceField(Restriction.Category.choices)
    proceedings = serializers.ListField(child=serializers.SlugField(), required=False, default=list)
    audience = serializers.ChoiceField(Restriction.Audience.choices, default=Restriction.Audience.ALL)
    basis = serializers.CharField(required=False, allow_blank=True, default="")
    other_text = serializers.CharField(required=False, allow_blank=True, max_length=200, default="")
    effective_from = serializers.DateField(required=False, allow_null=True, default=None)
    effective_to = serializers.DateField(required=False, allow_null=True, default=None)

    def validate(self, attrs):
        if bool(attrs["label"]) == bool(attrs["acquisition"]):
            raise serializers.ValidationError("Give either an item label or one acquisition")
        if attrs["category"] == Restriction.Category.OTHER and not attrs["other_text"].strip():
            raise serializers.ValidationError({"other_text": "Describe the restriction"})
        return attrs


def _restriction_json(r: Restriction) -> dict:
    return {
        "id": r.id,
        "label": (r.item or r.acquisition.evidence_item).label,
        "acquisition": r.acquisition_id,
        "category": r.category,
        "category_label": r.get_category_display(),
        "proceedings": [p.code for p in r.proceedings.all()],
        "audience": r.audience,
        "basis": r.basis,
        "other_text": r.other_text,
        "effective_from": r.effective_from,
        "effective_to": r.effective_to,
        "active": r.active,
        "created_at": r.created_at,
        "created_by": _user(r.created_by),
        "lifted_at": r.lifted_at,
        "lifted_by": _user(r.lifted_by),
        "lift_reason": r.lift_reason,
        "latest_change": restriction_service.change_json(restriction_service.latest_change(r)),
    }


@api_view(["POST"])
def restrictions(request: Request) -> Response:
    form = RestrictionForm(data=request.data)
    form.is_valid(raise_exception=True)
    d = form.validated_data
    item = acquisition = None
    if d["label"]:
        proc_code = d["proceedings"][0] if len(d["proceedings"]) == 1 else None
        item = _locate(request.data, d["label"], proceeding_code=proc_code)
    else:
        acquisition = get_object_or_404(Acquisition, pk=d["acquisition"])
    proceedings = [get_object_or_404(Proceeding, code=c) for c in d["proceedings"]]
    r = restriction_service.create_restriction(
        item=item, acquisition=acquisition, category=d["category"], proceedings=proceedings,
        audience=d["audience"], basis=d["basis"], other_text=d["other_text"],
        effective_from=d["effective_from"], effective_to=d["effective_to"], user=request.user,
    )
    return Response(_restriction_json(r) | {"copies": r.passed_to}, status=201)


@api_view(["POST"])
def restriction_lift(request: Request, restriction_id: int) -> Response:
    r = get_object_or_404(Restriction, pk=restriction_id, active=True)
    r = restriction_service.lift_restriction(r, reason=request.data.get("reason", ""), user=request.user)
    return Response(_restriction_json(r) | {"copies_still": copy_protection.still_restricted(r)})
