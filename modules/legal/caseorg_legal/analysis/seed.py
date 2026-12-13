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
from caseorg_core.cases.models import ClaimIssue, Proceeding, ProceedingParty
from caseorg_core.documents import scope

from .document_models import TransactionDecision
from .mention_models import MentionDecision
from .models import (
    ElementProposition,
    FactualProposition,
    GraphLayoutPosition,
    GraphView,
    Incident,
    IncidentEvent,
    InferenceChallenge,
    InferencePremise,
    InferenceStep,
    KeyEventReview,
    LegalElement,
    PremiseGroup,
    PropositionPosition,
    ReasoningSource,
    ReviewStatus,
    SourceOriginGroup,
    SourceOriginMember,
)

TEMPLATE = "Demo checklist (fictional; not reviewed law)"
D = EvidenceUse.Direction
R = ElementProposition.Role

A12_ELEMENTS = [
    ("Northgate gave an instruction to stop work", "Who gave the instruction, when, and to whom."),
    ("The instruction had no decided basis", "Whether any approval decision or written reason existed on May 8, 2024."),
    ("Loss resulted from the stoppage", "Causation and the losses claimed; kept separate from the amount."),
]


def _party(proceeding: Proceeding, role: str) -> ProceedingParty | None:
    return proceeding.parties.filter(role=role).first()


def _use(user, proceeding, proposition, anchor, direction, explanation) -> EvidenceUse | None:
    if anchor is None:
        return None
    version = anchor.version
    acquisition = (
        scope.visible_acquisitions(proceeding)
        .filter(evidence_item=version.evidence_item, blob_id=version.blob_id)
        .order_by("created_at", "id")
        .first()
    )
    if acquisition is None:
        return None
    use, _ = EvidenceUse.objects.get_or_create(
        proposition=proposition, anchor=anchor,
        defaults={
            "proceeding": proceeding, "evidence_item": version.evidence_item, "acquisition": acquisition,
            "direction": direction, "explanation": explanation, "author": user,
            "review_status": EvidenceUse.ReviewStatus.REVIEWED,
        },
    )
    return use


def _prop(user, proceeding, local_id, text, **fields) -> FactualProposition:
    prop, _ = FactualProposition.objects.get_or_create(
        proceeding=proceeding, local_id=local_id, defaults={"text": text, "created_by": user, **fields}
    )
    return prop


def _position(user, prop, party, stance, summary=""):
    if party is None:
        return
    if not prop.positions.filter(party=party).exists():
        PropositionPosition.objects.create(proposition=prop, party=party, stance=stance, summary=summary,
                                           created_by=user)


def _link(user, claim, element, prop, role, reasoning=""):
    ElementProposition.objects.get_or_create(
        claim=claim, element=element, proposition=prop,
        defaults={"role": role, "reasoning": reasoning, "created_by": user},
    )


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
    if a8 is not None:
        c2p1 = _prop(user, c2, "P1", "Not every approval had been issued by May 2024.",
                     advanced_by=_party(c2, "plaintiff"))
        _use(user, c2, c2p1, ev42, D.SUPPORTS,
             "C2 reading: one request was still pending on May 3, 2024, so the 'all approvals issued' plea is wrong.")
        _link(user, a8, None, c2p1, R.CHALLENGES, "Answers the assertion that every approval had been issued.")
        out.append("analysis: C2 A8 P1 using the same EV-0042 passage with its own explanation")
    out += seed_relationship_map(user)
    out += seed_incident_timeline(user)
    out += seed_proof(user)
    out += seed_key_events(user)
    out += seed_suggestions(user)
    out += seed_patterns(user)
    return out


@transaction.atomic
def remove_synthetic() -> int:
    from caseorg_legal.authorities.models import PinpointUse
    from caseorg_core.chronology.models import RelationSource

    synthetic = models.Q(proceeding__is_synthetic=True)
    # Real-case decisions must still protect synthetic anchors and block the purge.
    count = sum(model.objects.filter(synthetic).delete()[0] for model in (MentionDecision, TransactionDecision))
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


# ---------------------------------------------------------------- relationship map
#
# Incidents (each owned by one proceeding):
#   INC-A = C1 INC-1  "Balcony membrane work stopped, May 2024"
#           stop-work event (core), approval-pending event (contributing),
#           materials-left-uncovered event (aftermath)
#   INC-B = C2 INC-1  "Northgate's notice about the renovation, May to July 2024"
#           Northgate's notice (core), Lee forwards the May 3 email (contributing),
#           consultant-referral report (context)
#   INC-C = C1 INC-2  "Water staining reported in the unit below, June 2024"
#           staining report (core), restoration visit (aftermath)
#
# Shared-source path (eligible with C1 + compare C2, union mode):
#   incident:INC-A <- approval-pending event (C1+C2) <- anchor EV-0042 p.5 -> forwarded-email event (C2) -> incident:INC-B
#   Both DESCRIBES edges are EventAccounts citing the same EV-0042 p.5 anchor, which is
#   permitted in C1, C2 and C3.
#
# RESTRICTED BRIDGE: the only link between INC-C and INC-B is the
#   EV-0901 p.1 region anchor (council minutes, permitted in C3 only), cited by two
#   EventAccounts: on the staining report (C1, INC-C) and on the consultant-referral
#   report (C2, INC-B), both with source_text BRIDGE_SOURCE_TEXT. Neither account is
#   visible in C1 or C2, so no INC-C -> INC-B path is eligible from C1 with compare C2.
#   INC-C and INC-B events deliberately have no party roles, claim links or relations to
#   other incidents' events, so no other route of four hops or fewer exists.
#
# Event relations (all "this case only" = C1), besides the two chronology relations:
#   CAUSES          stop -> materials uncovered; proponent Lee; supported by EV-0043 p.2
#   CONTRIBUTED_TO  approval pending -> stop; proponent Lee; disputed; EV-0042 p.5 supports,
#                   the C1 P2 evidence use (EV-0043 p.2) challenges
#   ALTERNATIVE_EXPLANATION  contractor asked to pause -> stop; proponent Northgate; disputed
#   PRECEDES        staining report -> restoration visit (timeline only)
#
# Saved view: "INC-A and INC-B" for the seeding user in C1, with two pinned positions.

INC_A = ("INC-1", "Balcony membrane work stopped, May 2024",
         "Events around the stop-work instruction on the balcony membrane. Grouped for review; "
         "what caused the stoppage is disputed.")
INC_B = ("INC-1", "Northgate's notice about the renovation, May to July 2024",
         "Events leading to and following Northgate's notice that renovation work had started. "
         "Grouped for review only.")
INC_C = ("INC-2", "Water staining reported in the unit below, June 2024",
         "Report of water staining below the balcony and the visit that followed. Grouped for review only.")
VIEW_NAME = "INC-A and INC-B"
BRIDGE_SOURCE_TEXT = "Council minutes, item 4 (EV-0901 p. 1)"

STOP_PREFIX = "Northgate's site manager told"
PENDING_PREFIX = "Northgate's email confirms the approval request is still pending"


def _map_event(user, proceedings, description, *, kind, precision, start=None):
    from caseorg_core.chronology.models import EventLink
    from caseorg_core.chronology.seed import _event

    event, _ = _event(description, user, kind=kind, precision=precision, start=start)
    for p in proceedings:
        EventLink.objects.get_or_create(event=event, proceeding=p)
    return event


def _incident(user, proceeding, spec, members):
    local_id, label, summary = spec
    incident, _ = Incident.objects.get_or_create(
        proceeding=proceeding, local_id=local_id, defaults={"label": label, "summary": summary, "created_by": user},
    )
    for event, role, note in members:
        if event is not None:
            IncidentEvent.objects.get_or_create(incident=incident, event=event, defaults={"role": role, "note": note})
    return incident


def _relation(user, proceeding, from_event, to_event, kind, explanation, proponent=None, **fields):
    from caseorg_core.chronology.models import EventRelation

    if from_event is None or to_event is None:
        return None
    rel = EventRelation.objects.filter(
        from_event=from_event, to_event=to_event, kind=kind, proponent=proponent, proceeding=proceeding
    ).first()
    if rel is None:
        rel = EventRelation.objects.create(
            from_event=from_event, to_event=to_event, kind=kind, explanation=explanation, proponent=proponent,
            proceeding=proceeding, created_by=user, **fields,
        )
    return rel


def _relation_source(user, rel, direction, explanation, *, anchor=None, use=None):
    from caseorg_core.chronology.models import RelationSource

    if rel is None or (anchor is None and use is None):
        return None
    src, _ = RelationSource.objects.get_or_create(
        relation=rel, anchor=anchor, evidence_use=use, direction=direction,
        defaults={"explanation": explanation, "created_by": user},
    )
    return src


