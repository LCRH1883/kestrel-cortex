"""Synthetic chronology: the C1 ¶12 timeline example, a shared C1/C2 event and some C3 events.

C1 A12 (stop-work instruction):
- a core event dated to the day, with a contemporaneous record (EV-0043, C1
  only), a later account in the C1 pleading (C1 only) and a competing version
  from Northgate that gives a different, month-precise date;
- earlier context shared with C2: the approval request still pending on
  May 3, 2024 (EV-0042 p.5, permitted in C1 and C2), carrying one extra account
  that cites C1-only evidence, so C2 must not see it;
- an event whose date is unknown.
C3: council minutes (EV-0901, C3 only) and a later follow-up message.

Accounts cite region anchors rather than OCR text so the seed never waits on
extraction. Everything created here is flagged is_synthetic.
"""

from datetime import date

from django.db import transaction

from caseorg_core.cases.models import ClaimIssue, Party, Proceeding
from caseorg_core.citations.models import Anchor
from caseorg_core.documents.models import EvidenceItem

from .models import ClaimEvent, Event, EventAccount, EventLink, EventRelation, EventRole, Precision

EV0043_REGION = "Signature block: received in good order, signed by the site supervisor, May 8, 2024"
EV0901_REGION = "Item 4 of the council minutes: membrane complaint referred to the envelope consultant"

R = EventAccount.Relation
C = ClaimEvent.Role


def _region_anchor(label: str, page: int, description: str, user) -> Anchor | None:
    item = EvidenceItem.objects.filter(label=label, is_synthetic=True).first()
    version = item.versions.order_by("number").first() if item else None
    if version is None:
        return None
    existing = Anchor.objects.filter(
        version=version, kind=Anchor.Kind.REGION, page_start=page, description=description
    ).first()
    if existing:
        return existing
    from caseorg_core.citations import services as citations

    try:
        return citations.create_region_anchor(
            version=version, page=page, rect=[0.08, 0.55, 0.92, 0.75], description=description, user=user
        )
    except citations.AnchorError:
        return None


def ev0043_anchor(user=None) -> Anchor | None:
    """EV-0043 p.2 region (C1 only). Created on first call when a user is given."""
    if user is None:
        return Anchor.objects.filter(
            version__evidence_item__label="EV-0043", kind=Anchor.Kind.REGION, description=EV0043_REGION
        ).first()
    return _region_anchor("EV-0043", 2, EV0043_REGION, user)


def _ev0042_anchor(code: str = "C1"):
    from caseorg_core.citations.seed import ev0042_anchor

    return ev0042_anchor(code)


def _event(description: str, user, *, kind, precision, start=None, end=None) -> tuple[Event, bool]:
    event = Event.objects.filter(is_synthetic=True, description=description).first()
    if event:
        return event, False
    return Event.objects.create(
        description=description, kind=kind, precision=precision, date_start=start, date_end=end,
        is_synthetic=True, created_by=user,
    ), True


def _account(event: Event, user, **fields) -> None:
    if event.accounts.filter(
        relation=fields["relation"],
        source_text=fields.get("source_text", ""),
        anchor=fields.get("anchor"),
    ).exists():
        return
    fields.setdefault("precision", event.precision)
    if "date_start" not in fields:
        fields["date_start"], fields["date_end"] = event.date_start, event.date_end
    EventAccount.objects.create(event=event, created_by=user, **fields)


def _claim(code: str, local_id: str) -> ClaimIssue | None:
    return ClaimIssue.objects.filter(proceeding__code=code, proceeding__is_synthetic=True, local_id=local_id).first()


