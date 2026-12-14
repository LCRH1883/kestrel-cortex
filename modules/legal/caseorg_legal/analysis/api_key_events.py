"""Key events: structural indicators and the user's separate materiality review.

``GET key-events`` / ``GET key-events/<event_id>`` compute raw indicators on the event-only metric projection
(``services.metrics``) from rows the proceeding may see; compare/mode behave exactly as on the relationship map.
``key-event-reviews`` store the user's priority for an event or incident of this proceeding. A review never
changes any indicator, event, date or evidence. Unknown proceedings, foreign or hidden records: generic 404.
"""

from django.db import transaction
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.cases.models import ClaimIssue, Proceeding
from caseorg_core.chronology.models import Event

from .api_graph import MODES, _error, _Missing, _not_found, _proceedings
from .models import Incident, KeyEventReview, LegalElement
from .services import metrics
from .services.common import AnalysisError, bump, check_revision

NEEDS_RATIONALE = (KeyEventReview.Priority.DEFERRED, KeyEventReview.Priority.NOT_MATERIAL)


class MetricsIn(serializers.Serializer):
    compare = serializers.ListField(child=serializers.SlugField(max_length=20), required=False, max_length=5)
    mode = serializers.ChoiceField(MODES, required=False)
    sort = serializers.ChoiceField(metrics.SORTS, required=False)
    claim = serializers.CharField(max_length=20, required=False, allow_blank=True)
    incident = serializers.CharField(max_length=20, required=False, allow_blank=True)
    limit = serializers.IntegerField(min_value=1, required=False)


def _query(request: Request):
    data = MetricsIn(data=request.query_params)
    if not data.is_valid():
        return None, Response(data.errors, status=400)
    q = dict(data.validated_data)
    q["links"] = request.query_params.getlist("links")
    return q, None


@api_view(["GET"])
def key_events(request: Request, code: str) -> Response:
    q, bad = _query(request)
    if bad is not None:
        return bad
    try:
        primary, others = _proceedings(code, q.get("compare", []))
    except _Missing:
        return _not_found()
    try:
        return Response(metrics.key_events(
            primary, others, mode=q.get("mode", "union"), links=q["links"], sort=q.get("sort", "degree"),
            claim=q.get("claim") or None, incident=q.get("incident") or None,
            limit=q.get("limit", metrics.DEFAULT_LIMIT),
        ))
    except AnalysisError as exc:
        return _error(exc)


@api_view(["GET"])
def key_event_detail(request: Request, code: str, event_id: int) -> Response:
    q, bad = _query(request)
    if bad is not None:
        return bad
    try:
        primary, others = _proceedings(code, q.get("compare", []))
    except _Missing:
        return _not_found()
    try:
        return Response(metrics.key_event_detail(primary, event_id, others, mode=q.get("mode", "union"),
                                                 links=q["links"]))
    except AnalysisError as exc:
        return _error(exc)


# ------------------------------------------------------------------ reviews


class ReviewIn(serializers.Serializer):
    event_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    incident = serializers.CharField(max_length=20, required=False, allow_null=True, allow_blank=True)
    priority = serializers.ChoiceField(KeyEventReview.Priority.choices)
    explanation = serializers.CharField(max_length=10000, required=False, allow_blank=True)
    claim = serializers.CharField(max_length=20, required=False, allow_null=True, allow_blank=True)
    element_ids = serializers.ListField(child=serializers.IntegerField(min_value=1), required=False, max_length=200)


class ReviewUpdateIn(serializers.Serializer):
    revision = serializers.IntegerField(min_value=1, required=False)
    priority = serializers.ChoiceField(KeyEventReview.Priority.choices, required=False)
    explanation = serializers.CharField(max_length=10000, required=False, allow_blank=True)
    claim = serializers.CharField(max_length=20, required=False, allow_null=True, allow_blank=True)
    element_ids = serializers.ListField(child=serializers.IntegerField(min_value=1), required=False, max_length=200)


def _proceeding(code: str) -> Proceeding | None:
    return Proceeding.objects.filter(code=code).first()


def _visible_reviews(proceeding: Proceeding):
    """Reviews of this proceeding whose target it may still see (an event must still be linked to it)."""
    visible = set(Event.objects.filter(links__proceeding=proceeding).values_list("id", flat=True))
    return [r for r in metrics.reviews_qs(proceeding) if r.incident_id or r.event_id in visible]


