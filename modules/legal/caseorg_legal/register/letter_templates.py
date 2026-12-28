"""Starter letter templates, placeholder expansion, and formatted Word (.docx) letter rendering."""

from __future__ import annotations

from datetime import date
import io
import re

from django.db.models import Q
import docx
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor

from caseorg_core.cases.merge_models import kept_id
from caseorg_core.cases.models import Party, PartyGroup, Proceeding, ProceedingParty
from caseorg_core.cases.parties import group_members
from caseorg_core.cases.roles import shown

from .correspondence_models import (
    CorrespondenceClassification,
    DeliveryMethod,
    LetterTemplate,
)

STARTER_TEMPLATES: list[dict] = [
    {
        "code": "tpl_opposing_counsel_general",
        "name": "Formal Letter to Opposing Counsel",
        "audience": LetterTemplate.Audience.OPPOSING_COUNSEL,
        "default_classification": CorrespondenceClassification.NONE,
        "default_delivery_method": DeliveryMethod.EMAIL,
        "subject_template": "{{case_title}} — {{subject}}",
        "body_template": (
            "Dear {{recipient_salutation}},\n\n"
            "We write regarding the above-noted proceeding.\n\n"
            "[State the purpose of this correspondence, key facts, and any timeline or response requested.]\n\n"
            "Please advise of your client's position by [date].\n\n"
            "Yours truly,\n\n"
            "{{sender_name}}"
        ),
        "notes": "General counsel-to-counsel letter for scheduling, disclosure, or procedural matters.",
    },
    {
        "code": "tpl_opposing_party_notice",
        "name": "Formal Notice / Demand Letter to Opposing Party or Group",
        "audience": LetterTemplate.Audience.OPPOSING_PARTY,
        "default_classification": CorrespondenceClassification.EVIDENCE,
        "default_delivery_method": DeliveryMethod.LETTER,
        "subject_template": "Formal Notice — {{case_title}}",
        "body_template": (
            "Dear {{recipient_salutation}},\n\n"
            "This letter is formal notice regarding {{case_title}} (Court File No. {{court_file}}).\n\n"
            "[Set out the notice, demand, or required action clearly with relevant dates.]\n\n"
            "Please confirm receipt and provide your written response no later than [date].\n\n"
            "Sincerely,\n\n"
            "{{sender_name}}"
        ),
        "notes": "Suitable when addressing an unrepresented party or a whole party group (e.g. Defendants).",
    },
    {
        "code": "tpl_without_prejudice_settlement",
        "name": "Without Prejudice Settlement Proposal",
        "audience": LetterTemplate.Audience.OPPOSING_COUNSEL,
        "default_classification": CorrespondenceClassification.WITHOUT_PREJUDICE,
        "default_delivery_method": DeliveryMethod.EMAIL,
        "subject_template": "WITHOUT PREJUDICE — Settlement Proposal — {{case_title}}",
        "body_template": (
            "Dear {{recipient_salutation}},\n\n"
            "This letter is sent strictly on a without prejudice basis for the purpose of exploring resolution "
            "of {{case_title}} and may not be put before the Court except as permitted by law on costs.\n\n"
            "[Outline proposed settlement terms, payment/undertakings, release scope, and expiry date.]\n\n"
            "This proposal remains open for acceptance until [date and time].\n\n"
            "Yours truly,\n\n"
            "{{sender_name}}"
        ),
        "notes": "Automatically carries a WITHOUT PREJUDICE header banner when exported to Word.",
    },
    {
        "code": "tpl_witness_inquiry",
        "name": "Witness Inquiry & Statement Request",
        "audience": LetterTemplate.Audience.WITNESS,
        "default_classification": CorrespondenceClassification.NONE,
        "default_delivery_method": DeliveryMethod.EMAIL,
        "subject_template": "Request to Speak Regarding {{case_title}}",
        "body_template": (
            "Dear {{recipient_salutation}},\n\n"
            "I am writing in connection with {{case_title}}.\n\n"
            "We understand that you may have direct knowledge of events relevant to this matter, specifically "
            "[briefly describe topic or timeframe]. We would be grateful for an opportunity to speak with you "
            "at your convenience and, if appropriate, review your recollection.\n\n"
            "Please let us know a few dates and times that work for a brief call or meeting.\n\n"
            "Thank you for your time and assistance.\n\n"
            "Sincerely,\n\n"
            "{{sender_name}}"
        ),
        "notes": "Polite initial outreach to a fact witness.",
    },
    {
        "code": "tpl_expert_instruction",
        "name": "Expert Instruction & Opinion Request",
        "audience": LetterTemplate.Audience.EXPERT,
        "default_classification": CorrespondenceClassification.PRIVILEGED,
        "default_delivery_method": DeliveryMethod.EMAIL,
        "subject_template": "Confidential Expert Inquiry — {{case_title}}",
        "body_template": (
            "Dear {{recipient_salutation}},\n\n"
            "We write on a confidential basis to inquire about your availability and potential conflicts "
            "to provide an independent opinion in {{case_title}}.\n\n"
            "1. Background & Issues:\n[Summarize the technical/specialized questions to be addressed.]\n\n"
            "2. Timeline:\n[Indicate anticipated report and trial dates.]\n\n"
            "Please let us know whether you are conflict-free and available to discuss scope and retainer terms.\n\n"
            "Sincerely,\n\n"
            "{{sender_name}}"
        ),
        "notes": "Marked Privileged by default while exploring expert retention.",
    },
    {
        "code": "tpl_third_party_records",
        "name": "Third-Party / Custodian Records Request",
        "audience": LetterTemplate.Audience.CUSTODIAN,
        "default_classification": CorrespondenceClassification.NONE,
        "default_delivery_method": DeliveryMethod.LETTER,
        "subject_template": "Request for Records — {{case_title}}",
        "body_template": (
            "Dear {{recipient_salutation}},\n\n"
            "We write to request copies of the following records in your possession or control relating to "
            "{{case_title}}:\n\n"
            "- [Describe records, date range, and account/file reference]\n\n"
            "Please advise of any copying or administrative fee in advance and let us know when the records "
            "will be available.\n\n"
            "Thank you for your assistance.\n\n"
            "Sincerely,\n\n"
            "{{sender_name}}"
        ),
        "notes": "For banks, employers, clinics, agencies, or other third-party custodians.",
    },
    {
        "code": "tpl_client_privileged_update",
        "name": "Privileged Update Letter to Client / Co-Party",
        "audience": LetterTemplate.Audience.CLIENT,
        "default_classification": CorrespondenceClassification.PRIVILEGED,
        "default_delivery_method": DeliveryMethod.EMAIL,
        "subject_template": "PRIVILEGED & CONFIDENTIAL — Case Update — {{case_title}}",
        "body_template": (
            "Dear {{recipient_salutation}},\n\n"
            "Please treat this letter as strictly privileged and confidential. Do not forward or share it with "
            "any third party.\n\n"
            "Summary of recent developments:\n[Summarize key updates, filings, or correspondence.]\n\n"
            "Next steps and decisions needed:\n[List action items and deadlines.]\n\n"
            "Kind regards,\n\n"
            "{{sender_name}}"
        ),
        "notes": "Carries a PRIVILEGED & CONFIDENTIAL banner when downloaded as Word.",
    },
    {
        "code": "tpl_service_delivery_cover",
        "name": "Delivery / Service Cover Letter",
        "audience": LetterTemplate.Audience.OPPOSING_COUNSEL,
        "default_classification": CorrespondenceClassification.EVIDENCE,
        "default_delivery_method": DeliveryMethod.EMAIL,
        "subject_template": "Service / Delivery of Documents — {{case_title}}",
        "body_template": (
            "Dear {{recipient_salutation}},\n\n"
            "Please find enclosed/attached for service and your records the following document(s) in "
            "{{case_title}} (Court File No. {{court_file}}):\n\n"
            "- [Document title and date]\n\n"
            "Kindly confirm receipt by return email.\n\n"
            "Yours truly,\n\n"
            "{{sender_name}}"
        ),
        "notes": "Cover letter for serving pleadings, lists of documents, or affidavits.",
    },
]


