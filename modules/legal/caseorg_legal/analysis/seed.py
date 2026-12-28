"""Synthetic legal-analysis records for the claim-element matrix.

C1 A12 (work stopped without reasons) gets a fictional, unreviewed element
checklist and three attributed propositions:

- P1 approval still pending on May 3, 2024: EV-0042 p.5 supports it (paper:
  edition 1 leaf 143, edition 2 leaf 157);
- P2 Northgate told the contractor to stop on May 8: disputed, EV-0043 p.2
  is relied on against it;
- P3 Northgate's competing account: no supporting source yet (a gap, not a
  finding that it is false).

C2 A8 gets its own P1 relying on the same EV-0042 passage with a different,
C2-specific explanation (paper: C2 tab 12 leaf 88).

The relationship map adds incidents, typed
event relations with sources and one saved view; see ``seed_relationship_map`` below.

The incident workspace and timeline add C1 INC-3 with day,
timed, month, undated, lasted and between dates, an April 4 later account, a
competing account, claim links and context for the incident finders; see
``seed_incident_timeline`` below.

The proof and argument maps (including derived reasoning)
add reasoning steps I1–I5 with grouped premises, challenges, cited sources, an
authority pinpoint on two steps and a saved proof view; see ``seed_proof`` below.

Key events, source origins and gaps (a high-degree generic event and a low-degree material
event, a duplicate native email/attachment occurrence, and an unsupported proposition with an
absent authority) add a routine site meeting linked to seven
events, the May 8 memo event with a high-priority review, the memo's standalone, attachment
and printed copies (SO1 reviewed, SO2 proposed), P7, P8, I6 and two gap tasks; see ``seed_key_events``.

The pattern storyline adds C1 PAT-1, a pattern hypothesis with criteria, two candidate instances, a reviewed
instance citing EV-0093 p. 1, a counterexample and context, over existing events; see ``seed_patterns``.

All names, events and legal elements are invented examples, not legal advice.
"""

from __future__ import annotations

from django.db import models, transaction

from caseorg_legal.arguments.models import EvidenceUse
from caseorg_core.cases.models import ClaimIssue, Proceeding

from .document_models import TransactionDecision
from .mention_models import MentionDecision
from .models import (
    FactualProposition, GraphView, Incident, InferenceChallenge, InferencePremise, InferenceStep, KeyEventReview,
    LegalElement, PremiseGroup, PropositionPosition, ReasoningSource, ReviewStatus, SourceOriginGroup,
    SourceOriginMember,
)

# Moved to modules of their own; still imported from here.
from .seed_common import (  # noqa: F401
    A12_ELEMENTS,
    D,
    R,
    _date,
    _incident,
    _link,
    _map_event,
    _party,
    _position,
    _prop,
    _relation,
    _relation_source,
    _timeline_event,
    _use,
)
from .seed_map import (  # noqa: F401
    BRIDGE_SOURCE_TEXT,
    INC_A,
    INC_B,
    INC_C,
    PENDING_PREFIX,
    STOP_PREFIX,
    VIEW_NAME,
    seed_relationship_map,
)
from .seed_incidents import (  # noqa: F401
    E1_TEXT,
    EV0044_LABEL,
    EV0044_REGION,
    INC_3,
    ev0044_anchor,
    seed_incident_timeline,
)
from .seed_reasoning import (  # noqa: F401
    C3_REASONING,
    EV0090_REASONS,
    EV0090_STANDBY,
    EV0091_CREW,
    EV0092_NOTE,
    I1_REASONING,
    I2_REASONING,
    I3_REASONING,
    I4_REASONING,
    I5_REASONING,
    PROOF_VIEW_NAME,
    SEAL_BASIS,
    _challenge,
    _group,
    _loss_element,
    _proof_doc,
    _proof_use,
    _rsource,
    _step,
    seed_proof,
)
from .seed_origins import (  # noqa: F401
    EV0093_REGION,
    EV0095_REGION,
    EV0096_REGION,
    FORWARD_ID,
    I6_REASONING,
    LOSS_TASK_RATIONALE,
    LOSS_TASK_TITLE,
    MEETING_TEXT,
    MEMO_LINES,
    MEMO_REVIEW,
    MEMO_TEXT,
    P8_TASK_TITLE,
    REPLY_ID,
    ROUTINE_EVENTS,
    SO1,
    SO2,
    _gap_task,
    _origin_email,
    _origin_group,
    _origin_region,
    _origin_sources,
    _relabel,
    seed_key_events,
)
from .seed_suggested import (  # noqa: F401
    CREW_PREFIX,
    PAT1_CRITERIA,
    PAT1_LABEL,
    PAT1_PROPOSITION,
    PAT1_RATIONALE,
    PAUSE_TEXT,
    REJECT_NOTE,
    REQUEST_TEXT,
    SITE_TERM,
    SUGGESTION_RUN,
    UNKNOWN_PROBLEM,
    UNKNOWN_REF,
    _seed_suggestion,
    remove_suggestions,
    seed_patterns,
    seed_suggestions,
)

