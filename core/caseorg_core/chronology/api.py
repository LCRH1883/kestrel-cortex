"""Chronology API. Everything is computed for the proceeding in the URL (plus any compared ones)."""

from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.cases.models import ClaimIssue, Proceeding

from . import grid, services
from .account_marks import MAX_PEOPLE
from .models import ClaimEvent, DateQualifier, Event, EventAccount, EventRelation, EventRole, Precision, RangeMeaning


class DatesIn(serializers.Serializer):
    precision = serializers.ChoiceField(Precision.choices, required=False)
    date_start = serializers.DateField(required=False, allow_null=True)
    date_end = serializers.DateField(required=False, allow_null=True)
    range_meaning = serializers.ChoiceField(RangeMeaning.choices, required=False)
    time = serializers.TimeField(required=False, allow_null=True)
    timezone = serializers.CharField(max_length=64, required=False, allow_blank=True)
    date_text = serializers.CharField(max_length=200, required=False, allow_blank=True)
    date_qualifier = serializers.ChoiceField(DateQualifier.choices, required=False)
    manual_order = serializers.IntegerField(required=False, allow_null=True, min_value=-1_000_000, max_value=1_000_000)


class EventIn(DatesIn):
    description = serializers.CharField(max_length=5000)
    kind = serializers.ChoiceField(Event.Kind.choices, required=False)
    notes = serializers.CharField(max_length=20000, required=False, allow_blank=True)
    claim = serializers.CharField(max_length=20, required=False, allow_blank=True)
    claim_role = serializers.ChoiceField(ClaimEvent.Role.choices, required=False)


class SourceIn(serializers.Serializer):
    """The passage a new event is taken from: saved as its first account (the original record)."""

    anchor_id = serializers.IntegerField(min_value=1)
    source_text = serializers.CharField(max_length=300, required=False, allow_blank=True)
    wording = serializers.CharField(max_length=10000, required=False, allow_blank=True)


class PersonRoleIn(serializers.Serializer):
    party_id = serializers.IntegerField(min_value=1)
    role = serializers.ChoiceField(EventRole.Role.choices, required=False, default=EventRole.Role.MENTIONED)


class ThingIn(serializers.Serializer):
    thing_id = serializers.IntegerField(min_value=1)


class EventCreateIn(EventIn):
    source = SourceIn(required=False)
    more_sources = SourceIn(many=True, required=False)
    people = PersonRoleIn(many=True, required=False)
    things = ThingIn(many=True, required=False)


class AccountIn(DatesIn):
    relation = serializers.ChoiceField(EventAccount.Relation.choices, required=False)
    party_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    source_text = serializers.CharField(max_length=300, required=False, allow_blank=True)
    wording = serializers.CharField(max_length=10000, required=False, allow_blank=True)
    recorded_on = serializers.DateField(required=False, allow_null=True)
    use_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    anchor_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    notes = serializers.CharField(max_length=5000, required=False, allow_blank=True)
    this_case_only = serializers.BooleanField(required=False, default=False)


class RoleIn(serializers.Serializer):
    party_id = serializers.IntegerField(min_value=1)
    role = serializers.ChoiceField(EventRole.Role.choices)
    note = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")


class RelationIn(serializers.Serializer):
    to_event = serializers.IntegerField(min_value=1)
    kind = serializers.ChoiceField(EventRelation.Kind.choices)
    explanation = serializers.CharField(max_length=5000, required=False, allow_blank=True, default="")
    anchor_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    this_case_only = serializers.BooleanField(required=False, default=False)


class ClaimLinkIn(serializers.Serializer):
    claim = serializers.CharField(max_length=20)
    role = serializers.ChoiceField(ClaimEvent.Role.choices, required=False)


class ShareIn(serializers.Serializer):
    to = serializers.SlugField(max_length=20)


def _error(exc: services.ChronologyError) -> Response:
    return Response({"detail": str(exc)}, status=exc.status)


def _one(proceeding: Proceeding, event_id: int) -> dict:
    view = services.View(proceeding)
    return services.event_payload(services.event_or_404(proceeding, event_id), [view], view)