def ensure_letter_templates() -> None:
    """Idempotently seed built-in starter letter templates."""
    existing = set(
        LetterTemplate.objects.filter(is_system=True).exclude(code="").values_list("code", flat=True)
    )
    to_create = []
    for tpl in STARTER_TEMPLATES:
        if tpl["code"] in existing:
            continue
        to_create.append(
            LetterTemplate(
                code=tpl["code"],
                name=tpl["name"],
                audience=tpl["audience"],
                default_classification=tpl["default_classification"],
                default_delivery_method=tpl["default_delivery_method"],
                subject_template=tpl["subject_template"],
                body_template=tpl["body_template"],
                notes=tpl["notes"],
                is_system=True,
            )
        )
    if to_create:
        LetterTemplate.objects.bulk_create(to_create)


CLASSIFICATION_BANNERS: dict[str, str] = {
    CorrespondenceClassification.PRIVILEGED: "PRIVILEGED & CONFIDENTIAL",
    CorrespondenceClassification.WITHOUT_PREJUDICE: "WITHOUT PREJUDICE — SETTLEMENT COMMUNICATION",
    CorrespondenceClassification.CONFIDENTIAL: "CONFIDENTIAL",
}

DELIVERY_LABELS: dict[str, str] = dict(DeliveryMethod.choices)


