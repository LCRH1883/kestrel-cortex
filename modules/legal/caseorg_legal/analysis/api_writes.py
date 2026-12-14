"""Relationship-map writes: event relations, incidents, saved graph views.

Every route is addressed by proceeding code; records of another proceeding (or,
for views, of another user) answer 404 exactly like missing ones. Updates send
the ``revision`` they were based on; an older one gets 409 ``stale_revision``.
"""

from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.chronology.models import EventRelation, RelationSource

from .api import _error, _proceeding, _valid
from .models import IncidentEvent
from .services import graph_views as view_services
from .services import incidents as incident_services
from .services import relations as relation_services
from .services.common import AnalysisError

# ------------------------------------------------------------------ inputs


class SourceIn(serializers.Serializer):
    evidence_use_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    anchor_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    direction = serializers.ChoiceField(RelationSource.Direction.choices, required=False)
    explanation = serializers.CharField(max_length=10000, required=False, allow_blank=True)


class RelationIn(serializers.Serializer):
    from_event = serializers.IntegerField(min_value=1)
    to_event = serializers.IntegerField(min_value=1)
    kind = serializers.ChoiceField(EventRelation.Kind.choices)
    explanation = serializers.CharField(max_length=10000, required=False, allow_blank=True)
    proponent_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    this_case_only = serializers.BooleanField(required=False, default=True)
    review_status = serializers.ChoiceField(EventRelation.ReviewStatus.choices, required=False)
    dispute_state = serializers.ChoiceField(EventRelation.DisputeState.choices, required=False)
    sources = SourceIn(many=True, required=False)


class RelationUpdateIn(serializers.Serializer):
    revision = serializers.IntegerField(min_value=1, required=False)
    kind = serializers.ChoiceField(EventRelation.Kind.choices, required=False)
    explanation = serializers.CharField(max_length=10000, required=False, allow_blank=True)
    proponent_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    review_status = serializers.ChoiceField(EventRelation.ReviewStatus.choices, required=False)
    dispute_state = serializers.ChoiceField(EventRelation.DisputeState.choices, required=False)


class ParentField(serializers.Field):
    """An incident's parent: its local_id ("INC-2"), its numeric id, or null."""

    def to_internal_value(self, data):
        if data is None or data == "":
            return None
        if isinstance(data, bool) or not isinstance(data, (str, int)):
            raise serializers.ValidationError("Give the parent incident's ID, e.g. INC-2.")
        return data

    def to_representation(self, value):
        return value


class IncidentIn(serializers.Serializer):
    label = serializers.CharField(max_length=300, required=False, allow_blank=True)
    summary = serializers.CharField(max_length=10000, required=False, allow_blank=True)
    parent = ParentField(required=False, allow_null=True)
    revision = serializers.IntegerField(min_value=1, required=False)


class MemberIn(serializers.Serializer):
    event_id = serializers.IntegerField(min_value=1, required=False)
    role = serializers.ChoiceField(IncidentEvent.Role.choices, required=False)
    note = serializers.CharField(max_length=300, required=False, allow_blank=True)


class ViewIn(serializers.Serializer):
    name = serializers.CharField(max_length=200, required=False, allow_blank=True)
    kind = serializers.ChoiceField(["relationship", "proof"], required=False)
    config = serializers.JSONField(required=False)
    revision = serializers.IntegerField(min_value=1, required=False)


# ------------------------------------------------------------------ event relations


@api_view(["GET", "POST"])
def relations(request: Request, code: str, **kwargs) -> Response:
    """GET ?event=<id>&include_rejected=1 lists relations visible here; POST creates one."""
    proceeding = _proceeding(code)
    if request.method == "GET":
        event = request.query_params.get("event")
        return Response(relation_services.list_relations(
            proceeding, event_id=int(event) if event and event.isdigit() else None,
            include_rejected=request.query_params.get("include_rejected") in ("1", "true"),
        ))
    data = _valid(RelationIn, request.data)
    try:
        rel = relation_services.create_relation(proceeding=proceeding, user=request.user, data=data)
    except AnalysisError as exc:
        return _error(exc)
    return Response(relation_services.relation_payload(rel, proceeding), status=201)


@api_view(["GET", "PATCH", "DELETE"])
def relation_detail(request: Request, code: str, relation_id: int) -> Response:
    proceeding = _proceeding(code)
    try:
        rel = relation_services.relation_or_404(proceeding, relation_id)
        if request.method == "DELETE":
            relation_services.delete_relation(rel)
            return Response(status=204)
        if request.method == "PATCH":
            data = _valid(RelationUpdateIn, request.data, partial=True)
            rel = relation_services.update_relation(proceeding=proceeding, relation=rel, data=data)
    except AnalysisError as exc:
        return _error(exc)
    return Response(relation_services.relation_payload(rel, proceeding))