TEMPLATE = "Demo checklist (fictional; not reviewed law)"


@transaction.atomic
def seed(user) -> list[str]:
    from caseorg_core.citations.seed import ev0042_anchor

    try:
        from caseorg_core.chronology.seed import ev0043_anchor

        ev43 = ev0043_anchor(user)
    except ImportError:
        ev43 = None
    ev42 = ev0042_anchor()
    c1 = Proceeding.objects.filter(code="C1", is_synthetic=True).first()
    c2 = Proceeding.objects.filter(code="C2", is_synthetic=True).first()
    a12 = ClaimIssue.objects.filter(proceeding=c1, local_id="A12").first() if c1 else None
    if a12 is None:
        return ["analysis: C1 A12 missing; skipped"]
    out = []

    elements = []
    for i, (label, description) in enumerate(A12_ELEMENTS):
        element, _ = LegalElement.objects.get_or_create(
            claim=a12, label=label,
            defaults={"description": description, "order": i, "template_source": TEMPLATE, "created_by": user},
        )
        elements.append(element)
    instruction, basis, loss = elements

    plaintiff, defendant = _party(c1, "plaintiff"), _party(c1, "defendant")
    stop_event = None
    try:
        from caseorg_core.chronology.models import Event

        stop_event = Event.objects.filter(is_synthetic=True, description__startswith="Northgate's site manager told").first()
    except ImportError:
        pass

    p1 = _prop(user, c1, "P1", "Northgate's approval request was still pending on May 3, 2024.",
               advanced_by=plaintiff, dispute_state=FactualProposition.DisputeState.UNDISPUTED,
               review_status=ReviewStatus.REVIEWED)
    p2 = _prop(user, c1, "P2", "Northgate's site manager told the contractor to stop work on May 8, 2024.",
               advanced_by=plaintiff, event=stop_event, dispute_state=FactualProposition.DisputeState.DISPUTED,
               original_text="On or about May 8, 2024, Northgate instructed the contractor to stop work without "
                             "giving written reasons.")
    p3 = _prop(user, c1, "P3", "The contractor paused the work itself in June 2024; Northgate gave no instruction.",
               advanced_by=defendant, dispute_state=FactualProposition.DisputeState.DISPUTED)

    _use(user, c1, p1, ev42, D.SUPPORTS, "Northgate's own email: the request was still pending, nothing decided.")
    _use(user, c1, p2, ev43, D.CONTRADICTS,
         "Northgate relies on the supervisor's signature to say the contractor controlled the site that day.")

    _position(user, p1, plaintiff, "alleges")
    _position(user, p1, defendant, "admits", "Admits the request was pending; says nothing turns on it.")
    _position(user, p2, plaintiff, "alleges")
    _position(user, p2, defendant, "denies", "Denies giving any instruction to stop.")
    _position(user, p3, defendant, "alleges")
    _position(user, p3, plaintiff, "denies")

    _link(user, a12, instruction, p2, R.NECESSARY, "Without an instruction from Northgate the claim fails at this step.")
    _link(user, a12, instruction, p3, R.CHALLENGES, "Northgate's competing account of why work stopped.")
    _link(user, a12, basis, p1, R.SUPPORTS, "Nothing had been decided five days before the stop.")
    out.append("analysis: C1 A12 three elements, P1–P3 with positions and sources")

    try:
        from caseorg_legal.authorities.models import PinpointUse
        from caseorg_legal.authorities.seed import pinpoint

        halvorsen = pinpoint("2021 BCSC 9901", "14")
        if halvorsen is not None:
            PinpointUse.objects.get_or_create(
                proceeding=c1, pinpoint=halvorsen, element=basis,
                defaults={"claim": a12, "role": PinpointUse.Role.SUPPORTING, "created_by": user,
                          "note": "Silence on a pending request is not a decision (fictional authority)."},
            )
    except ImportError:
        pass

    a8 = ClaimIssue.objects.filter(proceeding=c2, local_id="A8").first() if c2 else None
    ev42_c2 = ev0042_anchor("C2")
    if a8 is not None and ev42_c2 is not None:
        c2p1 = _prop(user, c2, "P1", "Not every approval had been issued by May 2024.",
                     advanced_by=_party(c2, "plaintiff"))
        _use(user, c2, c2p1, ev42_c2, D.SUPPORTS,
             "C2 reading: one request was still pending on May 3, 2024, so the 'all approvals issued' plea is wrong.")
        _link(user, a8, None, c2p1, R.CHALLENGES, "Answers the assertion that every approval had been issued.")
        out.append("analysis: C2 A8 P1 using C2's EV-0042 passage with its own explanation")
    out += seed_relationship_map(user)
    out += seed_incident_timeline(user)
    out += seed_proof(user)
    out += seed_key_events(user)
    out += seed_suggestions(user)
    out += seed_patterns(user)
    return out