def party_contact_info(party: Party) -> tuple[str, str]:
    """Return (primary_email, primary_address_text) for a Party."""
    email = ""
    ident = (
        party.identifiers.filter(kind="email")
        .order_by("id")
        .values_list("value", flat=True)
        .first()
    )
    if ident:
        email = ident.strip()

    addr_obj = (
        party.addresses.filter(valid_to__isnull=True).order_by("-id").first()
        or party.addresses.order_by("-id").first()
    )
    address = ""
    if addr_obj is not None:
        parts = [
            addr_obj.line1,
            addr_obj.line2,
            ", ".join(p for p in (addr_obj.city, addr_obj.region, addr_obj.postal_code) if p),
            addr_obj.country,
        ]
        address = "\n".join(p.strip() for p in parts if p and p.strip())
    return email, address


def party_entry(role: ProceedingParty, own: ProceedingParty, typed: str) -> tuple[ProceedingParty, str]:
    """(the role, the name) for a party in a letter's From, To or Cc. ``own``: the kept person's role, when the records of
    two were merged (``cases.roles``). It replaces the merged one's own name, never one typed for this letter."""
    if own.pk != role.pk and typed in (role.party.display_name, role.party.name):
        typed = ""
    return own, typed or own.party.display_name


def person_entry(person_id: int, typed: str) -> tuple[int, str]:
    """``party_entry`` for a person who is not a party to the claim."""
    own = kept_id(person_id)
    if own != person_id and Party.objects.filter(Q(name=typed) | Q(short_name=typed), pk=person_id).exists():
        typed = ""
    return own, typed


def expand_participant_display(proceeding: Proceeding, entry: dict) -> dict:
    """Return enriched display info for one From/To/Cc entry (expanding group members if kind == 'group').
    ``as_written``: from a letter signed, sent or received, so the name in it stays."""
    kind = entry.get("kind") or "custom"
    name = (entry.get("name") or "").strip()
    email = (entry.get("email") or "").strip()
    address = (entry.get("address") or "").strip()
    role_label = (entry.get("role_label") or "").strip()
    members: list[dict] = []

    if kind == "group" and entry.get("id"):
        grp = PartyGroup.objects.filter(proceeding=proceeding, id=entry["id"]).first()
        if grp:
            name = name or grp.name
            for pp in group_members(grp):
                m_email, m_addr = party_contact_info(pp.party)
                members.append({
                    "name": pp.party.display_name,
                    "email": m_email,
                    "address": m_addr,
                    "role_label": pp.get_role_display(),
                })
    elif kind == "party" and entry.get("id"):
        pp = proceeding.parties.select_related("party").filter(id=entry["id"]).first()
        if pp:
            if not (name and entry.get("as_written")):
                pp, name = party_entry(pp, shown(pp), name)
            role_label = role_label or pp.get_role_display()
            p_email, p_addr = party_contact_info(pp.party)
            email = email or p_email
            address = address or p_addr
    elif kind == "person" and entry.get("id"):
        from caseorg_core.cases import case_people

        own, current = person_entry(int(entry["id"]), name)
        name = name if entry.get("as_written") else current
        entry = {**entry, "id": own}
        if own in case_people.party_ids(proceeding):
            p = Party.objects.filter(id=entry["id"]).first()
            if p:
                name = name or p.display_name
                p_email, p_addr = party_contact_info(p)
                email = email or p_email
                address = address or p_addr

    return {
        "kind": kind,
        "id": entry.get("id"),
        "name": name,
        "role_label": role_label,
        "email": email,
        "address": address,
        "members": members,
    }


_PLACEHOLDER_RE = re.compile(r"\{\{\s*([a-zA-Z0-9_]+)\s*\}\}")


