"""Synthetic suggestions, search terms and the pattern storyline."""

from __future__ import annotations

from django.db import models, transaction

from caseorg_core.cases.models import ClaimIssue, Proceeding

from .seed_common import _party
from .seed_map import PENDING_PREFIX, STOP_PREFIX
from .seed_origins import EV0093_REGION, MEETING_TEXT, MEMO_TEXT

# ---------------------------------------------------------------- suggestions and search terms
#
# All in C1, created directly with the models (the same rows suggestions.propose would store):
#   SG1  AI (synthetic-fixture / fixture / fixture-run-1), event_relation "contributed_to" from
#        "Lee submitted the approval request" (timeline) to the May 8 memo event (key events), citing the visible
#        EV-0042 p.5 text anchor (supports). Proposed, citations resolved: can be accepted.
#   SG2  AI, event candidate citing the same EV-0042 anchor and one reference that does not
#        resolve: citations_ok false with a generic problem; cannot be accepted until edited.
#   SG3  AI, search_term "stop memo" (alias) -> the memo event. Proposed.
#   SG4  AI, search_term "membrane standup" (synonym) -> the routine site meeting. Rejected with a
#        note: never returned by ordinary search.
#   Search term "site meeting" (alias) -> the routine site meeting event, added by hand (accepted).
# Rows are found again by their idempotency keys ("seed:m6:SG1" ...), so re-seeding creates nothing.

SUGGESTION_RUN = {"provider_name": "synthetic-fixture", "model_id": "fixture", "run_id": "fixture-run-1"}
UNKNOWN_REF = "anchor:999999999"
UNKNOWN_PROBLEM = f"{UNKNOWN_REF} is not available to this proceeding."  # suggestions.unavailable_message
SITE_TERM = "site meeting"
REJECT_NOTE = "Nobody in this case calls the coordination meeting a standup; not a useful search term."
REQUEST_TEXT = "Lee submitted the balcony membrane approval request to Northgate."


def _seed_suggestion(user, c1, key, *, kind, payload, rationale, questions=(), citations=(), problems=(),
                   status="proposed", origin="ai", **fields):
    from .models import GraphSuggestion, SuggestionCitation
    from .services.common import next_local_id

    sg = GraphSuggestion.objects.filter(proceeding=c1, idempotency_key=key).first()
    if sg is not None:
        return sg, False
    existing = list(GraphSuggestion.objects.filter(proceeding=c1).values_list("local_id", flat=True))
    problems = list(problems)
    sg = GraphSuggestion.objects.create(
        proceeding=c1, local_id=next_local_id(existing, "SG", proceeding=c1), kind=kind, payload=payload,
        rationale=rationale, unresolved_questions=list(questions), status=status, origin=origin,
        citations_ok=not problems and all(a is not None for _, _, a in citations), problems=problems,
        destination="local_ai" if origin == "ai" else "ui", idempotency_key=key, created_by=user, **fields,
    )
    for order, (reference, role, anchor) in enumerate(citations):
        SuggestionCitation.objects.create(
            suggestion=sg, anchor=anchor, reference=reference, role=role, order=order,
            quote=(anchor.quote or anchor.description) if anchor is not None else "", resolved=anchor is not None,
            problem="" if anchor is not None else UNKNOWN_PROBLEM,
        )
    return sg, True