@transaction.atomic
def remove_synthetic() -> int:
    from caseorg_core.ai.models import Proposal
    from caseorg_core.chronology.models import RelationSource
    from caseorg_legal.authorities.models import PinpointUse

    from .models import LinkBasis

    synthetic = models.Q(proceeding__is_synthetic=True)
    # Real-case decisions must still protect synthetic anchors and block the purge.
    bases = LinkBasis.objects.filter(synthetic)
    proposal_ids = list(bases.values_list("proposal_id", flat=True))
    count = bases.delete()[0]
    count += Proposal.objects.filter(pk__in=proposal_ids).delete()[0]
    count += sum(model.objects.filter(synthetic).delete()[0] for model in (MentionDecision, TransactionDecision))
    # Suggestions, citations (PROTECT on anchors), reviews, search terms and runs first (remove_suggestions).
    # Then the key-event and origin rows: key-event reviews (PROTECT on the proceeding), origin groups and their
    # members (PROTECT on evidence items) and analysis gap tasks. The EV-0093..EV-0097 items,
    # their emails, anchors and uses go with correspondence, documents, citations and the uses
    # below; their events and relations with chronology.seed.remove_synthetic.
    count += remove_suggestions()
    # Patterns (members cascade; a member's cited anchor is PROTECT), then members of any pattern that
    # point at synthetic evidence.
    from .models import GraphSnapshot, PatternHypothesis, PatternMember

    n, _ = GraphSnapshot.objects.filter(synthetic).delete()
    count += n
    n, _ = PatternMember.objects.filter(anchor__version__evidence_item__is_synthetic=True).delete()
    count += n
    n, _ = PatternHypothesis.objects.filter(synthetic).delete()
    count += n
    n, _ = KeyEventReview.objects.filter(synthetic | models.Q(event__is_synthetic=True)).delete()
    count += n
    n, _ = SourceOriginMember.objects.filter(
        models.Q(group__proceeding__is_synthetic=True) | models.Q(evidence_item__is_synthetic=True)
    ).delete()
    count += n
    n, _ = SourceOriginGroup.objects.filter(synthetic).delete()
    count += n
    try:
        from caseorg_core.tasks.models import Task

        n, _ = Task.objects.filter(synthetic).exclude(gap_key="").delete()
        count += n
    except ImportError:
        pass
    # Proof-map rows next: they point at propositions, uses, anchors and elements with PROTECT.
    # Pinpoint uses on steps, then cited sources, challenges (they may name a step, use or
    # proposition as challenger), premises (a chained premise PROTECTs the step it names),
    # premise groups and the steps themselves. The C1 sealing Restriction on EV-0092 is
    # removed by review.seed.remove_synthetic (it runs before this one); the EV-0090/91/92
    # items, their anchors and uses go with documents, citations and the uses below.
    synthetic_reasoning = models.Q(inference__proceeding__is_synthetic=True) | models.Q(
        challenge__proceeding__is_synthetic=True
    )
    n, _ = PinpointUse.objects.filter(inference__proceeding__is_synthetic=True).delete()
    count += n
    n, _ = ReasoningSource.objects.filter(
        synthetic_reasoning
        | models.Q(evidence_use__proceeding__is_synthetic=True)
        | models.Q(evidence_use__evidence_item__is_synthetic=True)
        | models.Q(anchor__version__evidence_item__is_synthetic=True)
    ).delete()
    count += n
    n, _ = InferenceChallenge.objects.filter(synthetic).delete()
    count += n
    n, _ = InferencePremise.objects.filter(group__inference__proceeding__is_synthetic=True).delete()
    count += n
    n, _ = PremiseGroup.objects.filter(inference__proceeding__is_synthetic=True).delete()
    count += n
    n, _ = InferenceStep.objects.filter(synthetic).delete()
    count += n
    # The incident workspace adds no new row types: INC-3 and its memberships go with the incidents below; its
    # events, accounts, roles and claim links with chronology.seed.remove_synthetic (synthetic
    # events cascade); the EV-0044 anchor, grants and item with citations, review and documents.
    # Then the relationship-map rows. Saved views and incidents belong to one proceeding; memberships and
    # layout positions cascade. Relation sources that cite synthetic evidence uses go before
    # the uses (PROTECT); the relations and the synthetic events themselves are removed by
    # chronology.seed.remove_synthetic, which runs after this one.
    n, _ = GraphView.objects.filter(synthetic).delete()
    count += n
    n, _ = Incident.objects.filter(synthetic).delete()
    count += n
    n, _ = RelationSource.objects.filter(
        models.Q(evidence_use__proceeding__is_synthetic=True)
        | models.Q(evidence_use__evidence_item__is_synthetic=True)
    ).delete()
    count += n
    uses = EvidenceUse.objects.filter(proposition__isnull=False).filter(
        synthetic | models.Q(evidence_item__is_synthetic=True)
    )
    n, _ = uses.delete()
    count += n
    n, _ = PropositionPosition.objects.filter(proposition__proceeding__is_synthetic=True).delete()
    count += n
    n, _ = FactualProposition.objects.filter(synthetic).delete()
    count += n
    n, _ = LegalElement.objects.filter(claim__proceeding__is_synthetic=True).delete()
    return count + n
