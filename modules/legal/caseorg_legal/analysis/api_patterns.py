"""Pattern hypotheses and storyline lanes.

Routes (under ``/api/proceedings/<code>/analysis/``):

- ``GET patterns`` -> ``PatternSummary[]``; ``POST patterns`` ``{label, proposition, criteria?, rationale?,
  status?, proponent_id? (ProceedingParty id), claim? (local id)}`` -> 201 ``PatternDetail``;
- ``GET/PATCH/DELETE patterns/<local_id>`` (PATCH sends ``revision``; stale -> 409 ``stale_revision``);
- ``POST patterns/<local_id>/members`` ``{event_id | incident (local id or id), relation?, explanation?,
  anchor_id?}`` -> 201 ``PatternMemberRow``; a repeat target -> 409 ``duplicate``;
- ``PATCH/DELETE pattern-members/<id>`` ``{relation?, explanation?, anchor_id?}`` -> ``PatternMemberRow`` / 204;
- ``GET storyline?focus=party:<party id>|incident:<local id>|pattern:<local id>&compare=&mode=&from=&to=``
  -> ``StorylineResponse``.

Unknown proceedings, another proceeding's records, hidden events and hidden passages answer the generic 404.
"""

from django.db import transaction
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding

from .models import PatternHypothesis, PatternMember
from .services import patterns as svc
from .services.common import AnalysisError

NOT_FOUND = svc.NOT_FOUND


class PatternIn(serializers.Serializer):
    label = serializers.CharField(max_length=300, required=False, allow_blank=True)
    proposition = serializers.CharField(max_length=10000, required=False, allow_blank=True)
    criteria = serializers.CharField(max_length=10000, required=False, allow_blank=True)
    rationale = serializers.CharField(max_length=10000, required=False, allow_blank=True)
    status = serializers.ChoiceField(PatternHypothesis.Status.choices, required=False)
    proponent_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    claim = serializers.CharField(max_length=20, required=False, allow_null=True, allow_blank=True)
    revision = serializers.IntegerField(min_value=1, required=False)


class MemberIn(serializers.Serializer):
    event_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    incident = serializers.CharField(max_length=20, required=False, allow_null=True, allow_blank=True)
    relation = serializers.ChoiceField(PatternMember.Relation.choices, required=False)
    explanation = serializers.CharField(max_length=10000, required=False, allow_blank=True)
    anchor_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)


class MemberUpdateIn(serializers.Serializer):
    relation = serializers.ChoiceField(PatternMember.Relation.choices, required=False)
    explanation = serializers.CharField(max_length=10000, required=False, allow_blank=True)
    anchor_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)


def _not_found() -> Response:
    return Response({"detail": NOT_FOUND}, status=404)


def _error(exc: AnalysisError) -> Response:
    if exc.status == 404:
        return _not_found()
    return Response({"detail": str(exc), "code": exc.code}, status=exc.status)


def _invalid(form) -> Response:
    return Response({"detail": "Check the fields marked.", "code": "invalid", "errors": form.errors}, status=400)


def _proceeding(code: str) -> Proceeding | None:
    return Proceeding.objects.filter(code=code).first()


@api_view(["GET", "POST"])
def patterns(request: Request, code: str) -> Response:
    proceeding = _proceeding(code)
    if proceeding is None:
        return _not_found()
    if request.method == "GET":
        return Response(svc.list_patterns(proceeding))
    form = PatternIn(data=request.data)
    if not form.is_valid():
        return _invalid(form)
    try:
        pattern = svc.create_pattern(proceeding=proceeding, user=request.user, data=dict(form.validated_data))
    except AnalysisError as exc:
        return _error(exc)
    return Response(svc.detail(svc.pattern_or_404(proceeding, pattern.local_id)), status=201)


@api_view(["GET", "PATCH", "DELETE"])
def pattern_detail(request: Request, code: str, local_id: str) -> Response:
    proceeding = _proceeding(code)
    if proceeding is None:
        return _not_found()
    try:
        pattern = svc.pattern_or_404(proceeding, local_id)
        if request.method == "DELETE":
            svc.delete_pattern(pattern)
            return Response(status=204)
        if request.method == "PATCH":
            form = PatternIn(data=request.data, partial=True)
            if not form.is_valid():
                return _invalid(form)
            pattern = svc.update_pattern(pattern=pattern, data=dict(form.validated_data))
    except AnalysisError as exc:
        return _error(exc)
    return Response(svc.detail(pattern))


@api_view(["POST"])
def pattern_members(request: Request, code: str, local_id: str) -> Response:
    proceeding = _proceeding(code)
    if proceeding is None:
        return _not_found()
    form = MemberIn(data=request.data)
    try:
        pattern = svc.pattern_or_404(proceeding, local_id)
        if not form.is_valid():
            return _invalid(form)
        member = svc.add_member(pattern=pattern, user=request.user, data=dict(form.validated_data))
        member = svc.member_or_404(proceeding, member.id)
    except AnalysisError as exc:
        return _error(exc)
    return Response(svc.member_response(member), status=201)


@api_view(["PATCH", "DELETE"])
def member_detail(request: Request, code: str, member_id: int) -> Response:
    proceeding = _proceeding(code)
    if proceeding is None:
        return _not_found()
    try:
        member = svc.member_or_404(proceeding, member_id)
        if request.method == "DELETE":
            with transaction.atomic():
                member.delete()
            return Response(status=204)
        form = MemberUpdateIn(data=request.data, partial=True)
        if not form.is_valid():
            return _invalid(form)
        member = svc.update_member(member=member, data=dict(form.validated_data))
    except AnalysisError as exc:
        return _error(exc)
    return Response(svc.member_response(member))


class StorylineIn(serializers.Serializer):
    focus = serializers.CharField(max_length=60)
    mode = serializers.ChoiceField(("union", "strict"), required=False)
    compare = serializers.ListField(child=serializers.SlugField(max_length=20), required=False, max_length=5)
    to = serializers.DateField(required=False)


StorylineIn._declared_fields["from"] = serializers.DateField(required=False)


@api_view(["GET"])
def storyline(request: Request, code: str) -> Response:
    from .services import storyline as story
    from .services import timeline as tl

    form = StorylineIn(data=request.query_params)
    if not form.is_valid():
        if "focus" in form.errors:
            return Response({"detail": "Choose a person, an incident or a pattern to follow.", "code": "invalid"},
                            status=400)
        return _invalid(form)
    q = form.validated_data
    if q.get("from") and q.get("to") and q["from"] > q["to"]:
        return Response({"detail": "The window starts after it ends.", "code": "invalid"}, status=400)
    try:
        primary, others = tl.resolve_proceedings(code, q.get("compare", []))
        return Response(story.build(primary, others, focus=q["focus"], mode=q.get("mode", "union"),
                                    date_from=q.get("from"), date_to=q.get("to")))
    except AnalysisError as exc:
        return _error(exc)