def build_template_context(
    proceeding: Proceeding,
    *,
    from_entries: list[dict] | None = None,
    to_entries: list[dict] | None = None,
    cc_entries: list[dict] | None = None,
    subject: str = "",
    delivery_method: str = DeliveryMethod.LETTER,
    classification: str = CorrespondenceClassification.NONE,
    classification_label: str = "",
    letter_date: date | None = None,
) -> dict[str, str]:
    senders = [expand_participant_display(proceeding, e) for e in (from_entries or [])]
    recipients = [expand_participant_display(proceeding, e) for e in (to_entries or [])]
    ccs = [expand_participant_display(proceeding, e) for e in (cc_entries or [])]

    sender_name = ", ".join(s["name"] for s in senders if s["name"]) or "[Sender Name]"
    sender_email = ", ".join(s["email"] for s in senders if s["email"])
    sender_address = next((s["address"] for s in senders if s["address"]), "")

    recip_names_list = [r["name"] for r in recipients if r["name"]]
    recipient_name = recip_names_list[0] if recip_names_list else "[Recipient]"
    recipient_names = ", ".join(recip_names_list) or "[Recipient]"
    if len(recip_names_list) == 1:
        recipient_salutation = recip_names_list[0]
    elif len(recip_names_list) > 1:
        recipient_salutation = " and ".join(recip_names_list) if len(recip_names_list) == 2 else "Parties"
    else:
        recipient_salutation = "Sir / Madam"

    recipient_email = ", ".join(
        e for r in recipients for e in ([r["email"]] if r["email"] else [m["email"] for m in r["members"] if m["email"]])
    )
    recipient_address = next((r["address"] for r in recipients if r["address"]), "")
    cc_names = ", ".join(c["name"] for c in ccs if c["name"])

    banner = CLASSIFICATION_BANNERS.get(classification, "")
    if not banner and classification == CorrespondenceClassification.OTHER and classification_label.strip():
        banner = classification_label.strip().upper()

    d = letter_date or date.today()
    return {
        "date": d.strftime("%B %d, %Y").replace(" 0", " "),
        "case_title": proceeding.title or proceeding.code,
        "case_code": proceeding.code,
        "court_name": proceeding.court or "",
        "court_registry": proceeding.registry or "",
        "court_file": proceeding.court_file_number or "[File No.]",
        "court_file_number": proceeding.court_file_number or "[File No.]",
        "sender_name": sender_name,
        "sender_email": sender_email,
        "sender_address": sender_address,
        "recipient_name": recipient_name,
        "recipient_names": recipient_names,
        "recipient_salutation": recipient_salutation,
        "recipient_email": recipient_email,
        "recipient_address": recipient_address,
        "cc_names": cc_names,
        "delivery_method": DELIVERY_LABELS.get(delivery_method, delivery_method or "Letter"),
        "subject": subject or "[Subject]",
        "classification_banner": banner,
    }


def substitute_placeholders(template_text: str, ctx: dict[str, str]) -> str:
    if not template_text:
        return ""
    return _PLACEHOLDER_RE.sub(lambda m: ctx.get(m.group(1), m.group(0)), template_text)


def _add_bottom_border(paragraph) -> None:
    p_pr = paragraph._p.get_or_add_pPr()
    p_bdr = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    bottom.set(qn("w:val"), "single")
    bottom.set(qn("w:sz"), "6")
    bottom.set(qn("w:space"), "4")
    bottom.set(qn("w:color"), "888888")
    p_bdr.append(bottom)
    p_pr.append(p_bdr)