def seed_relationship_map(user) -> list[str]:
    try:
        from caseorg_core.chronology.models import Event, EventAccount, EventRelation, Precision, RelationSource
        from caseorg_core.chronology.seed import EV0901_REGION, _account, ev0043_anchor
        from caseorg_core.citations.models import Anchor
        from caseorg_core.citations.seed import ev0042_anchor
    except ImportError:
        return ["analysis map: chronology missing; skipped"]

    procs = {p.code: p for p in Proceeding.objects.filter(code__in=["C1", "C2", "C3"], is_synthetic=True)}
    if not {"C1", "C2"} <= procs.keys():
        return ["analysis map: C1/C2 missing; skipped"]
    c1, c2 = procs["C1"], procs["C2"]
    from caseorg_core.cases.models import Party

    lee = Party.objects.filter(name="Jordan Lee").first()
    northgate = Party.objects.filter(name="Northgate Property Holdings Ltd.").first()
    ev42 = ev0042_anchor()
    ev43 = ev0043_anchor()
    ev901 = Anchor.objects.filter(
        version__evidence_item__label="EV-0901", kind=Anchor.Kind.REGION, description=EV0901_REGION
    ).first()
    stop = Event.objects.filter(is_synthetic=True, description__startswith=STOP_PREFIX).first()
    pending = Event.objects.filter(is_synthetic=True, description__startswith=PENDING_PREFIX).first()
    K, P = Event.Kind, Precision
    AR = EventAccount.Relation
    role = IncidentEvent.Role
    out = []

    # ---- INC-A (C1): reuses the chronology stop-work and approval-pending events.
    uncovered = _map_event(user, [c1], "Membrane materials were left uncovered on the balcony after work stopped.",
                          kind=K.CONTEXT, precision=P.DAY, start=_date(2024, 5, 9))
    pause = _map_event(user, [c1], "The contractor asked to pause the balcony membrane work.",
                      kind=K.CONTEXT, precision=P.MONTH, start=_date(2024, 6, 1))
    _account(pause, user, relation=AR.COMPETING, party=northgate, source_text="Northgate's letter to the contractor",
             wording="Work paused in June 2024 at the contractor's own request.", recorded_on=_date(2024, 9, 2))
    inc_a = _incident(user, c1, INC_A, [
        (stop, role.CORE, ""),
        (pending, role.CONTRIBUTING, "Approval was still undecided when the instruction was given."),
        (uncovered, role.AFTERMATH, ""),
    ])

    # ---- INC-B (C2).
    notice = _map_event(user, [c2], "Northgate sent Lee a notice alleging that renovation work had started "
                                   "without approval.", kind=K.CORE, precision=P.DAY, start=_date(2024, 6, 3))
    forwarded = _map_event(user, [c2], "Lee forwarded Northgate's May 3 email to the contractor and asked it to "
                                      "hold the membrane work.", kind=K.CONTEXT, precision=P.DAY,
                          start=_date(2024, 5, 6))
    if ev42:
        # Same EV-0042 p.5 anchor as the approval-pending event's account: the shared source.
        _account(forwarded, user, relation=AR.CORROBORATING, party=lee,
                 source_text="Forwarded email of May 3, 2024 (EV-0042 p. 5)",
                 wording="Forwarded text: 'The approval request is still pending.'", recorded_on=_date(2024, 5, 6),
                 anchor=ev42)
    referral = _map_event(user, [c2], "Northgate was told that the balcony membrane complaint had gone to "
                                     "Harbourview's envelope consultant.", kind=K.CONTEXT, precision=P.MONTH,
                         start=_date(2024, 7, 1))
    inc_b = _incident(user, c2, INC_B, [
        (notice, role.CORE, ""),
        (forwarded, role.CONTRIBUTING, ""),
        (referral, role.CONTEXT, ""),
    ])

    # ---- INC-C (C1). Isolated except for the restricted bridge.
    staining = _map_event(user, [c1], "The owner of the unit below reported water staining on the ceiling under "
                                     "the balcony.", kind=K.CORE, precision=P.DAY, start=_date(2024, 6, 12))
    restoration = _map_event(user, [c1], "A restoration contractor attended the unit below to dry the ceiling.",
                            kind=K.CONTEXT, precision=P.DAY, start=_date(2024, 6, 20))
    inc_c = _incident(user, c1, INC_C, [
        (staining, role.CORE, ""),
        (restoration, role.AFTERMATH, ""),
    ])
    if ev901:
        # THE RESTRICTED BRIDGE: EV-0901 is permitted in C3 only.
        for event in (staining, referral):
            _account(event, user, relation=AR.CORROBORATING, source_text=BRIDGE_SOURCE_TEXT,
                     wording="The council discussed the balcony membrane complaint and referred it to the "
                             "envelope consultant.", anchor=ev901)
    out.append(f"analysis map: incidents C1 {inc_a.local_id}, C2 {inc_b.local_id}, C1 {inc_c.local_id}")

    # ---- Event relations (relationship-map fields).
    RK, RD, RS = EventRelation.Kind, EventRelation.DisputeState, RelationSource.Direction
    causes = _relation(user, c1, stop, uncovered, RK.CAUSES,
                       "Lee says the materials were left exposed because the work was stopped.", proponent=lee)
    _relation_source(user, causes, RS.SUPPORTS, "Materials were signed for on site the day work stopped.",
                     anchor=ev43)
    contributed = _relation(user, c1, pending, stop, RK.CONTRIBUTED_TO,
                            "Lee says the instruction was given because approval had not been decided.",
                            proponent=lee, dispute_state=RD.DISPUTED)
    _relation_source(user, contributed, RS.SUPPORTS, "Northgate's own email: the request was still pending.",
                     anchor=ev42)
    p2_use = EvidenceUse.objects.filter(proceeding=c1, proposition__local_id="P2", anchor=ev43).first() if ev43 else None
    _relation_source(user, contributed, RS.CHALLENGES,
                     "Northgate relies on the supervisor's signature to say the contractor controlled the site.",
                     use=p2_use)
    _relation(user, c1, pause, stop, RK.ALTERNATIVE_EXPLANATION,
              "Northgate says the work paused at the contractor's request, not on any instruction.",
              proponent=northgate, dispute_state=RD.DISPUTED)
    _relation(user, c1, staining, restoration, RK.PRECEDES, "The visit followed the report (order in time only).")
    out.append("analysis map: causes, contributed-to (disputed), alternative explanation and precedes relations")

    # ---- Saved view for the seeding user.
    view, _ = GraphView.objects.get_or_create(owner=user, proceeding=c1, name=VIEW_NAME)
    view.config = {"roots": [f"incident:{inc_a.id}", f"incident:{inc_b.id}"], "compare": ["C2"],
                   "mode": "union", "depth": 2}
    view.save(update_fields=["config"])
    for node_id, x, y in ((f"incident:{inc_a.id}", -240.0, 0.0), (f"incident:{inc_b.id}", 240.0, 0.0)):
        GraphLayoutPosition.objects.get_or_create(view=view, node_id=node_id, defaults={"x": x, "y": y})
    out.append(f"analysis map: saved view '{VIEW_NAME}' (id {view.id}) with two pinned positions")
    return out


def _date(y, m, d):
    from datetime import date

    return date(y, m, d)


# ---------------------------------------------------------------- incident workspace and timeline
#
# Events E1–E5 for the timeline and incident workspace, all in C1:
#   E1  March 12, 2024, 14:05 America/Vancouver ("the afternoon of 12 March"): the envelope
#       consultant inspected the balcony membrane. INC-3 core; C1 A4 core.
#       Accounts: the consultant's April 4, 2024 email (EV-0044 p. 1, C1 only), relation
#       corroborating, recorded_on April 4 (E3: a later statement describing E1, not an event);
#       Northgate's competing account dating it "late March 2024" (month precision, C1 only).
#   E2  March 18, 2024: the consultant's written report reached Lee. A distinct event. INC-3 aftermath.
#   E4  March 2024 (month): maintenance log records ponding on the membrane. INC-3 contributing;
#       C1 A4 earlier context.
#   E5  date unknown: a neighbour noticed the seams lifting. INC-3 context; C1 A4 later context.
#   Between March 1 and March 9, 2024 (an uncertainty bound): Lee submitted the approval request.
#       INC-3 contributing. Not an INC-A member; Lee and Northgate took part, as in the INC-A
#       stop-work event, so it is INC-A's "Find earlier" hit.
#   March 11–15, 2024, lasted (an occurrence interval): scaffolding stood on the balcony. INC-3 context.
#   March 26, 2024: Northgate's maintenance contractor inspected the membrane. INC-3 competing.
#   May 31, 2024: the supplier invoiced for the materials signed for on May 8. Cites EV-0043 p. 2
#       like the INC-A stop-work and approval-pending accounts; no incident: INC-A's "Find later" hit.
#
# None of these cite EV-0042 or EV-0901 and none joins INC-A, INC-B or INC-C, so the relationship-map path
# fixtures (one INC-A -> INC-B path; no INC-C -> INC-B path) are unchanged.