@transaction.atomic
def seed(user) -> list[str]:
    procs = {p.code: p for p in Proceeding.objects.filter(code__in=["C1", "C2", "C3"], is_synthetic=True)}
    if len(procs) < 3:
        return ["chronology: synthetic proceedings missing; skipped"]
    c1, c2, c3 = procs["C1"], procs["C2"], procs["C3"]
    lee = Party.objects.filter(name="Jordan Lee").first()
    northgate = Party.objects.filter(name="Northgate Property Holdings Ltd.").first()
    harbourview = Party.objects.filter(name="Harbourview Owners' Association").first()
    morgan = Party.objects.filter(name="Casey Morgan").first()
    a12 = _claim("C1", "A12")
    ev43 = ev0043_anchor(user)
    ev42_c1 = _ev0042_anchor("C1")
    ev42_c2 = _ev0042_anchor("C2")
    out = []

    # ---- C1 A12: the core event, a later account and a competing version.
    stop, created = _event(
        "Northgate's site manager told the contractor to stop work on the balcony membrane.", user,
        kind=Event.Kind.CORE, precision=Precision.DAY, start=date(2024, 5, 8),
    )
    EventLink.objects.get_or_create(event=stop, proceeding=c1)
    if a12:
        ClaimEvent.objects.get_or_create(claim=a12, event=stop, defaults={"role": C.CORE})
    if ev43:
        _account(stop, user, relation=R.ORIGINAL, party=lee, source_text="Delivery receipt (EV-0043 p. 2)",
                 wording="Materials received on site and signed for on May 8, 2024; work stopped later that day.",
                 recorded_on=date(2024, 5, 8), anchor=ev43)
    _account(stop, user, relation=R.LATER_ACCOUNT, party=lee, source_text="Notice of civil claim, para. 12",
             wording="On or about May 8, 2024, Northgate instructed the contractor to stop work without giving "
                     "written reasons.",
             recorded_on=date(2025, 3, 14), proceeding=c1)
    _account(stop, user, relation=R.COMPETING, party=northgate, source_text="Northgate's letter to the contractor",
             wording="Work paused in June 2024 at the contractor's own request; Northgate gave no instruction.",
             precision=Precision.MONTH, date_start=date(2024, 6, 1), date_end=None, recorded_on=date(2024, 9, 2))
    if northgate:
        EventRole.objects.get_or_create(event=stop, party=northgate, role=EventRole.Role.ACTOR)
    if lee:
        EventRole.objects.get_or_create(event=stop, party=lee, role=EventRole.Role.RECIPIENT,
                                        defaults={"note": "Owner of the unit; told by the contractor"})
    out.append(f"chronology: C1 A12 core event{'' if created else ' (exists)'}")

    # ---- Shared with C2: approval still pending (EV-0042 p.5 is permitted in both).
    pending, created = _event(
        "Northgate's email confirms the approval request is still pending; no decision has been made.", user,
        kind=Event.Kind.CONTEXT, precision=Precision.DAY, start=date(2024, 5, 3),
    )
    for p in (c1, c2):
        EventLink.objects.get_or_create(event=pending, proceeding=p)
    if a12:
        ClaimEvent.objects.get_or_create(claim=a12, event=pending, defaults={"role": C.EARLIER_CONTEXT})
    for code, local_id in (("C1", "A2"), ("C2", "A8")):
        if claim := _claim(code, local_id):
            ClaimEvent.objects.get_or_create(claim=claim, event=pending, defaults={"role": C.CORE})
    if ev42_c1:
        _account(pending, user, relation=R.ORIGINAL, party=northgate, source_text="Email of May 3, 2024 (EV-0042 p. 5)",
                 wording="The approval request is still pending.", recorded_on=date(2024, 5, 3), anchor=ev42_c1)
    if ev42_c2:
        _account(pending, user, relation=R.ORIGINAL, party=northgate, source_text="Email of May 3, 2024 (EV-0042 p. 5)",
                 wording="The approval request is still pending.", recorded_on=date(2024, 5, 3), anchor=ev42_c2)
    if ev43:
        # Cites C1-only evidence: visible in C1, never in C2.
        _account(pending, user, relation=R.CORROBORATING, party=lee, source_text="Site delivery receipt",
                 wording="Membrane materials were delivered on May 8 while the request was still undecided.",
                 recorded_on=date(2024, 5, 8), anchor=ev43)
    if northgate:
        EventRole.objects.get_or_create(event=pending, party=northgate, role=EventRole.Role.AUTHOR)
    if lee:
        EventRole.objects.get_or_create(event=pending, party=lee, role=EventRole.Role.RECIPIENT)
    EventRelation.objects.get_or_create(
        from_event=pending, to_event=stop, kind=EventRelation.Kind.PRECEDES,
        defaults={"explanation": "The stop-work instruction came while approval was still pending.",
                  "created_by": user, "proceeding": c1},
    )
    out.append(f"chronology: shared C1/C2 event{'' if created else ' (exists)'}")

    # ---- Unknown date.
    rumour, _ = _event(
        "The contractor's crew told a neighbour the membrane work would restart once approval came through.", user,
        kind=Event.Kind.CONTEXT, precision=Precision.UNKNOWN,
    )
    EventLink.objects.get_or_create(event=rumour, proceeding=c1)
    if a12:
        ClaimEvent.objects.get_or_create(claim=a12, event=rumour, defaults={"role": C.LATER_CONTEXT})
    _account(rumour, user, relation=R.ORIGINAL, party=lee, source_text="Lee's undated handwritten note",
             wording="Neighbour says crew will be back 'after the approval'.", precision=Precision.UNKNOWN,
             date_start=None, date_end=None)
    if morgan:
        EventRole.objects.get_or_create(event=rumour, party=morgan, role=EventRole.Role.WITNESS)

    # ---- C3: council minutes (C3 only) and a later message.
    ev901 = _region_anchor("EV-0901", 1, EV0901_REGION, user)
    council, _ = _event(
        "Harbourview council discussed the balcony membrane complaint and referred it to the envelope consultant.",
        user, kind=Event.Kind.CORE, precision=Precision.MONTH, start=date(2024, 6, 1),
    )
    EventLink.objects.get_or_create(event=council, proceeding=c3)
    if claim := _claim("C3", "A19"):
        ClaimEvent.objects.get_or_create(claim=claim, event=council, defaults={"role": C.CORE})
    if ev901:
        _account(council, user, relation=R.ORIGINAL, party=harbourview, source_text="Council minutes, item 4",
                 wording="Resolution: refer the complaint to the building envelope consultant.", anchor=ev901)
    followup, _ = _event(
        "Lee wrote to Harbourview asking when the consultant would inspect the membrane.", user,
        kind=Event.Kind.CONTEXT, precision=Precision.DAY, start=date(2024, 7, 15),
    )
    EventLink.objects.get_or_create(event=followup, proceeding=c3)
    if claim := _claim("C3", "A19"):
        ClaimEvent.objects.get_or_create(claim=claim, event=followup, defaults={"role": C.LATER_CONTEXT})
    EventRelation.objects.get_or_create(
        from_event=followup, to_event=council, kind=EventRelation.Kind.DEPENDS_ON,
        defaults={"explanation": "The follow-up asks about the referral made at the council meeting.",
                  "created_by": user},
    )
    if harbourview:
        EventRole.objects.get_or_create(event=council, party=harbourview, role=EventRole.Role.ACTOR)
    if lee:
        EventRole.objects.get_or_create(event=followup, party=lee, role=EventRole.Role.AUTHOR)
    out.append("chronology: C3 council minutes and follow-up")
    return out


@transaction.atomic
def remove_synthetic() -> int:
    """Synthetic events, plus anything tying a real event to synthetic proceedings or evidence."""
    count, _ = EventAccount.objects.filter(proceeding__is_synthetic=True).delete()
    n, _ = EventAccount.objects.filter(anchor__version__evidence_item__is_synthetic=True).delete()
    count += n
    n, _ = EventAccount.objects.filter(evidence_use__evidence_item__is_synthetic=True).delete()
    count += n
    n, _ = EventAccount.objects.filter(evidence_use__proceeding__is_synthetic=True).delete()
    count += n
    n, _ = EventRelation.objects.filter(proceeding__is_synthetic=True).delete()
    count += n
    n, _ = EventRelation.objects.filter(sources__anchor__version__evidence_item__is_synthetic=True).delete()
    count += n
    n, _ = EventRelation.objects.filter(
        sources__evidence_use__evidence_item__is_synthetic=True
    ).delete()
    count += n
    n, _ = Event.objects.filter(is_synthetic=True).delete()
    count += n
    n, _ = EventLink.objects.filter(proceeding__is_synthetic=True).delete()
    count += n
    ClaimEvent.objects.filter(claim__proceeding__is_synthetic=True).delete()
    return count
