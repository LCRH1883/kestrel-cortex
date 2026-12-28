"""Synthetic key events, source origins and gaps."""

from __future__ import annotations

from caseorg_core.cases.models import ClaimIssue, Proceeding

from .models import (
    FactualProposition, InferenceStep, KeyEventReview, PremiseGroup, SourceOriginGroup, SourceOriginMember,
)
from .seed_common import A12_ELEMENTS, D, R, _date, _link, _party, _position, _prop, _relation, _timeline_event
from .seed_reasoning import _group, _proof_doc, _proof_use, _step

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
    forward = _relabel(EvidenceItem.objects.get(proceeding=c1, label=res.label), "EV-0094")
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
    reply = _relabel(EvidenceItem.objects.get(proceeding=c1, label=res.label), "EV-0097")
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