@api_view(["GET"])
def chronology(request: Request, code: str) -> Response:
    """GET ?claim=A12&party=<party id>&party_group=<group id>&kind=core|context&compare=C2,C3&mode=all|strict
           &filters=<JSON filter rows>&archived=hide|include|only&sort=date|-date|added|-added|event
           &from=YYYY-MM-DD&to=YYYY-MM-DD&columns=date,event,...&marks=<party id>,<party id>

    compare adds other proceedings; each row lists the cases it is visible in.
    mode=all (default): everything each compared case may see. mode=strict: only what
    this proceeding may see; compared cases only add "also in" badges.
    filters: [{"field": "issue", "op": "any", "values": ["A2"]}, ...] (``grid.FIELDS``); "total" counts the rows
    before the filters, so the grid can say "18 of 212 events". columns is echoed back as the grid's column set.
    marks: two to four people; adds "account_marks", their accounts against the first person's (``account_marks``).
    """
    proceeding = get_object_or_404(Proceeding, code=code)
    params = request.query_params
    claim = None
    if params.get("claim"):
        claim = get_object_or_404(ClaimIssue, proceeding=proceeding, local_id=params["claim"])
    compare = []
    if params.get("compare"):
        codes = [c.strip() for c in params["compare"].split(",") if c.strip()]
        compare = list(Proceeding.objects.filter(code__in=codes))
    parties = params.getlist("party")
    groups = params.getlist("party_group")
    if any(not raw.isascii() or not raw.isdigit() for raw in parties + groups):
        return Response({"detail": "Party and group filters must be IDs."}, status=400)
    kind = params.get("kind") if params.get("kind") in Event.Kind.values else None
    mode = params.get("mode", "all")
    if mode not in ("all", "strict"):
        return Response({"detail": "mode must be all or strict."}, status=400)
    try:
        choices = grid.clean_query(params)
    except services.ChronologyError as exc:
        return _error(exc)
    columns = [c for c in (params.get("columns") or "").split(",") if c]
    if any(c not in grid.COLUMNS for c in columns):
        return Response({"detail": "One of the columns is not in this list."}, status=400)
    marks = [m for m in (params.get("marks") or "").split(",") if m]
    if any(not m.isascii() or not m.isdigit() for m in marks) or len(marks) == 1 or len(marks) > MAX_PEOPLE:
        return Response({"detail": "marks must name two to four people by ID."}, status=400)
    body = services.timeline(
        proceeding, marks=[int(m) for m in marks], compare=compare, claim=claim, party_ids=[int(raw) for raw in parties],
        group_ids=[int(raw) for raw in groups], kind=kind, mode=mode, **choices,
    )
    body["columns"] = columns or list(grid.COLUMNS[:7])
    return Response(body)


def _flag(request: Request, name: str) -> bool:
    value = request.data.get(name) if isinstance(request.data, dict) else None
    return value is True


def _body(request: Request) -> dict:
    return request.data if isinstance(request.data, dict) else {}


@api_view(["POST"])
def events_bulk(request: Request, code: str) -> Response:
    """POST {"op", "ids", "tag"|"issue"|"person", "role"?, "preview": true|false}: one change to many events.
    POST {"undo": [steps]}: put back an earlier change (its "undo" answer)."""
    proceeding = get_object_or_404(Proceeding, code=code)
    data = _body(request)
    try:
        if "undo" in data:
            return Response({"results": grid.bulk_undo(request.user, proceeding, data["undo"])})
        return Response(grid.bulk_change(request.user, proceeding, data, preview=_flag(request, "preview")))
    except services.ChronologyError as exc:
        return _error(exc)


@api_view(["POST"])
def events_merge(request: Request, code: str) -> Response:
    """POST {"ids": [base, ...], "preview": true|false}. The first event is the base. POST {"undo": {...}} undoes."""
    proceeding = get_object_or_404(Proceeding, code=code)
    data = _body(request)
    try:
        if "undo" in data:
            return Response(grid.undo_merge(request.user, proceeding, data["undo"]))
        return Response(grid.merge(request.user, proceeding, data, preview=_flag(request, "preview")))
    except services.ChronologyError as exc:
        return _error(exc)


