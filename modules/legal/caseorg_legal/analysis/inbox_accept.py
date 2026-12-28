"""Inbox → AI suggestions: accept several at once.

``POST proceedings/<code>/inbox/suggestions/accept`` ``{items: [{key, revision?, seen?}]}`` (at most 100)
-> ``{accepted: [key], refused: [{key, reason}]}``.

A person ticks the rows and confirms. Each one is then accepted exactly as **Accept** does it: by its own service, with
the same scope, policy and quote checks, its own activity record, and in its own transaction. One that cannot be
accepted stays in the list with the reason, and does not hold up the others.

``seen`` holds the codes of the things to check that the person was shown for that row. They are worked out again here,
and a warning that was not shown leaves the row waiting. The codes go into the record of the acceptance, never the words.
A request without ``seen``, from an older screen, works as before.

Only the short kinds can be ticked, where the row says all there is to decide. A deadline, an allegation, an argument,
a draft, a new order, a translation or a conclusion of the AI must be opened and read by itself.
"""

from __future__ import annotations

from django.db import transaction
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.ai.models import Proposal, Snippet
from caseorg_core.ai.services import proposals as ai_proposals
from caseorg_core.ai.services import snippets as ai_snippets
from caseorg_core.cases.models import Proceeding

from .services import suggestion_checks

MOST = 100
PROPOSAL_KINDS = frozenset({
    Proposal.Kind.TASK, Proposal.Kind.EVENT, Proposal.Kind.TAG, Proposal.Kind.COMMENT, Proposal.Kind.EVIDENCE_USE,
})
SNIPPET_KINDS = frozenset({Snippet.Kind.QUOTE, Snippet.Kind.TIMELINE_POINT})
ONE_BY_ONE = "Open this suggestion and decide it by itself."
GONE = "This suggestion is no longer available."
DECIDED = "This suggestion was already decided."
NEW_WARNING = "Something to check came up since you looked: {short}"


def proposal_can_be_ticked(row: dict) -> bool:
    return row["status"] == Proposal.Status.PENDING and row["kind"] in PROPOSAL_KINDS and not row["accept_blocked"]


def snippet_can_be_ticked(row: dict) -> bool:
    return row["status"] == Snippet.Status.CANDIDATE and row["kind"] in SNIPPET_KINDS


class _Refused(Exception):
    pass


class ItemIn(serializers.Serializer):
    key = serializers.RegexField(r"^(proposal|snippet):[1-9][0-9]{0,17}$")
    revision = serializers.IntegerField(required=False, min_value=1)
    seen = serializers.ListField(child=serializers.RegexField(r"^[a-z_]{1,40}$"), required=False, max_length=40)


class AcceptIn(serializers.Serializer):
    items = ItemIn(many=True, allow_empty=False, max_length=MOST)


def _shown(findings, seen: list[str] | None) -> list[str]:
    """The codes to record: what still applies and was shown. A warning that was not shown stops the acceptance."""
    if seen is None or findings is None:
        return []
    for check in findings.found:
        if check.level == suggestion_checks.WARNING and check.code not in seen:
            raise _Refused(NEW_WARNING.format(short=check.short))
    return [code for code in suggestion_checks.codes(findings) if code in seen]


def _accept_proposal(user, proceeding, pk, checks):
    proposal = Proposal.objects.filter(pk=pk, proceeding=proceeding).first()
    if proposal is None:
        raise _Refused(GONE)
    if proposal.kind not in PROPOSAL_KINDS:
        raise _Refused(ONE_BY_ONE)
    if proposal.status != Proposal.Status.PENDING:
        raise _Refused(DECIDED)
    ai_proposals.accept_proposal(proposal, user, checks=checks)


def _accept_snippet(user, proceeding, pk, revision, checks):
    snippet = Snippet.objects.select_for_update(of=("self",)).filter(pk=pk, proceeding=proceeding).first()
    if snippet is None:
        raise _Refused(GONE)
    if snippet.kind not in SNIPPET_KINDS:
        raise _Refused(ONE_BY_ONE)
    if snippet.status != Snippet.Status.CANDIDATE:
        raise _Refused(DECIDED)
    ai_snippets.review_snippet(user, proceeding, pk, status=Snippet.Status.APPROVED, expected_revision=revision,
                               checks=checks)


@api_view(["POST"])
def accept_several(request: Request, code: str) -> Response:
    proceeding = Proceeding.objects.filter(code=code).first()
    if proceeding is None:
        return Response({"detail": "No such case."}, status=404)
    form = AcceptIn(data=request.data)
    form.is_valid(raise_exception=True)
    accepted, refused = [], []
    items = {item["key"]: item for item in form.validated_data["items"]}
    # Worked out once, before anything is accepted: two suggestions for one day must not hold up each other.
    findings = suggestion_checks.for_keys(request.user, proceeding, [k for k, item in items.items() if "seen" in item])
    for key, item in items.items():
        source, pk = key.split(":")
        try:
            with transaction.atomic():
                checks = _shown(findings.get(key), item.get("seen"))
                if source == "proposal":
                    _accept_proposal(request.user, proceeding, int(pk), checks)
                else:
                    _accept_snippet(request.user, proceeding, int(pk), item.get("revision"), checks)
        except (_Refused, ai_proposals.ProposalError, ai_snippets.SnippetError) as exc:
            refused.append({"key": key, "reason": str(exc)})
        else:
            accepted.append(key)
    return Response({"accepted": accepted, "refused": refused})