INC_3 = ("INC-3", "Balcony membrane inspection, March 2024",
         "The consultant's March inspection of the balcony membrane, what came before it and the later accounts "
         "of it. Grouped for review only; when the inspection took place is disputed.")
EV0044_LABEL = "EV-0044"
EV0044_REGION = "First paragraph: consultant says the membrane was inspected on the afternoon of 12 March"
E1_TEXT = "The building envelope consultant inspected the balcony membrane at Lee's unit."


def _timeline_event(user, c1, description, *, kind, precision, start=None, end=None, **dates):
    """Get or create a synthetic C1 event; date details (range_meaning, time, timezone, date_text) included."""
    from caseorg_core.chronology.models import Event, EventLink

    event = Event.objects.filter(is_synthetic=True, description=description).first()
    if event is None:
        event = Event.objects.create(description=description, kind=kind, precision=precision, date_start=start,
                                     date_end=end, is_synthetic=True, created_by=user, **dates)
    EventLink.objects.get_or_create(event=event, proceeding=c1)
    return event


def ev0044_anchor(user, c1):
    """A synthetic C1-only email of April 4, 2024 and a region anchor on its first page."""
    from caseorg_core.citations import services as citations
    from caseorg_core.citations.models import Anchor
    from caseorg_core.documents import fixtures
    from caseorg_core.documents.intake import ImportMeta, import_file
    from caseorg_core.documents.models import Acquisition, EvidenceItem

    item = EvidenceItem.objects.filter(label=EV0044_LABEL, is_synthetic=True).first()
    if item is None:
        data = fixtures.text_pdf([[
            "Balcony membrane inspection (synthetic)",
            "From: Envelope Consultant <consultant@harbour-envelope.example.invalid>",
            "To: Jordan Lee <jordan.lee@example.invalid>",
            "Date: Thu, 04 Apr 2024 11:20:00 -0700",
            "",
            "I inspected the balcony membrane on the afternoon of 12 March.",
            "The seams near the drain were lifting. My written report followed on 18 March.",
        ]], title="Balcony membrane inspection")
        import io

        result = import_file(
            user=user, stream=io.BytesIO(data), filename="consultant email 2024-04-04.pdf", proceeding=c1,
            request_id="seed-ev0044-c1", label=EV0044_LABEL, synthetic=True,
            meta=ImportMeta(title="Consultant's email about the membrane inspection, April 4, 2024",
                            method=Acquisition.Method.OWN_RECORDS, received_from="Jordan Lee's own mailbox"),
        )
        item = result.acquisition.evidence_item
    version = item.versions.order_by("number").first()
    anchor = Anchor.objects.filter(version=version, kind=Anchor.Kind.REGION, description=EV0044_REGION).first()
    if anchor is None:
        try:
            anchor = citations.create_region_anchor(version=version, page=1, rect=[0.08, 0.3, 0.92, 0.42],
                                                    description=EV0044_REGION, user=user)
        except citations.AnchorError:
            return None
    return anchor


def seed_incident_timeline(user) -> list[str]:
    try:
        from datetime import time

        from caseorg_core.chronology.models import ClaimEvent, Event, EventAccount, EventRole, Precision, RangeMeaning
        from caseorg_core.chronology.seed import _account, ev0043_anchor
        from caseorg_core.cases.models import Party
    except ImportError:
        return ["analysis incident timeline: chronology missing; skipped"]

    c1 = Proceeding.objects.filter(code="C1", is_synthetic=True).first()
    if c1 is None:
        return ["analysis incident timeline: C1 missing; skipped"]
    lee = Party.objects.filter(name="Jordan Lee").first()
    northgate = Party.objects.filter(name="Northgate Property Holdings Ltd.").first()
    harbourview = Party.objects.filter(name="Harbourview Owners' Association").first()
    morgan = Party.objects.filter(name="Casey Morgan").first()
    K, P, AR = Event.Kind, Precision, EventAccount.Relation
    role, ER, CR = IncidentEvent.Role, EventRole.Role, ClaimEvent.Role
    out = []

    def roles(event, *pairs):
        for party, r in pairs:
            if party is not None:
                EventRole.objects.get_or_create(event=event, party=party, role=r)

    # E1: day precision with a recorded time, zone and the source's own words.
    e1 = _timeline_event(user, c1, E1_TEXT, kind=K.CORE, precision=P.DAY, start=_date(2024, 3, 12),
                   time=time(14, 5), timezone="America/Vancouver", date_text="the afternoon of 12 March")
    roles(e1, (harbourview, ER.ACTOR), (lee, ER.WITNESS))
    # Where the recorded time comes from (the April 4 email only says "the afternoon").
    _account(e1, user, relation=AR.ORIGINAL, party=lee, source_text="Building visitor log, March 12, 2024",
             wording="Envelope consultant signed in 14:05.", time=time(14, 5), timezone="America/Vancouver",
             recorded_on=_date(2024, 3, 12), proceeding=c1)
    ev44 = ev0044_anchor(user, c1)
    if ev44:
        # E3: the April 4 later statement describing E1 (an account, not a separate event).
        _account(e1, user, relation=AR.CORROBORATING, source_text="Consultant's email of April 4, 2024 (EV-0044 p. 1)",
                 wording="I inspected the balcony membrane on the afternoon of 12 March.",
                 date_text="the afternoon of 12 March", recorded_on=_date(2024, 4, 4), anchor=ev44)
    # The other side's competing version, with a different (month-precise) date.
    _account(e1, user, relation=AR.COMPETING, party=northgate, source_text="Northgate's response to the repair demand",
             wording="The consultant's inspection took place in late March 2024, after Northgate's own inspection.",
             precision=P.MONTH, date_start=_date(2024, 3, 1), date_end=None, date_text="late March 2024",
             recorded_on=_date(2024, 10, 15), proceeding=c1)

    e2 = _timeline_event(user, c1, "The consultant's written report on the membrane inspection reached Lee.",
                   kind=K.CONTEXT, precision=P.DAY, start=_date(2024, 3, 18))
    roles(e2, (lee, ER.RECIPIENT))
    e4 = _timeline_event(user, c1, "Harbourview's maintenance log records water ponding on the balcony membrane.",
                   kind=K.CONTEXT, precision=P.MONTH, start=_date(2024, 3, 1), date_text="March 2024")
    roles(e4, (harbourview, ER.AUTHOR))
    e5 = _timeline_event(user, c1, "A neighbour noticed the membrane seams lifting near the balcony drain.",
                   kind=K.CONTEXT, precision=P.UNKNOWN)
    roles(e5, (morgan, ER.WITNESS))
    _account(e5, user, relation=AR.ORIGINAL, party=lee, source_text="Lee's undated note of a neighbour's remark",
             wording="Neighbour says the seams by the drain have been lifting 'for a while'.",
             precision=P.UNKNOWN, date_start=None, date_end=None, proceeding=c1)
    request = _timeline_event(user, c1, "Lee submitted the balcony membrane approval request to Northgate.",
                        kind=K.CONTEXT, precision=P.DAY, start=_date(2024, 3, 1), end=_date(2024, 3, 9),
                        range_meaning=RangeMeaning.BETWEEN, date_text="in the first week or so of March")
    roles(request, (lee, ER.AUTHOR), (northgate, ER.RECIPIENT))
    scaffold = _timeline_event(user, c1, "Scaffolding stood on the balcony for the membrane inspection.",
                         kind=K.CONTEXT, precision=P.DAY, start=_date(2024, 3, 11), end=_date(2024, 3, 15),
                         range_meaning=RangeMeaning.LASTED)
    rival = _timeline_event(user, c1, "Northgate's maintenance contractor inspected the balcony membrane.",
                      kind=K.CONTEXT, precision=P.DAY, start=_date(2024, 3, 26))
    roles(rival, (northgate, ER.ACTOR))
    _account(rival, user, relation=AR.ORIGINAL, party=northgate, source_text="Northgate's response to the repair demand",
             wording="Our contractor inspected the membrane on March 26, 2024 and recorded no defect.",
             recorded_on=_date(2024, 10, 15), proceeding=c1)

    inc_3 = _incident(user, c1, INC_3, [
        (e1, role.CORE, ""),
        (request, role.CONTRIBUTING, "The request was pending when the inspection took place."),
        (e4, role.CONTRIBUTING, "Month only: the log gives no day."),
        (scaffold, role.CONTEXT, ""),
        (e2, role.AFTERMATH, ""),
        (rival, role.COMPETING, "Northgate's version: its own inspection, with no defect recorded."),
        (e5, role.CONTEXT, "Undated: kept as context, never given a day."),
    ])
    out.append(f"analysis incident timeline: C1 {inc_3.local_id} (incident {inc_3.id}) with day+time, month, undated, "
               "lasted and between dates")

    a4 = ClaimIssue.objects.filter(proceeding=c1, local_id="A4").first()
    if a4 is not None:
        for event, r in ((e1, CR.CORE), (e4, CR.EARLIER_CONTEXT), (e5, CR.LATER_CONTEXT)):
            ClaimEvent.objects.get_or_create(claim=a4, event=event, defaults={"role": r})
        out.append("analysis incident timeline: C1 A4 claim links (core E1, earlier E4, later E5)")

    # INC-A "Find later": a non-member event after May 8 citing the same EV-0043 p. 2 passage.
    ev43 = ev0043_anchor()
    invoice = _timeline_event(user, c1, "Harbour Supply Co. invoiced the contractor for the membrane materials "
                                  "signed for on May 8.", kind=K.CONTEXT, precision=P.DAY, start=_date(2024, 5, 31))
    if ev43:
        _account(invoice, user, relation=AR.ORIGINAL, source_text="Delivery receipt (EV-0043 p. 2), invoice reference",
                 wording="Invoice for order 5521: materials received in good order on May 8, 2024.",
                 recorded_on=_date(2024, 5, 31), anchor=ev43)
    out.append(f"analysis incident timeline: E1 {'with' if ev44 else 'WITHOUT'} the April 4 EV-0044 account; "
               "INC-A finder context (approval request, supplier invoice)")
    return out