def render_letter_docx(
    proceeding: Proceeding,
    *,
    subject: str,
    body_text: str,
    from_entries: list[dict] | None = None,
    to_entries: list[dict] | None = None,
    cc_entries: list[dict] | None = None,
    delivery_method: str = DeliveryMethod.LETTER,
    classification: str = CorrespondenceClassification.NONE,
    classification_label: str = "",
    letter_date: date | None = None,
) -> bytes:
    """Render a clean, print-ready Word (.docx) letter with banners, addresses, Re: line, and body."""
    ctx = build_template_context(
        proceeding,
        from_entries=from_entries,
        to_entries=to_entries,
        cc_entries=cc_entries,
        subject=subject,
        delivery_method=delivery_method,
        classification=classification,
        classification_label=classification_label,
        letter_date=letter_date,
    )
    rendered_subject = substitute_placeholders(subject, ctx)
    rendered_body = substitute_placeholders(body_text, ctx)

    senders = [expand_participant_display(proceeding, e) for e in (from_entries or [])]
    recipients = [expand_participant_display(proceeding, e) for e in (to_entries or [])]
    ccs = [expand_participant_display(proceeding, e) for e in (cc_entries or [])]

    doc = docx.Document()
    for section in doc.sections:
        section.top_margin = Inches(0.85)
        section.bottom_margin = Inches(0.85)
        section.left_margin = Inches(1.0)
        section.right_margin = Inches(1.0)

    normal = doc.styles["Normal"]
    normal.font.name = "Calibri"
    normal.font.size = Pt(11)

    # Classification banner (e.g. WITHOUT PREJUDICE / PRIVILEGED & CONFIDENTIAL)
    if ctx["classification_banner"]:
        bp = doc.add_paragraph()
        bp.alignment = WD_ALIGN_PARAGRAPH.CENTER
        bp.paragraph_format.space_after = Pt(10)
        run = bp.add_run(ctx["classification_banner"])
        run.bold = True
        run.font.size = Pt(11)
        run.font.color.rgb = RGBColor(0x99, 0x1B, 0x1B)

    # Sender letterhead block
    if senders:
        for s in senders:
            if not s["name"]:
                continue
            sp = doc.add_paragraph()
            sp.paragraph_format.space_after = Pt(2)
            r = sp.add_run(s["name"])
            r.bold = True
            if s["address"]:
                for line in s["address"].splitlines():
                    ap = doc.add_paragraph(line)
                    ap.paragraph_format.space_after = Pt(1)
            if s["email"]:
                ep = doc.add_paragraph(s["email"])
                ep.paragraph_format.space_after = Pt(6)

    # Date & delivery line
    dp = doc.add_paragraph()
    dp.paragraph_format.space_before = Pt(6)
    dp.paragraph_format.space_after = Pt(2)
    dp.add_run(ctx["date"])

    vp = doc.add_paragraph()
    vp.paragraph_format.space_after = Pt(10)
    vr = vp.add_run(f"VIA {ctx['delivery_method'].upper()}")
    vr.bold = True
    vr.font.size = Pt(10)

    # TO block (supports party groups with expanded member list + individuals)
    if recipients:
        tp_head = doc.add_paragraph()
        tp_head.paragraph_format.space_after = Pt(2)
        tr = tp_head.add_run("TO:")
        tr.bold = True
        for r in recipients:
            if not r["name"]:
                continue
            line_text = r["name"]
            if r["role_label"] and r["kind"] != "group":
                line_text = f"{line_text} ({r['role_label']})"
            rp = doc.add_paragraph(line_text)
            rp.paragraph_format.space_after = Pt(1)
            if r["address"]:
                for line in r["address"].splitlines():
                    ap = doc.add_paragraph(line)
                    ap.paragraph_format.space_after = Pt(1)
            if r["email"]:
                ep = doc.add_paragraph(f"Email: {r['email']}")
                ep.paragraph_format.space_after = Pt(2)
            if r["members"]:
                for m in r["members"]:
                    member_line = f"  • {m['name']}"
                    if m["email"]:
                        member_line += f" <{m['email']}>"
                    mp = doc.add_paragraph(member_line)
                    mp.paragraph_format.space_after = Pt(1)
                    if m["address"]:
                        for aline in m["address"].splitlines():
                            amp = doc.add_paragraph(f"      {aline}")
                            amp.paragraph_format.space_after = Pt(0)

    # CC block
    if ccs:
        cc_names = ", ".join(
            f"{c['name']} <{c['email']}>" if c["email"] else c["name"]
            for c in ccs
            if c["name"]
        )
        if cc_names:
            cp = doc.add_paragraph()
            cp.paragraph_format.space_before = Pt(4)
            cp.paragraph_format.space_after = Pt(6)
            cr = cp.add_run("CC: ")
            cr.bold = True
            cp.add_run(cc_names)

    # RE: block (case style, file number, subject)
    re_p = doc.add_paragraph()
    re_p.paragraph_format.space_before = Pt(8)
    re_p.paragraph_format.space_after = Pt(10)
    re_lbl = re_p.add_run("RE:  ")
    re_lbl.bold = True
    re_lines = []
    if rendered_subject:
        re_lines.append(rendered_subject)
    case_line_parts = [p for p in (proceeding.title, proceeding.court, proceeding.registry) if p]
    if proceeding.court_file_number:
        case_line_parts.append(f"Court File No. {proceeding.court_file_number}")
    if case_line_parts:
        case_line = " — ".join(case_line_parts)
        if case_line not in rendered_subject:
            re_lines.append(case_line)
    re_val = re_p.add_run("\n      ".join(re_lines) if re_lines else proceeding.code)
    re_val.bold = True
    _add_bottom_border(re_p)

    # Body paragraphs (preserve blank-line paragraph breaks and single line breaks)
    blocks = re.split(r"\n\s*\n", rendered_body.strip()) if rendered_body.strip() else [""]
    for block in blocks:
        bp = doc.add_paragraph()
        bp.paragraph_format.space_after = Pt(8)
        lines = block.splitlines()
        for idx, line in enumerate(lines):
            if idx > 0:
                bp.add_run().add_break()
            bp.add_run(line)

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()