def _review_or_404(proceeding: Proceeding, review_id: int) -> KeyEventReview:
    r = metrics.reviews_qs(proceeding).filter(id=review_id).first()
    if r is None or (r.event_id and not Event.objects.filter(id=r.event_id, links__proceeding=proceeding).exists()):
        raise AnalysisError(metrics.P.NOT_FOUND, 404, "not_found")
    return r


def _claim_and_elements(proceeding: Proceeding, data: dict, current: KeyEventReview | None = None):
    claim = current.claim if current is not None else None
    if "claim" in data:
        claim = None
        if data["claim"]:
            claim = ClaimIssue.objects.filter(proceeding=proceeding, local_id=data["claim"]).first()
            if claim is None:
                raise AnalysisError("That allegation is not in this proceeding.")
    elements = None
    if "element_ids" in data:
        ids = set(data["element_ids"])
        elements = list(LegalElement.objects.filter(id__in=ids, claim__proceeding=proceeding))
        if len(elements) != len(ids):
            raise AnalysisError("Some elements are not in this proceeding.")
    check = elements if elements is not None else (list(current.elements.all()) if current else [])
    if claim is not None and any(el.claim_id != claim.id for el in check):
        raise AnalysisError(f"Choose elements of {claim.local_id} only.")
    return claim, elements


def _check_rationale(priority: str, explanation: str) -> None:
    if priority in NEEDS_RATIONALE and not (explanation or "").strip():
        raise AnalysisError("Give a rationale for deferring or setting aside this event.", 400, "rationale_required")


def _payload(r: KeyEventReview) -> dict:
    return metrics.review_payload(metrics.reviews_qs(r.proceeding).get(id=r.id))


@api_view(["GET", "POST"])
def reviews(request: Request, code: str) -> Response:
    proceeding = _proceeding(code)
    if proceeding is None:
        return _not_found()
    if request.method == "GET":
        return Response([metrics.review_payload(r) for r in _visible_reviews(proceeding)])
    data = ReviewIn(data=request.data)
    if not data.is_valid():
        return Response(data.errors, status=400)
    d = data.validated_data
    try:
        if bool(d.get("event_id")) == bool(d.get("incident")):
            raise AnalysisError("Choose one event or one incident.")
        target: dict = {}
        if d.get("event_id"):
            event = Event.objects.filter(id=d["event_id"], links__proceeding=proceeding).first()
            if event is None:
                raise AnalysisError(metrics.P.NOT_FOUND, 404, "not_found")
            target["event"] = event
        else:
            inc = Incident.objects.filter(proceeding=proceeding, local_id=d["incident"]).first()
            if inc is None:
                raise AnalysisError(metrics.P.NOT_FOUND, 404, "not_found")
            target["incident"] = inc
        _check_rationale(d["priority"], d.get("explanation", ""))
        claim, elements = _claim_and_elements(proceeding, d)
        existing = KeyEventReview.objects.filter(proceeding=proceeding, **target).first()
        if existing is not None:
            return Response({"detail": "A priority review already exists for this record; edit that one instead.",
                             "code": "review_exists", "review": _payload(existing)}, status=409)
        with transaction.atomic():
            r = KeyEventReview.objects.create(
                proceeding=proceeding, priority=d["priority"], explanation=d.get("explanation", ""), claim=claim,
                created_by=request.user, reviewed_by=request.user, **target,
            )
            if elements:
                r.elements.set(elements)
    except AnalysisError as exc:
        return _error(exc)
    return Response(_payload(r), status=201)


@api_view(["GET", "PATCH", "DELETE"])
def review_detail(request: Request, code: str, review_id: int) -> Response:
    proceeding = _proceeding(code)
    if proceeding is None:
        return _not_found()
    try:
        r = _review_or_404(proceeding, review_id)
        if request.method == "GET":
            return Response(metrics.review_payload(r))
        if request.method == "DELETE":
            r.delete()
            return Response(status=204)
        data = ReviewUpdateIn(data=request.data, partial=True)
        if not data.is_valid():
            return Response(data.errors, status=400)
        d = data.validated_data
        check_revision(r, d.get("revision"))
        priority = d.get("priority", r.priority)
        explanation = d.get("explanation", r.explanation)
        _check_rationale(priority, explanation)
        claim, elements = _claim_and_elements(proceeding, d, r)
        with transaction.atomic():
            r.priority, r.explanation, r.claim, r.reviewed_by = priority, explanation, claim, request.user
            bump(r)
            r.save()
            if elements is not None:
                r.elements.set(elements)
    except AnalysisError as exc:
        return _error(exc)
    return Response(_payload(r))