# ---------------------------------------------------------------- proof and argument maps
#
# Proof and argument maps, all around C1 A12. Reuses the claim-element matrix
# elements, P1–P3 and their evidence uses, and arguments.seed's two A12 arguments
# ("ours": Lee; "opposing": Northgate, "The contractor paused the work itself in June 2024").
#
# New C1 sources (synthetic PDFs, region anchors):
#   EV-0090 p. 1  Northgate's reply of June 14, 2024: "We do not propose to give reasons at this stage."
#   EV-0090 p. 2  the contractor's standby invoice, standby from May 9, 2024
#   EV-0091 p. 4  the contractor's crew schedule: crew B reassigned to another job May 8 – June 3, 2024
#                 (a contrary source supporting a candidate alternative cause)
#   EV-0092 p. 1  Lee's note of the May 8 call; SEALED in C1 by a review.Restriction (so hidden in C1)
# New C1 propositions: P4 (no written reason given), P5 (no decision made by May 8),
#   P6 (standby costs from May 9), each with its own evidence use.
#
# Reasoning steps (C1, Lee's, in the "ours" A12 argument, all proposed):
#   I1  basis element  <- group A joint {P1, P2}; cites P1's EV-0042 p. 5 use (supports);
#                         Halvorsen ¶14 supporting
#   I2  basis element  <- group A alternative {P4, P5}, group B context {A12's EV-0042 claim use};
#                         cites P4's EV-0090 p. 1 use; Halvorsen ¶14 distinguishing
#   I3  claim A12      <- group A joint {I1, P6} (a chain: I1 is a premise)
#   I4  instruction    <- group A joint {P2}; cites the EV-0092 use, sealed in C1 -> hidden in C1
#   I5  claim A12      <- group A joint {I4, P6} -> hidden in C1 because it relies on I4
# Challenges (all Northgate's, proposed):
#   contrary premise on I1's P2 premise, by P2's EV-0043 p. 2 use; cites A12's EV-0043 claim use
#   competing cause on I2, by the opposing argument; cites EV-0091 p. 4
#   contrary premise on I2's P4 premise (one of two alternatives), no challenger, no source
# C3 (restricted material in its own case): C3 P1 with a use of EV-0901 p. 1 (C3 only) and
#   C3 I1 -> C3 A19 citing it. C1's proof map never shows it (another proceeding).
# Saved proof view "A12 proof" for the seeding user in C1 with three pinned positions.
#
# A cycle is deliberately NOT seeded (it would flag I1 and I3 permanently); the acceptance
# steps create one with the form and remove it again.

PROOF_VIEW_NAME = "A12 proof"
EV0090_REASONS = "Northgate's reply of June 14, 2024: 'We do not propose to give reasons at this stage.'"
EV0090_STANDBY = "Contractor's standby invoice: crew on standby from May 9, 2024 while the work was stopped"
EV0091_CREW = "Crew schedule: crew B reassigned to the Westshore job, May 8 to June 3, 2024"
EV0092_NOTE = "Lee's note of the call: the site manager said to stop because the request had not been decided"
SEAL_BASIS = "Synthetic example: fictional sealing order in C1. Hidden from C1 case work; visible only in review."

I1_REASONING = ("Approval was still pending on May 3, 2024 (P1) and Northgate's site manager told the contractor "
                "to stop on May 8 (P2). Taken together, the instruction was given before any decision existed.")
I2_REASONING = ("A separate line: either Northgate's refusal to give any written reason (P4) or the absence of any "
                "decision by May 8 (P5) is on its own enough, in Lee's submission, to say the instruction had no "
                "decided basis.")
I3_REASONING = ("If the instruction had no decided basis (I1) and the stoppage left Lee with standby costs (P6), "
                "Lee says the A12 allegation follows.")
I4_REASONING = "Lee's note of the call records the site manager's own words, so the instruction came from Northgate."
I5_REASONING = "With the instruction attributed to Northgate (I4) and the standby costs (P6), Lee says A12 follows."
C3_REASONING = ("The council's referral of the complaint to the envelope consultant (P1) is relied on for the "
                "repair allegation.")


def _proof_doc(user, proceeding, *, label, pages, filename, title, method, received_from, page, region):
    """Get or import a synthetic PDF into one proceeding and a region anchor on one page."""
    import io

    from caseorg_core.citations import services as citations
    from caseorg_core.citations.models import Anchor
    from caseorg_core.documents import fixtures
    from caseorg_core.documents.intake import ImportMeta, import_file
    from caseorg_core.documents.models import EvidenceItem

    item = EvidenceItem.objects.filter(label=label, is_synthetic=True).first()
    if item is None:
        if EvidenceItem.objects.filter(label=label).exists():
            return None  # the label belongs to real evidence: never touch it
        result = import_file(
            user=user, stream=io.BytesIO(fixtures.text_pdf(pages, title=title)), filename=filename,
            proceeding=proceeding, request_id=f"seed-{label.lower()}-{proceeding.code.lower()}", label=label,
            synthetic=True, meta=ImportMeta(title=title, method=method, received_from=received_from),
        )
        item = result.acquisition.evidence_item
    version = item.versions.order_by("number").first()
    anchor = Anchor.objects.filter(version=version, kind=Anchor.Kind.REGION, page_start=page,
                                   description=region).first()
    if anchor is None:
        try:
            anchor = citations.create_region_anchor(version=version, page=page, rect=[0.08, 0.2, 0.92, 0.45],
                                                    description=region, user=user)
        except citations.AnchorError:
            return None
    return anchor


def _proof_use(user, proceeding, anchor, direction, explanation, *, proposition=None, claim=None):
    """Like ``_use`` but finds the copy in review mode, so a use made before an item was sealed
    is found again on a re-run (the seal hides it from case work, not from the seed)."""
    if anchor is None:
        return None
    use = EvidenceUse.objects.filter(proposition=proposition, claim=claim, anchor=anchor).first()
    if use is not None:
        return use
    version = anchor.version
    acquisition = (
        scope.visible_acquisitions(proceeding, review_mode=True)
        .filter(evidence_item=version.evidence_item, blob_id=version.blob_id)
        .order_by("created_at", "id")
        .first()
    )
    if acquisition is None:
        return None
    return EvidenceUse.objects.create(
        proceeding=proceeding, proposition=proposition, claim=claim, anchor=anchor,
        evidence_item=version.evidence_item, acquisition=acquisition, direction=direction,
        explanation=explanation, author=user, review_status=EvidenceUse.ReviewStatus.REVIEWED,
    )


