"""Analysis API: claim-element matrix, elements, propositions.

Every route is addressed by proceeding code; records from another proceeding
answer 404 exactly like records that do not exist. Updates must send the
``revision`` they were based on; an older one gets 409 with code
``stale_revision``.
"""

from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_legal.arguments import services as evidence
from caseorg_legal.arguments.sources import SourceScope
from caseorg_core.cases.models import ClaimIssue, Position, Proceeding
from caseorg_core.cases.roles import show_kept

from .models import ElementProposition, FactualProposition, ReviewStatus
from .services import elements as element_services
from .services import propositions as prop_services
from .services.common import AnalysisError
from .services.issue_matrix import issue_matrix


def _error(exc: AnalysisError) -> Response:
    return Response({"detail": str(exc), "code": exc.code}, status=exc.status)


def _proceeding(code: str) -> Proceeding:
    return get_object_or_404(Proceeding, code=code)


# ------------------------------------------------------------------ inputs


class ElementIn(serializers.Serializer):
    label = serializers.CharField(max_length=300, required=False)
    description = serializers.CharField(max_length=10000, required=False, allow_blank=True)
    order = serializers.IntegerField(min_value=0, required=False)
    jurisdiction = serializers.CharField(max_length=60, required=False, allow_blank=True)
    stage = serializers.CharField(max_length=120, required=False, allow_blank=True)
    template_source = serializers.CharField(max_length=300, required=False, allow_blank=True)
    review_status = serializers.ChoiceField(ReviewStatus.choices, required=False)
    parent_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    burden_party_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    revision = serializers.IntegerField(min_value=1, required=False)


class LinkIn(serializers.Serializer):
    claim = serializers.CharField(max_length=20)
    element_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    role = serializers.ChoiceField(ElementProposition.Role.choices, required=False)
    reasoning = serializers.CharField(max_length=10000, required=False, allow_blank=True)


class PropositionIn(serializers.Serializer):
    text = serializers.CharField(max_length=10000, required=False)
    original_text = serializers.CharField(max_length=10000, required=False, allow_blank=True)
    advanced_by_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    paragraph_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    event_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    dispute_state = serializers.ChoiceField(FactualProposition.DisputeState.choices, required=False)
    review_status = serializers.ChoiceField(ReviewStatus.choices, required=False)
    notes = serializers.CharField(max_length=10000, required=False, allow_blank=True)
    revision = serializers.IntegerField(min_value=1, required=False)
    link = LinkIn(required=False)


class PositionIn(serializers.Serializer):
    party_id = serializers.IntegerField(min_value=1)
    stance = serializers.ChoiceField(Position.Stance.choices)
    summary = serializers.CharField(max_length=10000, required=False, allow_blank=True)
    paragraph_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    anchor_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)


class LinkUpdateIn(serializers.Serializer):
    role = serializers.ChoiceField(ElementProposition.Role.choices, required=False)
    reasoning = serializers.CharField(max_length=10000, required=False, allow_blank=True)
    review_status = serializers.ChoiceField(ReviewStatus.choices, required=False)


def _valid(serializer_cls, data, partial: bool = False) -> dict:
    form = serializer_cls(data=data, partial=partial)
    form.is_valid(raise_exception=True)
    return dict(form.validated_data)


# ------------------------------------------------------------------ matrix


@api_view(["GET"])
def matrix(request: Request, code: str) -> Response:
    """GET ?claim=A12 for one allegation; without it, every allegation in the proceeding."""
    proceeding = _proceeding(code)
    claim = request.query_params.get("claim") or None
    if claim and not ClaimIssue.objects.filter(proceeding=proceeding, local_id=claim).exists():
        return Response({"detail": f"{code} has no allegation {claim}.", "code": "not_found"}, status=404)
    return Response(issue_matrix(proceeding, user=request.user, claim_local_id=claim, include_register=True))


# ------------------------------------------------------------------ elements


@api_view(["GET", "POST"])
def claim_elements(request: Request, code: str, local_id: str) -> Response:
    proceeding = _proceeding(code)
    claim = get_object_or_404(ClaimIssue, proceeding=proceeding, local_id=local_id)
    if request.method == "GET":
        elements = list(claim.elements.select_related("claim", "burden_party__party"))
        show_kept((elements, "burden_party"))
        return Response([element_services.element_payload(e) for e in elements])
    try:
        element = element_services.create_element(claim=claim, user=request.user, data=_valid(ElementIn, request.data))
    except AnalysisError as exc:
        return _error(exc)
    show_kept(([element], "burden_party"))
    return Response(element_services.element_payload(element), status=201)


