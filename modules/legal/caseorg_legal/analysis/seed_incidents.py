"""Synthetic incident workspace and timeline: C1 INC-3 and events with every kind of date."""

from __future__ import annotations

from caseorg_core.cases.models import ClaimIssue, Proceeding

from .models import IncidentEvent
from .seed_common import _date, _incident, _timeline_event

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