def _step(user, proceeding, local_id, conclusion, reasoning, *, argument=None, proponent=None):
    """Get or create a step by local id. An existing step with another conclusion is left alone (None)."""
    field, target = conclusion
    step = InferenceStep.objects.filter(proceeding=proceeding, local_id=local_id).first()
    if step is None:
        return InferenceStep.objects.create(
            proceeding=proceeding, local_id=local_id, argument=argument, proponent=proponent,
            reasoning=reasoning, created_by=user, **{f"conclusion_{field}": target},
        )
    return step if getattr(step, f"conclusion_{field}_id") == target.id else None


def _group(step, label, kind, order, premises) -> dict:
    """Premise group with premises given as (field, record, note); returns {record: InferencePremise}."""
    group, _ = PremiseGroup.objects.get_or_create(inference=step, label=label,
                                                  defaults={"kind": kind, "order": order})
    rows = {}
    for i, (field, record, note) in enumerate(premises):
        if record is None:
            continue
        rows[record], _ = InferencePremise.objects.get_or_create(group=group, **{field: record},
                                                                 defaults={"order": i, "note": note})
    return rows


def _rsource(user, owner, direction, explanation, *, use=None, anchor=None):
    if owner is None or (use is None and anchor is None):
        return None
    key = {"inference": owner} if isinstance(owner, InferenceStep) else {"challenge": owner}
    src, _ = ReasoningSource.objects.get_or_create(
        **key, evidence_use=use, anchor=anchor, direction=direction,
        defaults={"explanation": explanation, "created_by": user},
    )
    return src


def _challenge(user, target, kind, reasoning, *, target_premise=None, proponent=None, **by):
    if target is None:
        return None
    ch = InferenceChallenge.objects.filter(target=target, kind=kind, target_premise=target_premise,
                                           proponent=proponent).first()
    if ch is None:
        ch = InferenceChallenge.objects.create(
            proceeding=target.proceeding, target=target, kind=kind, target_premise=target_premise,
            reasoning=reasoning, proponent=proponent, created_by=user, **{k: v for k, v in by.items() if v},
        )
    return ch


def seed_proof(user) -> list[str]:
    try:
        from caseorg_legal.arguments.models import Argument
        from caseorg_legal.authorities.models import PinpointUse
        from caseorg_legal.authorities.seed import pinpoint
        from caseorg_core.chronology.seed import EV0901_REGION, ev0043_anchor
        from caseorg_core.citations.models import Anchor
        from caseorg_core.citations.seed import ev0042_anchor
        from caseorg_core.documents.models import Acquisition
        from caseorg_core.review.models import Restriction
    except ImportError:
        return ["analysis proof: arguments, authorities, chronology or review missing; skipped"]

    c1 = Proceeding.objects.filter(code="C1", is_synthetic=True).first()
    a12 = ClaimIssue.objects.filter(proceeding=c1, local_id="A12").first() if c1 else None
    ev42, ev43 = ev0042_anchor(), ev0043_anchor()
    if a12 is None or ev42 is None or ev43 is None:
        return ["analysis proof: C1 A12 or the EV-0042/EV-0043 anchors missing; skipped"]
    elements = {e.label: e for e in a12.elements.all()}
    instruction, basis = (elements.get(label) for label, _ in A12_ELEMENTS[:2])
    props = {p.local_id: p for p in FactualProposition.objects.filter(proceeding=c1)}
    p1, p2 = props.get("P1"), props.get("P2")
    if instruction is None or basis is None or p1 is None or p2 is None:
        return ["analysis proof: A12 elements or P1/P2 missing; skipped"]
    lee, northgate = _party(c1, "plaintiff"), _party(c1, "defendant")
    ours = Argument.objects.filter(proceeding=c1, claim=a12, side=Argument.Side.OURS).order_by("order", "id").first()
    theirs = Argument.objects.filter(proceeding=c1, claim=a12, side=Argument.Side.OPPOSING).order_by("order", "id").first()
    M = Acquisition.Method
    G, K, SD = PremiseGroup.Kind, InferenceChallenge.Kind, ReasoningSource.Direction
    out = []

    # ---- Sources.
    reasons = _proof_doc(
        user, c1, label="EV-0090", filename="reasons reply and standby invoice.pdf",
        title="Northgate's reply on reasons and the contractor's standby invoice, June 2024",
        method=M.OWN_RECORDS, received_from="Jordan Lee's own records", page=1, region=EV0090_REASONS,
        pages=[
            ["Northgate Property Holdings Ltd. (synthetic)", "June 14, 2024", "To: Jordan Lee",
             "Re: balcony membrane work", "We do not propose to give reasons at this stage."],
            ["Contractor's standby invoice (synthetic)", "Crew on standby from May 9, 2024 while work is stopped",
             "Amount: $1,840.00"],
        ],
    )
    # Second region on the same EV-0090 copy (imported just above).
    standby = _proof_doc(user, c1, label="EV-0090", filename="", title="", method=M.OWN_RECORDS, received_from="",
                      pages=[], page=2, region=EV0090_STANDBY) if reasons else None
    crew = _proof_doc(
        user, c1, label="EV-0091", filename="crew schedule spring 2024.pdf",
        title="Contractor's crew schedule, spring 2024", method=M.DOCUMENT_DISCLOSURE,
        received_from="Northgate, supplementary list of documents", page=4, region=EV0091_CREW,
        pages=[
            ["Contractor's crew schedule, spring 2024 (synthetic)", "Crew A: interior work, Harbourview"],
            ["April 2024", "Crew B: balcony membrane, Lee's unit"],
            ["Early May 2024", "Crew B: balcony membrane, Lee's unit"],
            ["Changes", "Crew B reassigned to the Westshore job, May 8 to June 3, 2024."],
        ],
    )
    note = _proof_doc(
        user, c1, label="EV-0092", filename="note of call 2024-05-08.pdf",
        title="Lee's note of a call with Northgate's site manager, May 8, 2024", method=M.OWN_RECORDS,
        received_from="Jordan Lee's own notebook", page=1, region=EV0092_NOTE,
        pages=[["Call with Northgate's site manager, 8:40 am, May 8, 2024 (synthetic)",
                "'Stop the membrane work today. The request hasn't been decided.'"]],
    )

    # ---- Propositions P4–P6 with their own uses.
    U = ElementProposition.Role
    p4 = _prop(user, c1, "P4", "Northgate has given no written reason for the May 8, 2024 stop instruction.",
               advanced_by=lee, dispute_state=FactualProposition.DisputeState.DISPUTED)
    p5 = _prop(user, c1, "P5", "No decision on the approval request had been made by May 8, 2024.",
               advanced_by=lee, dispute_state=FactualProposition.DisputeState.UNKNOWN)
    p6 = _prop(user, c1, "P6", "The contractor charged Lee standby costs from May 9, 2024 while the work was stopped.",
               advanced_by=lee, dispute_state=FactualProposition.DisputeState.UNKNOWN)
    p4_use = _proof_use(user, c1, reasons, D.SUPPORTS, "Northgate's own reply declines to give any reason.",
                     proposition=p4)
    _proof_use(user, c1, ev42, D.SUPPORTS, "Still pending on May 3; no later decision has been produced.",
            proposition=p5)
    p6_use = _proof_use(user, c1, standby, D.SUPPORTS, "Standby charged from the day after the stop.", proposition=p6)
    note_use = _proof_use(user, c1, note, D.SUPPORTS, "Lee's note of the call, made the same morning.", proposition=p2)
    _position(user, p4, lee, "alleges")
    _position(user, p4, northgate, "denies", "Says reasons were given orally on May 8 (no record produced).")
    _link(user, a12, basis, p4, U.SUPPORTS, "No reason given at all.")
    _link(user, a12, basis, p5, U.SUPPORTS, "Nothing decided before the stop.")
    _link(user, a12, _loss_element(a12), p6, U.SUPPORTS, "Standby costs while the work was stopped.")
    if note is not None:
        item = note.version.evidence_item
        if not Restriction.objects.filter(item=item, category=Restriction.Category.SEALED, active=True).exists():
            seal = Restriction.objects.create(item=item, category=Restriction.Category.SEALED, basis=SEAL_BASIS,
                                              created_by=user)
            seal.proceedings.set([c1])
    out.append("analysis proof: C1 EV-0090 p. 1–2, EV-0091 p. 4, EV-0092 p. 1 (sealed in C1); P4, P5, P6 with uses")

    # ---- Steps.
    p1_use = EvidenceUse.objects.filter(proposition=p1, anchor=ev42).first()
    p2_contra = EvidenceUse.objects.filter(proposition=p2, anchor=ev43).first()
    a12_ev42 = EvidenceUse.objects.filter(claim=a12, anchor=ev42).first()
    a12_ev43 = EvidenceUse.objects.filter(claim=a12, anchor=ev43).first()
    common = {"argument": ours, "proponent": lee}
    i1 = _step(user, c1, "I1", ("element", basis), I1_REASONING, **common)
    i2 = _step(user, c1, "I2", ("element", basis), I2_REASONING, **common)
    i3 = _step(user, c1, "I3", ("claim", a12), I3_REASONING, **common)
    i4 = _step(user, c1, "I4", ("element", instruction), I4_REASONING, **common)
    i5 = _step(user, c1, "I5", ("claim", a12), I5_REASONING, **common)
    if None in (i1, i2, i3, i4, i5):
        return out + ["analysis proof: C1 I1–I5 already used for other conclusions; reasoning steps not seeded"]
    i1_rows = _group(i1, "A", G.JOINT, 0, [("proposition", p1, ""), ("proposition", p2, "")])
    _rsource(user, i1, SD.SUPPORTS, "Northgate's own email: the request was still pending five days before.",
             use=p1_use)
    i2_rows = _group(i2, "A", G.ALTERNATIVE, 0, [("proposition", p4, ""), ("proposition", p5, "")])
    _group(i2, "B", G.CONTEXT, 1, [("evidence_use", a12_ev42, "Background: the May 3 email as relied on for A12.")])
    _rsource(user, i2, SD.SUPPORTS, "Northgate's reply declines to give reasons.", use=p4_use)
    _group(i3, "A", G.JOINT, 0, [("inference", i1, "Relies on I1's conclusion."), ("proposition", p6, "")])
    _rsource(user, i3, SD.SUPPORTS, "Standby invoice from May 9, 2024.", use=p6_use)
    _group(i4, "A", G.JOINT, 0, [("proposition", p2, "")])
    _rsource(user, i4, SD.SUPPORTS, "Lee's note of the call (sealed in C1).", use=note_use)
    _group(i5, "A", G.JOINT, 0, [("inference", i4, ""), ("proposition", p6, "")])
    out.append(f"analysis proof: C1 steps I1 ({i1.id}), I2 ({i2.id}), I3 ({i3.id}) and hidden I4 ({i4.id}), "
               f"I5 ({i5.id})")

    # ---- Northgate's challenges.
    ch1 = _challenge(
        user, i1, K.CONTRARY_PREMISE,
        "Northgate says no instruction was given: the site supervisor signed for the materials on May 8, so the "
        "contractor, not Northgate, controlled the site that day.",
        target_premise=i1_rows.get(p2), proponent=northgate, by_use=p2_contra,
    )
    _rsource(user, ch1, SD.SUPPORTS, "Supervisor's signature on the delivery receipt.", use=a12_ev43)
    ch2 = _challenge(
        user, i2, K.COMPETING_CAUSE,
        "Northgate's alternative explanation: the contractor moved its crew to another job from May 8, so the work "
        "stopped for the contractor's own reasons, whatever the state of the approval.",
        proponent=northgate, by_argument=theirs,
    )
    _rsource(user, ch2, SD.SUPPORTS, "Crew B reassigned to the Westshore job from May 8, 2024.", anchor=crew)
    ch3 = _challenge(
        user, i2, K.CONTRARY_PREMISE,
        "Northgate says its site manager gave reasons orally on May 8. No record of that has been produced.",
        target_premise=i2_rows.get(p4), proponent=northgate,
    )
    out.append(f"analysis proof: Northgate challenges {', '.join(str(c.id) for c in (ch1, ch2, ch3) if c)} "
               "(contrary premise on I1/P2, competing cause on I2, contrary premise on I2/P4)")

    # ---- One authority, two roles.
    halvorsen = pinpoint("2021 BCSC 9901", "14")
    if halvorsen is not None:
        R_ = PinpointUse.Role
        for step, role, text in (
            (i1, R_.SUPPORTING, "Silence on a pending request is not a decision (fictional authority)."),
            (i2, R_.DISTINGUISHING, "Halvorsen turned on a pending request, not on a refusal to give reasons: "
                                    "distinguish it for the P4 line."),
        ):
            PinpointUse.objects.get_or_create(proceeding=c1, pinpoint=halvorsen, inference=step,
                                              defaults={"claim": a12, "role": role, "note": text, "created_by": user})
        out.append("analysis proof: Halvorsen ¶14 supporting I1, distinguishing I2")

    # ---- C3: a step on material permitted only there.
    c3 = Proceeding.objects.filter(code="C3", is_synthetic=True).first()
    a19 = ClaimIssue.objects.filter(proceeding=c3, local_id="A19").first() if c3 else None
    ev901 = Anchor.objects.filter(version__evidence_item__label="EV-0901", kind=Anchor.Kind.REGION,
                                  description=EV0901_REGION).first()
    if a19 is not None and ev901 is not None:
        c3_lee = _party(c3, "plaintiff")
        c3p1 = _prop(user, c3, "P1", "Harbourview's council referred the balcony membrane complaint to the envelope "
                                     "consultant.", advanced_by=c3_lee)
        c3_use = _proof_use(user, c3, ev901, D.SUPPORTS, "Item 4 of the council minutes.", proposition=c3p1)
        c3i1 = _step(user, c3, "I1", ("claim", a19), C3_REASONING, proponent=c3_lee)
        if c3i1 is not None:
            _group(c3i1, "A", G.JOINT, 0, [("proposition", c3p1, "")])
            _rsource(user, c3i1, SD.SUPPORTS, "Council minutes, item 4 (C3 only).", use=c3_use)
            out.append(f"analysis proof: C3 I1 ({c3i1.id}) citing EV-0901 p. 1 (C3 only)")

    # ---- Saved proof view for the seeding user.
    view, _ = GraphView.objects.get_or_create(owner=user, proceeding=c1, name=PROOF_VIEW_NAME,
                                              defaults={"kind": GraphView.Kind.PROOF})
    view.kind = GraphView.Kind.PROOF
    view.config = {"scope": {"kind": "claim", "id": a12.local_id}, "challenges": True, "depth": 3, "direction": "DOWN"}
    view.save(update_fields=["kind", "config"])
    for node_id, x, y in ((f"inference:{i1.id}", -220.0, 200.0), (f"inference:{i2.id}", 220.0, 200.0),
                          (f"claim:{a12.id}", 0.0, 640.0)):
        GraphLayoutPosition.objects.get_or_create(view=view, node_id=node_id, defaults={"x": x, "y": y})
    out.append(f"analysis proof: saved proof view '{PROOF_VIEW_NAME}' (id {view.id}) with three pinned positions")
    return out