@api_view(["POST"])
def event_copy(request: Request, code: str, event_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    try:
        copy = grid.copy_event(request.user, proceeding, event_id)
    except services.ChronologyError as exc:
        return _error(exc)
    return Response(_one(proceeding, copy.id), status=201)


@api_view(["POST"])
def events(request: Request, code: str) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    form = EventCreateIn(data=request.data)
    form.is_valid(raise_exception=True)
    data = form.validated_data
    claim = None
    if data.get("claim"):
        claim = get_object_or_404(ClaimIssue, proceeding=proceeding, local_id=data["claim"])
    try:
        event = services.create_event(
            proceeding=proceeding, user=request.user, description=data["description"],
            kind=data.get("kind") or Event.Kind.CORE, dates=data, claim=claim,
            claim_role=data.get("claim_role") or ClaimEvent.Role.CORE, source=data.get("source"),
            more_sources=data.get("more_sources"), people=data.get("people"), things=data.get("things"),
            notes=data.get("notes") or "",
        )
    except services.ChronologyError as exc:
        return _error(exc)
    return Response(_one(proceeding, event.id), status=201)


@api_view(["GET", "PATCH", "DELETE"])
def event_detail(request: Request, code: str, event_id: int) -> Response:
    """DELETE removes the event from this proceeding (and deletes it if no other proceeding links it)."""
    proceeding = get_object_or_404(Proceeding, code=code)
    try:
        event = services.event_or_404(proceeding, event_id)
        if request.method == "DELETE":
            services.unlink_event(event=event, proceeding=proceeding)
            return Response(status=204)
        if request.method == "PATCH":
            form = EventIn(data=request.data, partial=True)
            form.is_valid(raise_exception=True)
            services.update_event(event=event, data=dict(form.validated_data))
        return Response(_one(proceeding, event.id))
    except services.ChronologyError as exc:
        return _error(exc)


@api_view(["POST"])
def event_accounts(request: Request, code: str, event_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    form = AccountIn(data=request.data)
    form.is_valid(raise_exception=True)
    try:
        event = services.event_or_404(proceeding, event_id)
        services.add_account(event=event, proceeding=proceeding, user=request.user, data=dict(form.validated_data))
    except services.ChronologyError as exc:
        return _error(exc)
    return Response(_one(proceeding, event_id), status=201)


@api_view(["DELETE"])
def account_detail(request: Request, code: str, account_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    try:
        services.account_or_404(proceeding, account_id).delete()
    except services.ChronologyError as exc:
        return _error(exc)
    return Response(status=204)


@api_view(["POST"])
def event_roles(request: Request, code: str, event_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    form = RoleIn(data=request.data)
    form.is_valid(raise_exception=True)
    try:
        event = services.event_or_404(proceeding, event_id)
        services.add_role(event=event, **form.validated_data)
    except services.ChronologyError as exc:
        return _error(exc)
    return Response(_one(proceeding, event_id), status=201)


@api_view(["DELETE"])
def role_detail(request: Request, code: str, role_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    get_object_or_404(EventRole, id=role_id, event__links__proceeding=proceeding).delete()
    return Response(status=204)


@api_view(["POST"])
def event_relations(request: Request, code: str, event_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    form = RelationIn(data=request.data)
    form.is_valid(raise_exception=True)
    try:
        event = services.event_or_404(proceeding, event_id)
        services.add_relation(event=event, proceeding=proceeding, user=request.user, **form.validated_data)
    except services.ChronologyError as exc:
        return _error(exc)
    return Response(_one(proceeding, event_id), status=201)


@api_view(["DELETE"])
def relation_detail(request: Request, code: str, relation_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    try:
        services.relation_or_404(proceeding, relation_id).delete()
    except services.ChronologyError as exc:
        return _error(exc)
    return Response(status=204)


@api_view(["POST"])
def event_claims(request: Request, code: str, event_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    form = ClaimLinkIn(data=request.data)
    form.is_valid(raise_exception=True)
    claim = get_object_or_404(ClaimIssue, proceeding=proceeding, local_id=form.validated_data["claim"])
    try:
        event = services.event_or_404(proceeding, event_id)
        services.link_claim(event=event, proceeding=proceeding, claim=claim,
                            role=form.validated_data.get("role") or ClaimEvent.Role.CORE)
    except services.ChronologyError as exc:
        return _error(exc)
    return Response(_one(proceeding, event_id), status=201)


@api_view(["POST"])
def event_share(request: Request, code: str, event_id: int) -> Response:
    """Link an event visible here into another proceeding (accounts stay scoped per proceeding)."""
    proceeding = get_object_or_404(Proceeding, code=code)
    form = ShareIn(data=request.data)
    form.is_valid(raise_exception=True)
    target = get_object_or_404(Proceeding, code=form.validated_data["to"])
    try:
        event = services.event_or_404(proceeding, event_id)
    except services.ChronologyError as exc:
        return _error(exc)
    services.share_event(event=event, to=target)
    return Response(_one(proceeding, event_id), status=201)
