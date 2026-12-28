"""Synthetic evidence uses for the EV-0042 p.5 worked example,
plus the C1 A12 (¶12) worksheet: evidence on both sides, an argument for
each side, and pinpoints from authorities.seed attached to them.
"""

from django.db import models, transaction

from caseorg_core.cases.models import ClaimIssue, Proceeding
from caseorg_core.citations.seed import ev0042_anchor
from caseorg_core.documents import scope

from .models import Argument, ArgumentEvidence, EvidenceUse

D = EvidenceUse.Direction

USES = [
    ("C1", "A2", D.SUPPORTS, "Confirms the approval request was still pending on May 3, 2024."),
    ("C2", "A8", D.CONTEXT, "Qualifies the assertion that every approval had been issued: this one was still pending."),
    ("C3", "A19", D.CONTEXT, "Background to the later message about the balcony membrane."),
]


def seed(user) -> list[str]:
    c1_anchor = ev0042_anchor("C1")
    if c1_anchor is None:
        return ["EV-0042 anchor missing; evidence uses not seeded"]
    out = []
    for code, local_id, direction, explanation in USES:
        proceeding = Proceeding.objects.filter(code=code, is_synthetic=True).first()
        claim = ClaimIssue.objects.filter(proceeding=proceeding, local_id=local_id).first()
        if claim is None:
            continue
        anchor = ev0042_anchor(code)
        if anchor is None:
            out.append(f"{code}: EV-0042 not permitted; use not seeded")
            continue
        version = anchor.version
        acquisition = (
            scope.visible_acquisitions(proceeding)
            .filter(evidence_item=version.evidence_item, blob_id=version.blob_id)
            .order_by("created_at", "id")
            .first()
        )
        if acquisition is None:
            out.append(f"{code}: EV-0042 not permitted; use not seeded")
            continue
        _, created = EvidenceUse.objects.get_or_create(
            claim=claim, anchor=anchor,
            defaults={
                "proceeding": proceeding, "evidence_item": version.evidence_item, "acquisition": acquisition,
                "direction": direction, "explanation": explanation, "author": user,
                "review_status": EvidenceUse.ReviewStatus.REVIEWED,
            },
        )
        out.append(f"{code} {local_id}: EV-0042 p.5 {direction}{'' if created else ' (exists)'}")
    out += _seed_a12(user, c1_anchor)
    return out


def _use(user, proceeding, claim, anchor, direction, explanation) -> EvidenceUse | None:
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
        claim=claim, anchor=anchor,
        defaults={
            "proceeding": proceeding, "evidence_item": version.evidence_item, "acquisition": acquisition,
            "direction": direction, "explanation": explanation, "author": user,
            "review_status": EvidenceUse.ReviewStatus.REVIEWED,
        },
    )
    return use


A12_ARGUMENTS = [
    {
        "side": Argument.Side.OURS, "party_role": "plaintiff",
        "title": "Work was stopped while approval was still pending, without written reasons",
        "text": (
            "Northgate's own email of May 3, 2024 says the approval request was still pending. Five days later "
            "its site manager told the contractor to stop. No decision on the request, and no written reason "
            "for stopping, has been produced. Inference (ours): the instruction had no decided basis."
        ),
        "open_questions": "Who at Northgate gave the instruction? Ask for the site manager's notes for May 8.",
        "status": Argument.Status.FINAL,
    },
    {
        "side": Argument.Side.OPPOSING, "party_role": "defendant",
        "title": "The contractor paused the work itself in June 2024",
        "text": (
            "Northgate's position (their allegation, not established): no stop instruction was given; the "
            "contractor paused in June 2024 for its own reasons. They point to the receipt being signed by "
            "the site supervisor rather than the contractor."
        ),
        "open_questions": "Their letter to the contractor has not been produced. Request it.",
        "status": Argument.Status.DRAFT,
    },
]


def _seed_a12(user, ev42) -> list[str]:
    proceeding = Proceeding.objects.filter(code="C1", is_synthetic=True).first()
    claim = ClaimIssue.objects.filter(proceeding=proceeding, local_id="A12").first()
    if claim is None:
        return []
    try:
        from caseorg_core.chronology.seed import ev0043_anchor

        ev43 = ev0043_anchor(user)
    except ImportError:
        ev43 = None
    supports = _use(user, proceeding, claim, ev42, D.SUPPORTS,
                    "Approval still pending on May 3, 2024: nothing had been decided when work was stopped on May 8.")
    contra = None
    if ev43 is not None:
        contra = _use(user, proceeding, claim, ev43, D.CONTRADICTS,
                      "Northgate relies on the supervisor's signature to say the contractor, not Northgate, "
                      "controlled the site that day.")
    parties = {pp.role: pp for pp in proceeding.parties.all()}
    made = []
    for spec in A12_ARGUMENTS:
        spec = dict(spec)
        party = parties.get(spec.pop("party_role"))
        arg, _ = Argument.objects.get_or_create(
            proceeding=proceeding, claim=claim, title=spec["title"],
            defaults={**spec, "party": party, "author": user, "order": len(made)},
        )
        made.append(arg)
    ours, theirs = made
    for arg, use, role in ((ours, supports, "supports"), (ours, contra, "context"), (theirs, contra, "supports"),
                           (theirs, supports, "contradicts")):
        if use is not None:
            ArgumentEvidence.objects.get_or_create(argument=arg, evidence_use=use, defaults={"role": role})
    try:
        from caseorg_legal.authorities.models import PinpointUse
        from caseorg_legal.authorities.seed import pinpoint
    except ImportError:
        return ["C1 A12: arguments seeded (authorities app missing)"]
    halvorsen, juman = pinpoint("2021 BCSC 9901", "14"), pinpoint("2008 SCC 8", "27")
    R = PinpointUse.Role
    for pin, arg, role, note in (
        (halvorsen, ours, R.SUPPORTING, "Silence on a pending request is not a decision."),
        (halvorsen, theirs, R.DISTINGUISHING, "They will say Halvorsen concerned a strata council, not a landlord."),
        (juman, None, R.LIMITING, "EV-0042 came to us through C1 disclosure: using it outside C1 needs consent or leave."),
    ):
        if pin is None:
            continue
        PinpointUse.objects.get_or_create(
            proceeding=proceeding, pinpoint=pin, argument=arg, claim=None if arg else claim,
            defaults={"role": role, "note": note, "created_by": user},
        )
    return ["C1 A12: evidence on both sides, two arguments, three pinpoint uses"]


@transaction.atomic
def remove_synthetic() -> int:
    # Arguments in synthetic proceedings (their evidence and pinpoint links are join rows).
    arguments = Argument.objects.filter(proceeding__is_synthetic=True)
    removed = arguments.count()
    arguments.delete()
    # Chronology accounts that cite a use being removed would block it (PROTECT).
    try:
        from caseorg_core.chronology.models import EventAccount

        EventAccount.objects.filter(
            models.Q(evidence_use__evidence_item__is_synthetic=True) | models.Q(evidence_use__proceeding__is_synthetic=True)
        ).delete()
    except ImportError:
        pass
    uses = EvidenceUse.objects.filter(
        models.Q(evidence_item__is_synthetic=True) | models.Q(proceeding__is_synthetic=True)
    )
    count = uses.count()
    uses.delete()
    return count + removed