def _loss_element(a12):
    return a12.elements.filter(label=A12_ELEMENTS[2][0]).first()


# ---------------------------------------------------------------- key events, source origins, gaps
#
# All in C1 (A12), all synthetic:
#
# 1. "High-degree generic event and low-degree material event"
#    MEETING  May 6, 2024  routine weekly site coordination meeting (context). Reviewed C1 PRECEDES
#             relations to six routine events (deliveries, bookings, notices; May 6-13) and to MEMO:
#             degree 7 in the key-event projection, no claim or element link, no review.
#    MEMO     May 8, 2024  Northgate's site manager signed a written memo telling the contractor to stop
#             (core). Degree 1 (only the meeting). A12 core (ClaimEvent); P7 is about it and is linked
#             to the "instruction" element; accounts cite EV-0093 p. 1 and EV-0095 p. 1 (identical bytes).
#             KeyEventReview: priority HIGH with an explanation. Degree ranks MEETING first; priority
#             ranks MEMO first; neither changes the other.
#    None of these events has a party role, an incident or a source shared with INC-A/B/C or INC-3,
#    so the relationship-map path fixtures (and the restricted EV-0901 bridge) and the incident finders
#    are unchanged.
#
# 2. "Duplicate native email/attachment occurrence"
#    EV-0093  Northgate's site instruction memo (PDF), disclosed by Northgate.
#    EV-0094  Lee's native email "Fwd: Site instruction memo, May 8" (EML) attaching memo.pdf ->
#    EV-0095  the attachment occurrence (FamilyLink): SAME BYTES as EV-0093, its own item/acquisition.
#    EV-0096  the contractor's printed copy of the memo with a fax header (different bytes).
#    EV-0097  Northgate's native reply to EV-0094, quoting it (In-Reply-To header -> reply link).
#    P7 (memo signed) is supported by EV-0093 p. 1 and EV-0095 p. 1 (occurrences 2, items 2,
#    origins 1: one blob) and EV-0096 p. 1 (SO1) -> supports: occurrences 3, items 3, origins 1.
#    SO1 REVIEWED "one origin" {EV-0093, EV-0096}; SO2 PROPOSED {EV-0094, EV-0097} (does not merge;
#    the reply/quote candidate stays open for review).
#
# 3. "Unsupported proposition / absent authority"
#    P8 (crew had no other work) has no source and is a jointly required premise of I6
#    (loss element <- group A joint {P6, P8}): gap prop:<P8 id>:unsupported_premise, with an OPEN task.
#    The "loss" element has no authority pinpoint: gap element:<loss id>:missing_authority, with a
#    NOT PURSUED task and its rationale. The "instruction" element has no authority either and is left
#    without a task (the gaps browser script creates one and removes it again).

