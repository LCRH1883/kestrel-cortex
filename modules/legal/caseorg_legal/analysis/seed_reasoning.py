"""Synthetic proof and argument maps: reasoning steps, premises, challenges and their sources."""

from __future__ import annotations

from caseorg_legal.arguments.models import EvidenceUse
from caseorg_core.cases.models import ClaimIssue, Proceeding
from caseorg_core.documents import scope

from .models import (
    ElementProposition, FactualProposition, GraphLayoutPosition, GraphView, InferenceChallenge, InferencePremise,
    InferenceStep, PremiseGroup, ReasoningSource,
)
from .seed_common import A12_ELEMENTS, D, _link, _party, _position, _prop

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
