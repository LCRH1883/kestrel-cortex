"""Deterministic suggestion rules and reviewed search terms.

Routes (under ``/api/proceedings/<code>/analysis/``):

- ``POST suggestions/rules`` -> ``RuleRunResult`` (runs every rule; re-running creates nothing new);
- ``GET search-terms`` -> ``SearchTermRow[]`` (terms whose target this proceeding may see now);
- ``POST search-terms`` ``{term, kind?, target: "event:12" | "prop:P3" | ..., note?}`` -> 201 ``SearchTermRow``;
- ``DELETE search-terms/<id>`` -> 204.

Unknown proceedings, unknown or hidden targets and terms: generic 404. A duplicate term for the same target:
409 ``duplicate``.
"""

from django.db import transaction
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding
from caseorg_core.chronology.models import ClaimEvent

from .models import SearchTerm
from .services import search_terms as terms
from .services.common import AnalysisError

NOT_FOUND = "No such record in this proceeding."


class TermIn(serializers.Serializer):
    term = serializers.CharField(max_length=terms.MAX_TERM)
    kind = serializers.ChoiceField(SearchTerm.Kind.choices, required=False)
    target = serializers.CharField(max_length=120)
    note = serializers.CharField(max_length=terms.MAX_NOTE, required=False, allow_blank=True)


def _not_found() -> Response:
    return Response({"detail": NOT_FOUND}, status=404)


def _error(exc: AnalysisError) -> Response:
    if exc.status == 404:
        return _not_found()
    return Response({"detail": str(exc), "code": exc.code}, status=exc.status)


def _proceeding(code: str) -> Proceeding | None:
    return Proceeding.objects.filter(code=code).first()


class TimelineSelection(serializers.Serializer):
    event_id = serializers.IntegerField(min_value=1, required=False)
    role = serializers.ChoiceField(choices=ClaimEvent.Role.choices, required=False)
    use_id = serializers.IntegerField(min_value=1)
    claim = serializers.CharField(max_length=20)


@api_view(["POST"])
def run_rules(request: Request, code: str) -> Response:
    from .services import suggestion_rules

    proceeding = _proceeding(code)
    if proceeding is None:
        return _not_found()
    try:
        with transaction.atomic():
            if isinstance(request.data, dict) and request.data.keys() & {"use_id", "claim", "event_id", "role"}:
                from .services.link_timeline import propose_credit
                from .services.claim_events import propose_membership
                selection = TimelineSelection(data=request.data)
                selection.is_valid(raise_exception=True)
                fields = selection.validated_data
                if ("event_id" in fields) != ("role" in fields) or set(request.data) != set(fields):
                    raise AnalysisError("Select both an event and its role or only the credit row.")
                propose = propose_membership if "event_id" in fields else propose_credit
                return Response(propose(proceeding, request.user, **fields))
            return Response(suggestion_rules.run(proceeding, request.user))
    except AnalysisError as exc:
        return _error(exc)


@api_view(["GET", "POST"])
def search_terms(request: Request, code: str) -> Response:
    proceeding = _proceeding(code)
    if proceeding is None:
        return _not_found()
    if request.method == "GET":
        return Response(terms.list_terms(proceeding))
    form = TermIn(data=request.data)
    if not form.is_valid():
        return Response({"detail": "Check the fields marked.", "code": "invalid", "errors": form.errors}, status=400)
    d = form.validated_data
    try:
        term = terms.add_term(proceeding=proceeding, user=request.user, term=d["term"],
                              kind=d.get("kind") or SearchTerm.Kind.ALIAS, target=d["target"], note=d.get("note", ""))
        target = terms.resolve_target(proceeding, term.target_kind, term.target_id)
    except AnalysisError as exc:
        return _error(exc)
    return Response(terms.row(term, target), status=201)


@api_view(["DELETE"])
def search_term_detail(request: Request, code: str, term_id: int) -> Response:
    proceeding = _proceeding(code)
    if proceeding is None:
        return _not_found()
    try:
        term = terms.term_or_404(proceeding, term_id)
    except AnalysisError as exc:
        return _error(exc)
    term.delete()
    return Response(status=204)