def seed_suggestions(user) -> list[str]:
    try:
        from caseorg_core.chronology.models import Event
        from caseorg_core.citations.seed import ev0042_anchor
    except ImportError:
        return ["analysis suggestions: chronology or citations missing; skipped"]
    from django.utils import timezone

    from .models import GraphSuggestion, SearchTerm, SuggestionReview

    c1 = Proceeding.objects.filter(code="C1", is_synthetic=True).first()
    if c1 is None:
        return ["analysis suggestions: C1 missing; skipped"]
    events = {e.description: e for e in Event.objects.filter(
        is_synthetic=True, links__proceeding=c1, description__in=[REQUEST_TEXT, MEMO_TEXT, MEETING_TEXT])}
    request, memo, meeting = (events.get(t) for t in (REQUEST_TEXT, MEMO_TEXT, MEETING_TEXT))
    anchor = ev0042_anchor()
    if request is None or memo is None or meeting is None or anchor is None:
        return ["analysis suggestions: the timeline/key-event events or the EV-0042 anchor are missing; skipped"]
    ref = f"anchor:{anchor.id}"
    S = GraphSuggestion.Status

    sg1, _ = _seed_suggestion(
        user, c1, "seed:m6:SG1", kind="event_relation",
        payload={"from_event": f"event:{request.id}", "to_event": f"event:{memo.id}",
                 "relation_type": "contributed_to", "dispute_state": "unknown"},
        rationale=("Northgate's email says the approval request was still pending on May 3. A pending request "
                   "may be part of why the stop memo was written on May 8; this is a possible sequence only."),
        questions=["Had Northgate decided the request before the memo was signed?"],
        citations=[(ref, "supports", anchor)], **SUGGESTION_RUN,
    )
    sg2, _ = _seed_suggestion(
        user, c1, "seed:m6:SG2", kind="event",
        payload={"description": "Northgate's approvals desk acknowledged Lee's approval request.",
                 "date": {"precision": "month", "date_start": "2024-03-01", "date_end": None, "range_meaning": "lasted",
                          "time": None, "timezone": "", "date_text": "March 2024"}},
        rationale="The May 3 email refers to the request as pending, which suggests it had been received.",
        questions=["Is there a written acknowledgement?"],
        citations=[(ref, "describes", anchor), (UNKNOWN_REF, "supports", None)],
        problems=[{"code": "unavailable", "message": UNKNOWN_PROBLEM}],
        **SUGGESTION_RUN,
    )
    sg3, _ = _seed_suggestion(
        user, c1, "seed:m6:SG3", kind="search_term",
        payload={"term": "stop memo", "kind": "alias", "target": f"event:{memo.id}"},
        rationale="People in this case refer to the May 8 site instruction as the stop memo.", **SUGGESTION_RUN,
    )
    sg4, created = _seed_suggestion(
        user, c1, "seed:m6:SG4", kind="search_term",
        payload={"term": "membrane standup", "kind": "synonym", "target": f"event:{meeting.id}"},
        rationale="Possible informal name for the weekly coordination meeting.",
        status=S.REJECTED, reviewed_by=user, reviewed_at=timezone.now(), **SUGGESTION_RUN,
    )
    if created:
        SuggestionReview.objects.create(suggestion=sg4, reviewer=user, from_status=S.PROPOSED,
                                        to_status=S.REJECTED, note=REJECT_NOTE)
    term, _ = SearchTerm.objects.get_or_create(
        proceeding=c1, term=SITE_TERM, target_kind="event", target_id=meeting.id,
        defaults={"kind": SearchTerm.Kind.ALIAS, "note": "Added by hand (synthetic example).", "created_by": user},
    )
    return [
        f"analysis suggestions: C1 suggestions {sg1.local_id} ({sg1.id}, event relation, {sg1.status}), "
        f"{sg2.local_id} ({sg2.id}, event, citation problem), {sg3.local_id} ({sg3.id}, search term 'stop memo'), "
        f"{sg4.local_id} ({sg4.id}, {sg4.status}); anchor {anchor.id}; events request {request.id}, "
        f"memo {memo.id}, meeting {meeting.id}",
        f"analysis suggestions: C1 search term '{term.term}' ({term.id}) -> event {meeting.id}",
    ]


def remove_suggestions() -> int:
    """Suggestions, their citations (PROTECT on anchors) and reviews, search terms and runs of synthetic
    proceedings, plus any citation of synthetic evidence elsewhere."""
    from .models import GraphSuggestion, SearchTerm, SuggestionCitation, SuggestionReview, SuggestionRun

    synthetic = models.Q(proceeding__is_synthetic=True)
    count = 0
    for qs in (
        SearchTerm.objects.filter(synthetic),
        SuggestionCitation.objects.filter(
            models.Q(suggestion__proceeding__is_synthetic=True)
            | models.Q(anchor__version__evidence_item__is_synthetic=True)
        ),
        SuggestionReview.objects.filter(suggestion__proceeding__is_synthetic=True),
        GraphSuggestion.objects.filter(synthetic),
        SuggestionRun.objects.filter(synthetic),
    ):
        n, _ = qs.delete()
        count += n
    return count


# ---------------------------------------------------------------- pattern hypothesis and storyline
#
# PatternHypothesis / PatternMember and the storyline mode, all in C1,
# reusing the relationship-map, timeline and key-event events (no new events):
#   PAT-1 "Repeated stop-work instructions without written reasons" (Lee's, under review, A12)
#     candidate       May 8, 2024   the site manager's oral instruction to stop (INC-1 core)
#     candidate       date unknown  the crew told a neighbour the work would restart once approval came through
#     reviewed        May 8, 2024   the signed site memo; cites EV-0093 p. 1 (the memo passage)
#     counterexample  June 2024     the contractor asked to pause (Northgate's competing version)
#     context         May 3, 2024   Northgate's email: the approval request still pending
# A hypothesis with criteria, never a finding: the storyline and pattern pages say so.