@api_view(["POST"])
def relation_sources(request: Request, code: str, relation_id: int) -> Response:
    proceeding = _proceeding(code)
    data = _valid(SourceIn, request.data)
    try:
        rel = relation_services.relation_or_404(proceeding, relation_id)
        rel = relation_services.add_source(proceeding=proceeding, relation=rel, user=request.user, data=data)
    except AnalysisError as exc:
        return _error(exc)
    return Response(relation_services.relation_payload(rel, proceeding), status=201)


@api_view(["DELETE"])
def relation_source_detail(request: Request, code: str, relation_id: int, source_id: int) -> Response:
    """Removes one source; answers the updated relation (200) so the client keeps its revision."""
    proceeding = _proceeding(code)
    try:
        rel = relation_services.relation_or_404(proceeding, relation_id)
        rel = relation_services.remove_source(proceeding=proceeding, relation=rel, source_id=source_id)
    except AnalysisError as exc:
        return _error(exc)
    return Response(relation_services.relation_payload(rel, proceeding))


# ------------------------------------------------------------------ incidents


@api_view(["GET", "POST"])
def incidents(request: Request, code: str) -> Response:
    proceeding = _proceeding(code)
    if request.method == "GET":
        return Response(incident_services.list_incidents(proceeding))
    data = _valid(IncidentIn, request.data)
    try:
        inc = incident_services.create_incident(proceeding=proceeding, user=request.user, data=data)
    except AnalysisError as exc:
        return _error(exc)
    return Response(incident_services.incident_detail(inc), status=201)


@api_view(["GET", "PATCH", "DELETE"])
def incident_detail(request: Request, code: str, local_id: str) -> Response:
    proceeding = _proceeding(code)
    try:
        inc = incident_services.incident_or_404(proceeding, local_id)
        if request.method == "DELETE":
            incident_services.delete_incident(inc)
            return Response(status=204)
        if request.method == "PATCH":
            inc = incident_services.update_incident(incident=inc, data=_valid(IncidentIn, request.data, partial=True))
    except AnalysisError as exc:
        return _error(exc)
    return Response(incident_services.incident_detail(inc))


@api_view(["POST"])
def incident_events(request: Request, code: str, local_id: str) -> Response:
    proceeding = _proceeding(code)
    data = _valid(MemberIn, request.data)
    try:
        inc = incident_services.incident_or_404(proceeding, local_id)
        member = incident_services.add_member(incident=inc, data=data)
    except AnalysisError as exc:
        return _error(exc)
    return Response(incident_services.member_payload(member), status=201)


@api_view(["PATCH", "DELETE"])
def incident_event_detail(request: Request, code: str, local_id: str, membership_id: int) -> Response:
    proceeding = _proceeding(code)
    try:
        inc = incident_services.incident_or_404(proceeding, local_id)
        member = incident_services.member_or_404(inc, membership_id)
        if request.method == "DELETE":
            incident_services.delete_member(member)
            return Response(status=204)
        member = incident_services.update_member(member=member, data=_valid(MemberIn, request.data, partial=True))
    except AnalysisError as exc:
        return _error(exc)
    return Response(incident_services.member_payload(member))


# ------------------------------------------------------------------ saved graph views


@api_view(["GET", "POST"])
def graph_views(request: Request, code: str) -> Response:
    proceeding = _proceeding(code)
    if request.method == "GET":
        try:
            return Response(view_services.list_views(request.user, proceeding, request.query_params.get("kind")))
        except AnalysisError as exc:
            return _error(exc)
    data = _valid(ViewIn, request.data)
    try:
        view = view_services.create_view(user=request.user, proceeding=proceeding, data=data)
    except AnalysisError as exc:
        return _error(exc)
    return Response(view_services.view_payload(view), status=201)


@api_view(["GET", "PATCH", "DELETE"])
def graph_view_detail(request: Request, code: str, view_id: int) -> Response:
    proceeding = _proceeding(code)
    try:
        view = view_services.view_for(request.user, proceeding, view_id)
        if request.method == "DELETE":
            view_services.delete_view(view)
            return Response(status=204)
        if request.method == "PATCH":
            view = view_services.update_view(view=view, data=_valid(ViewIn, request.data, partial=True))
    except AnalysisError as exc:
        return _error(exc)
    return Response(view_services.view_payload(view))


@api_view(["PUT"])
def graph_view_positions(request: Request, code: str, view_id: int) -> Response:
    proceeding = _proceeding(code)
    try:
        view = view_services.view_for(request.user, proceeding, view_id)
        view = view_services.replace_positions(view=view, positions=request.data.get("positions") if isinstance(request.data, dict) else None)
    except AnalysisError as exc:
        return _error(exc)
    return Response(view_services.view_payload(view))