@api_view(["PATCH", "DELETE"])
def element_detail(request: Request, code: str, element_id: int) -> Response:
    proceeding = _proceeding(code)
    try:
        element = element_services.element_or_404(proceeding, element_id)
        if request.method == "DELETE":
            element.delete()
            return Response(status=204)
        element = element_services.update_element(element=element, data=_valid(ElementIn, request.data, partial=True))
    except AnalysisError as exc:
        return _error(exc)
    show_kept(([element], "burden_party"))
    return Response(element_services.element_payload(element))


# ------------------------------------------------------------------ propositions


@api_view(["GET", "POST"])
def propositions(request: Request, code: str) -> Response:
    """GET ?q= lists this proceeding's propositions (for pickers); POST creates one, optionally linked."""
    proceeding = _proceeding(code)
    if request.method == "GET":
        return Response(prop_services.list_propositions(proceeding, request.query_params.get("q", "")))
    data = _valid(PropositionIn, request.data)
    try:
        prop = prop_services.create_proposition(proceeding=proceeding, user=request.user, data=data)
    except AnalysisError as exc:
        return _error(exc)
    show_kept(([prop], "advanced_by"))
    return Response(prop_services.proposition_summary(prop), status=201)


@api_view(["GET", "PATCH", "DELETE"])
def proposition_detail(request: Request, code: str, local_id: str) -> Response:
    proceeding = _proceeding(code)
    try:
        prop = prop_services.proposition_or_404(proceeding, local_id)
        if request.method == "GET":
            sc = SourceScope(proceeding)
            positions = list(prop_services.visible_positions(prop))
            show_kept(([prop], "advanced_by"), (positions, "party"))
            out = prop_services.proposition_summary(prop)
            out["evidence_uses"] = [
                evidence.use_payload(use, request.user)
                for use in evidence.visible_uses(proceeding, proposition=prop)
            ]
            out["positions"] = [prop_services.position_payload(p, sc) for p in positions]
            out["links"] = [
                {"link_id": l.id, "claim": l.claim.local_id, "element_id": l.element_id, "role": l.role,
                 "reasoning": l.reasoning, "review_status": l.review_status}
                for l in prop.links.select_related("claim")
            ]
            return Response(out)
        if request.method == "DELETE":
            prop_services.delete_proposition(prop)
            return Response(status=204)
        data = _valid(PropositionIn, request.data, partial=True)
        data.pop("link", None)
        prop = prop_services.update_proposition(proposition=prop, data=data)
    except AnalysisError as exc:
        return _error(exc)
    show_kept(([prop], "advanced_by"))
    return Response(prop_services.proposition_summary(prop))


@api_view(["POST"])
def proposition_positions(request: Request, code: str, local_id: str) -> Response:
    proceeding = _proceeding(code)
    try:
        prop = prop_services.proposition_or_404(proceeding, local_id)
        pos = prop_services.add_position(proposition=prop, user=request.user, data=_valid(PositionIn, request.data))
    except AnalysisError as exc:
        return _error(exc)
    show_kept(([pos], "party"))
    return Response(prop_services.position_payload(pos, SourceScope(proceeding)), status=201)


@api_view(["DELETE"])
def position_detail(request: Request, code: str, position_id: int) -> Response:
    try:
        prop_services.position_or_404(_proceeding(code), position_id).delete()
    except AnalysisError as exc:
        return _error(exc)
    return Response(status=204)


@api_view(["POST"])
def proposition_links(request: Request, code: str, local_id: str) -> Response:
    proceeding = _proceeding(code)
    data = _valid(LinkIn, request.data)
    try:
        prop = prop_services.proposition_or_404(proceeding, local_id)
        claim = ClaimIssue.objects.filter(proceeding=proceeding, local_id=data["claim"]).first()
        if claim is None:
            raise AnalysisError("That allegation is not in this proceeding.", 404, "not_found")
        link = prop_services.link_proposition(
            proposition=prop, claim=claim, user=request.user, element_id=data.get("element_id"),
            role=data.get("role") or ElementProposition.Role.SUPPORTS, reasoning=data.get("reasoning") or "",
        )
    except AnalysisError as exc:
        return _error(exc)
    return Response({"link_id": link.id, "claim": claim.local_id, "element_id": link.element_id, "role": link.role},
                    status=201)


@api_view(["PATCH", "DELETE"])
def link_detail(request: Request, code: str, link_id: int) -> Response:
    try:
        link = prop_services.link_or_404(_proceeding(code), link_id)
        if request.method == "DELETE":
            link.delete()
            return Response(status=204)
        link = prop_services.update_link(link=link, data=_valid(LinkUpdateIn, request.data, partial=True))
    except AnalysisError as exc:
        return _error(exc)
    return Response({"link_id": link.id, "role": link.role, "reasoning": link.reasoning,
                     "review_status": link.review_status})