PAT1_LABEL = "Repeated stop-work instructions without written reasons"
PAT1_PROPOSITION = ("Lee proposes that Northgate's staff told the contractor to stop the balcony membrane work more "
                    "than once without giving a written reason.")
PAT1_CRITERIA = ("1. An instruction to stop or hold the work, attributed to Northgate's staff.\n"
                 "2. No written reason recorded with or soon after the instruction.\n"
                 "3. Each instance rests on its own source, not on a copy of another instance's source.")
PAT1_RATIONALE = ("Grouped for review only. Whether each instance meets the criteria is recorded per instance; "
                  "counterexamples are kept beside the instances.")
CREW_PREFIX = "The contractor's crew told a neighbour"
PAUSE_TEXT = "The contractor asked to pause the balcony membrane work."


def seed_patterns(user) -> list[str]:
    try:
        from caseorg_core.chronology.models import Event
        from caseorg_core.citations.models import Anchor
    except ImportError:
        return ["analysis patterns: chronology missing; skipped"]
    from .models import PatternHypothesis, PatternMember
    from .services.common import next_local_id

    c1 = Proceeding.objects.filter(code="C1", is_synthetic=True).first()
    if c1 is None:
        return ["analysis patterns: C1 missing; skipped"]

    def event(**lookup):
        return Event.objects.filter(is_synthetic=True, links__proceeding=c1, **lookup).first()

    stop = event(description__startswith=STOP_PREFIX)
    crew = event(description__startswith=CREW_PREFIX)
    memo = event(description=MEMO_TEXT)
    pause = event(description=PAUSE_TEXT)
    pending = event(description__startswith=PENDING_PREFIX)
    memo_anchor = Anchor.objects.filter(version__evidence_item__label="EV-0093", version__evidence_item__is_synthetic=True,
                                        description=EV0093_REGION).first()
    if not all((stop, crew, memo, pause, pending)):
        return ["analysis patterns: the relationship-map/timeline/key-event events are missing; skipped"]

    with transaction.atomic():
        pattern = PatternHypothesis.objects.filter(proceeding=c1, label=PAT1_LABEL).first()
        if pattern is None:
            existing = list(PatternHypothesis.objects.select_for_update().filter(proceeding=c1)
                            .values_list("local_id", flat=True))
            pattern = PatternHypothesis.objects.create(
                proceeding=c1, local_id=next_local_id(existing, "PAT-", proceeding=c1), label=PAT1_LABEL,
                proposition=PAT1_PROPOSITION, criteria=PAT1_CRITERIA, rationale=PAT1_RATIONALE,
                proponent=_party(c1, "plaintiff"), status=PatternHypothesis.Status.UNDER_REVIEW,
                claim=ClaimIssue.objects.filter(proceeding=c1, local_id="A12").first(), created_by=user,
            )
        R = PatternMember.Relation
        for ev, relation, explanation, anchor in (
            (stop, R.CANDIDATE, "An oral instruction to stop, attributed to the site manager; no written reason is "
                                "recorded with it. Not yet checked against criterion 3.", None),
            (crew, R.CANDIDATE, "Undated: the crew's remark suggests the work was on hold pending approval. Who "
                                "told them to hold is not recorded.", None),
            (memo, R.REVIEWED, "The signed memo says to stop 'until further notice' and gives no reason; it meets "
                               "criteria 1 and 2 on its own source.", memo_anchor),
            (pause, R.COUNTEREXAMPLE, "Northgate's version: the June pause came at the contractor's own request, "
                                      "not on an instruction, so criterion 1 is not met on that account.", None),
            (pending, R.CONTEXT, "Approval was still undecided when the instructions were given. Context only.",
             None),
        ):
            PatternMember.objects.get_or_create(
                pattern=pattern, event=ev,
                defaults={"relation": relation, "explanation": explanation, "anchor": anchor, "created_by": user},
            )
    return [f"analysis patterns: C1 {pattern.local_id} '{PAT1_LABEL}' with 2 candidate, 1 reviewed "
            f"({'with' if memo_anchor else 'WITHOUT'} the EV-0093 passage), 1 counterexample, 1 context"]