MEETING_TEXT = "Weekly site coordination meeting at Harbourview (routine; contractor and building staff)."
MEMO_TEXT = "Northgate's site manager signed a written memo telling the contractor to stop the balcony membrane work."
ROUTINE_EVENTS = [
    ("A notice of balcony work was posted for residents.", 6),
    ("Parking passes were issued to the contractor's crew.", 6),
    ("The elevator was booked for the membrane materials.", 7),
    ("The contractor's materials delivery for the balcony was scheduled.", 7),
    ("A skip bin was delivered for the membrane waste.", 9),
    ("A scaffold inspection was booked for the following week.", 13),
]
EV0093_REGION = "Memo text: 'Stop all balcony membrane work today until further notice.' Signed by the site manager"
EV0095_REGION = "Attached memo (memo.pdf): 'Stop all balcony membrane work today until further notice.'"
EV0096_REGION = "Printed copy with fax header: the same memo text and signature"
MEMO_LINES = [
    "Northgate Property Holdings Ltd. - site memo (synthetic)",
    "May 8, 2024, 8:55 am",
    "To: the contractor's site lead, Lee's unit",
    "Stop all balcony membrane work today until further notice.",
    "Signed: Northgate's site manager",
]
FORWARD_ID = "<m5-memo-forward.20240508@example.invalid>"
REPLY_ID = "<m5-memo-reply.20240509@northgate.example.invalid>"
SO1 = ("SO1", "Site instruction memo: Northgate's copy and the printed fax copy",
       "EV-0096 is the contractor's printed copy of the memo with a fax header added; the memo text and signature "
       "match EV-0093 word for word. Reviewed as one origin (synthetic example).")
SO2 = ("SO2", "Lee's forward of the memo and Northgate's reply quoting it",
       "Northgate's reply (EV-0097) quotes Lee's forward (EV-0094). Not yet compared.")
MEMO_REVIEW = ("The only written record of the stop instruction; Northgate denies giving one. Recorded as the "
               "user's priority, separate from every connection count.")
I6_REASONING = ("Standby costs (P6) are a loss caused by the stoppage only if the crew had no other work while the "
                "balcony work was stopped (P8). Lee says both hold.")
P8_TASK_TITLE = "Find a supporting source for P8 (jointly required premise of I6)"
LOSS_TASK_TITLE = "Find an authority for A12: Loss resulted from the stoppage"
LOSS_TASK_RATIONALE = ("Not pursued for now: the loss element turns on the expert's quantum report; no authority "
                       "is needed at this stage (synthetic example).")


def _origin_email(*, sender, to, subject, date, message_id, body, in_reply_to="", attachment=None) -> bytes:
    from email.message import EmailMessage as Mail

    m = Mail()
    m["From"], m["To"], m["Subject"], m["Date"], m["Message-ID"] = sender, to, subject, date, message_id
    if in_reply_to:
        m["In-Reply-To"] = in_reply_to
        m["References"] = in_reply_to
    m.set_content(body)
    if attachment is not None:
        data, filename = attachment
        m.add_attachment(data, maintype="application", subtype="pdf", filename=filename)
    return bytes(m)


def _relabel(item, label):
    """Give a freshly imported synthetic item its fixture label when that label is free."""
    from caseorg_core.documents.models import EvidenceItem

    if item.label != label and item.is_synthetic and not EvidenceItem.objects.filter(label=label).exists():
        item.label = label
        item.save(update_fields=["label"])
    return item


def _origin_region(user, version, page, description):
    from caseorg_core.citations import services as citations
    from caseorg_core.citations.models import Anchor

    if version is None:
        return None
    anchor = Anchor.objects.filter(version=version, kind=Anchor.Kind.REGION, page_start=page,
                                   description=description).first()
    if anchor is None:
        try:
            anchor = citations.create_region_anchor(version=version, page=page, rect=[0.08, 0.2, 0.92, 0.45],
                                                    description=description, user=user)
        except citations.AnchorError:
            return None
    return anchor


def _origin_sources(user, c1) -> dict:
    """EV-0093..EV-0097 and their anchors. Returns {} when a label is taken by real evidence."""
    import io

    from caseorg_core.correspondence.services.ingest import MailOptions, import_mail_file
    from caseorg_core.documents import fixtures
    from caseorg_core.documents.intake import ImportMeta, import_file
    from caseorg_core.documents.models import Acquisition, EvidenceItem, FamilyLink

    M = Acquisition.Method
    for label in ("EV-0093", "EV-0094", "EV-0095", "EV-0096", "EV-0097"):
        if EvidenceItem.objects.filter(label=label, is_synthetic=False).exists():
            return {}
    memo_bytes = fixtures.text_pdf([MEMO_LINES], title="Site instruction memo (synthetic)")

    memo = EvidenceItem.objects.filter(label="EV-0093", is_synthetic=True).first()
    if memo is None:
        memo = import_file(
            user=user, stream=io.BytesIO(memo_bytes), filename="site instruction memo 2024-05-08.pdf",
            proceeding=c1, request_id="seed-ev0093-c1", label="EV-0093", synthetic=True,
            meta=ImportMeta(title="Northgate's site instruction memo, May 8, 2024", method=M.DOCUMENT_DISCLOSURE,
                            received_from="Northgate, list of documents"),
        ).acquisition.evidence_item
    memo_version = memo.versions.order_by("number").first()
    options = MailOptions(proceeding=c1, received_from="Jordan Lee's mailbox export",
                          custodian="jordan.lee@example.invalid", method=M.OWN_RECORDS, synthetic=True)
    # The forward carries the memo's exact bytes (the same Blob) as its attachment.
    forward_bytes = _origin_email(
        sender="Jordan Lee <jordan.lee@example.invalid>",
        to="Northgate Approvals <approvals@northgate.example.invalid>",
        subject="Fwd: Site instruction memo, May 8", date="Wed, 08 May 2024 12:10:00 -0700", message_id=FORWARD_ID,
        body="Your site manager's memo from this morning is attached. Please confirm it came from Northgate.\n",
        attachment=(memo_version.blob.path.read_bytes(), "memo.pdf"),
    )
    res = import_mail_file(user=user, stream=io.BytesIO(forward_bytes), filename="fwd site instruction memo.eml",
                           request_id="seed-m5-forward-c1", options=options)
    forward = _relabel(EvidenceItem.objects.get(label=res.label), "EV-0094")
    forward_version = forward.versions.order_by("number").first()
    link = FamilyLink.objects.filter(parent_version=forward_version, role=FamilyLink.Role.ATTACHMENT).first()
    attachment = _relabel(link.child_item, "EV-0095") if link else None
    reply_bytes = _origin_email(
        sender="Northgate Approvals <approvals@northgate.example.invalid>",
        to="Jordan Lee <jordan.lee@example.invalid>",
        subject="Re: Fwd: Site instruction memo, May 8", date="Thu, 09 May 2024 09:30:00 -0700",
        message_id=REPLY_ID, in_reply_to=FORWARD_ID,
        body=("We do not accept that the memo was an instruction from Northgate.\n\n"
              "> Your site manager's memo from this morning is attached. Please confirm it came from Northgate.\n"),
    )
    res = import_mail_file(user=user, stream=io.BytesIO(reply_bytes), filename="re fwd site instruction memo.eml",
                           request_id="seed-m5-reply-c1", options=options)
    reply = _relabel(EvidenceItem.objects.get(label=res.label), "EV-0097")
    printed = _proof_doc(
        user, c1, label="EV-0096", filename="memo fax copy.pdf",
        title="Contractor's printed fax copy of the site instruction memo", method=M.THIRD_PARTY,
        received_from="The contractor's site office", page=1, region=EV0096_REGION,
        pages=[["FAX  May 8, 2024 09:12  Northgate site office -> contractor (synthetic)", *MEMO_LINES]],
    )
    att_version = (link.child_version or attachment.versions.order_by("number").first()) if attachment else None
    return {
        "memo": memo, "forward": forward, "attachment": attachment, "printed": printed.version.evidence_item
        if printed else None, "reply": reply,
        "memo_anchor": _origin_region(user, memo_version, 1, EV0093_REGION),
        "attachment_anchor": _origin_region(user, att_version, 1, EV0095_REGION),
        "printed_anchor": printed,
    }


def _origin_group(user, proceeding, spec, status, items):
    local_id, label, basis = spec
    group = SourceOriginGroup.objects.filter(proceeding=proceeding, local_id=local_id).first()
    if group is None:
        group = SourceOriginGroup.objects.create(proceeding=proceeding, local_id=local_id, label=label, basis=basis,
                                                 review_status=status, created_by=user)
    elif group.label != label:
        return group  # someone reused the id for another group: leave it alone
    for item, note in items:
        if item is not None:
            SourceOriginMember.objects.get_or_create(group=group, evidence_item=item, defaults={"note": note})
    return group


def _gap_task(user, proceeding, key, **fields):
    from caseorg_core.tasks.models import Task

    task = Task.objects.filter(proceeding=proceeding, gap_key=key).first()
    if task is None:
        task = Task.objects.create(proceeding=proceeding, gap_key=key, created_by=user, source_kind="analysis",
                                   claim_local_id="A12", **fields)
    return task


def seed_key_events(user) -> list[str]:
    try:
        from caseorg_core.chronology.models import ClaimEvent, Event, EventAccount, EventRelation, Precision
        from caseorg_core.chronology.seed import _account
        from caseorg_core.tasks.models import Task
    except ImportError:
        return ["analysis key events: chronology or tasks missing; skipped"]

    c1 = Proceeding.objects.filter(code="C1", is_synthetic=True).first()
    a12 = ClaimIssue.objects.filter(proceeding=c1, local_id="A12").first() if c1 else None
    if a12 is None or not InferenceStep.objects.filter(proceeding=c1, local_id="I3").exists():
        return ["analysis key events: C1 A12 or the proof-map reasoning steps missing; skipped"]
    elements = {e.label: e for e in a12.elements.all()}
    instruction = elements.get(A12_ELEMENTS[0][0])
    loss = elements.get(A12_ELEMENTS[2][0])
    props = {p.local_id: p for p in FactualProposition.objects.filter(proceeding=c1)}
    p6 = props.get("P6")
    if instruction is None or loss is None or p6 is None:
        return ["analysis key events: A12 elements or P6 missing; skipped"]
    lee, northgate = _party(c1, "plaintiff"), _party(c1, "defendant")
    K, P, AR = Event.Kind, Precision, EventAccount.Relation
    out = []

    # ---- 2. Sources (first: the memo event's accounts cite them).
    src = _origin_sources(user, c1)
    if not src:
        return ["analysis key events: EV-0093..EV-0097 are taken by real evidence; skipped"]
    out.append("analysis key events: C1 " + ", ".join(
        f"{src[k].label} ({k})" for k in ("memo", "forward", "attachment", "printed", "reply") if src.get(k)))

    # ---- 1. Events.
    meeting = _timeline_event(user, c1, MEETING_TEXT, kind=K.CONTEXT, precision=P.DAY, start=_date(2024, 5, 6))
    memo_event = _timeline_event(user, c1, MEMO_TEXT, kind=K.CORE, precision=P.DAY, start=_date(2024, 5, 8))
    RS = EventRelation.ReviewStatus
    for text, day in ROUTINE_EVENTS:
        routine = _timeline_event(user, c1, text, kind=K.CONTEXT, precision=P.DAY, start=_date(2024, 5, day))
        _relation(user, c1, meeting, routine, EventRelation.Kind.PRECEDES,
                  "Arranged at the weekly coordination meeting (order in time only).", review_status=RS.REVIEWED)
    _relation(user, c1, meeting, memo_event, EventRelation.Kind.PRECEDES,
              "The memo was signed two days after the meeting (order in time only).", review_status=RS.REVIEWED)
    if src.get("memo_anchor"):
        _account(memo_event, user, relation=AR.ORIGINAL, party=northgate.party if northgate else None, source_text="Site memo (EV-0093 p. 1)",
                 wording="Stop all balcony membrane work today until further notice.", recorded_on=_date(2024, 5, 8),
                 anchor=src["memo_anchor"])
    if src.get("attachment_anchor"):
        _account(memo_event, user, relation=AR.CORROBORATING, party=lee.party if lee else None,
                 source_text="Attachment to Lee's forward of May 8 (EV-0095 p. 1)",
                 wording="Stop all balcony membrane work today until further notice.", recorded_on=_date(2024, 5, 8),
                 anchor=src["attachment_anchor"])
    ClaimEvent.objects.get_or_create(claim=a12, event=memo_event, defaults={"role": ClaimEvent.Role.CORE})
    out.append(f"analysis key events: C1 meeting event {meeting.id} (7 reviewed relations), memo event {memo_event.id}")

    # P7 about the memo event, with three supporting occurrences of one origin.
    p7 = _prop(user, c1, "P7", "Northgate's site manager signed a written memo on May 8, 2024 telling the contractor "
                               "to stop the balcony membrane work.",
               advanced_by=lee, event=memo_event, dispute_state=FactualProposition.DisputeState.DISPUTED)
    _position(user, p7, lee, "alleges")
    _position(user, p7, northgate, "denies", "Says the memo was a draft that was never sent.")
    _link(user, a12, instruction, p7, R.SUPPORTS, "A written instruction signed by Northgate's site manager.")
    for key, why in (("memo_anchor", "Northgate's disclosed copy of the memo."),
                     ("attachment_anchor", "The same memo, attached to Lee's forward of May 8."),
                     ("printed_anchor", "The contractor's printed fax copy of the memo.")):
        _proof_use(user, c1, src.get(key), D.SUPPORTS, why, proposition=p7)

    review = KeyEventReview.objects.filter(proceeding=c1, event=memo_event).first()
    if review is None:
        review = KeyEventReview.objects.create(
            proceeding=c1, event=memo_event, priority=KeyEventReview.Priority.HIGH, explanation=MEMO_REVIEW,
            claim=a12, created_by=user, reviewed_by=user,
        )
        review.elements.set([instruction])
    out.append(f"analysis key events: P7 ({p7.id}) with 3 copies of one memo; high-priority review {review.id} of the memo event")

    # ---- Origin groups.
    so1 = _origin_group(user, c1, SO1, SourceOriginGroup.ReviewStatus.REVIEWED,
                        [(src["memo"], "Disclosed by Northgate"), (src.get("printed"), "Printed copy with a fax header")])
    so2 = _origin_group(user, c1, SO2, SourceOriginGroup.ReviewStatus.PROPOSED,
                        [(src["forward"], "Lee's forward"), (src.get("reply"), "Northgate's reply quoting the forward")])
    out.append(f"analysis key events: origin groups {so1.local_id} ({so1.id}, reviewed) and {so2.local_id} ({so2.id}, proposed)")

    # ---- 3. Unsupported premise and absent authority.
    p8 = _prop(user, c1, "P8", "The contractor had no other work for the crew while the balcony membrane work was "
                               "stopped.", advanced_by=lee, dispute_state=FactualProposition.DisputeState.UNKNOWN)
    _position(user, p8, lee, "alleges")
    _link(user, a12, loss, p8, R.SUPPORTS, "Standby costs are a loss only if the crew could not work elsewhere.")
    from caseorg_legal.arguments.models import Argument

    argument = Argument.objects.filter(proceeding=c1, claim=a12, side=Argument.Side.OURS).order_by("order", "id").first()
    i6 = _step(user, c1, "I6", ("element", loss), I6_REASONING, argument=argument, proponent=lee)
    if i6 is not None:
        _group(i6, "A", PremiseGroup.Kind.JOINT, 0, [("proposition", p6, ""), ("proposition", p8, "")])
    S = Task.Status
    open_task = _gap_task(
        user, c1, f"prop:{p8.id}:unsupported_premise", title=P8_TASK_TITLE, status=S.TODO,
        gap_type=Task.GapType.UNSUPPORTED_PREMISE, target_kind="prop", target_id=p8.id, source_label="P8",
        source_url="/c/C1/analysis/proof?inference=I6",
    )
    closed_task = _gap_task(
        user, c1, f"element:{loss.id}:missing_authority", title=LOSS_TASK_TITLE, status=S.NOT_PURSUED,
        gap_type=Task.GapType.MISSING_AUTHORITY, target_kind="element", target_id=loss.id,
        source_label="A12: Loss resulted from the stoppage", source_url="/c/C1/analysis/matrix?claim=A12",
        rationale=LOSS_TASK_RATIONALE,
    )
    out.append(f"analysis key events: P8 ({p8.id}) unsupported premise of I6 ({i6.id if i6 else 'not seeded'}); gap tasks "
               f"{open_task.gap_key} (open, {open_task.id}) and {closed_task.gap_key} (not pursued, {closed_task.id})")
    return out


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
