"""A Word guide laid out as a Notice of Civil Claim (BC Supreme Court Form 1).

It organises what the case already holds into Form 1's parts and marks what the user still has to
write. Guide notes are italic and start with "Guide:"; the checklist at the end lists the gaps. The
prescribed wording of the form is not reproduced: placeholders point the user to the official form.
"""

from __future__ import annotations

import io
from dataclasses import dataclass

import docx
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.opc.constants import RELATIONSHIP_TYPE
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import RGBColor

from caseorg_core.drafts import wordfile

from .content import Form1Content, Party

GUIDE_COLOUR = RGBColor(0x59, 0x59, 0x59)
OFFICIAL_FORMS = "https://www.bclaws.gov.bc.ca/civix/document/id/lc/statreg/168_2009_04"


@dataclass
class AdditionalClaim:
    form_number: int
    response_number: int
    filers: list[str]
    recipients: list[str]
    extra_parties: list[Party]
    extra_role: str
    claim_heading: str
    service_heading: str


def _guide(document, text: str) -> None:
    run = document.add_paragraph().add_run(f"Guide: {text}")
    run.italic = True
    run.font.color.rgb = GUIDE_COLOUR


def _placeholder(document, text: str) -> None:
    document.add_paragraph(f"[{text}]")


def _centred(document, text: str, bold: bool = False) -> None:
    p = document.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.add_run(text).bold = bold


def _style_names(parties, role: str) -> list[str]:
    if not parties:
        return [f"[{role.upper()} — add under People → Parties & groups]"]
    return [p.name + (f", by {p.representative}" if p.representative else "") for p in parties]


def _official_form_link(document, form_number: int) -> None:
    paragraph = document.add_paragraph("Guide: Complete the prescribed wording using ")
    url = f"{OFFICIAL_FORMS}#Form{form_number}"
    link = OxmlElement("w:hyperlink")
    link.set(qn("r:id"), paragraph.part.relate_to(url, RELATIONSHIP_TYPE.HYPERLINK, is_external=True))
    run = paragraph.add_run(f"BC Supreme Court Civil Rules, Appendix A, Form {form_number}")
    run.underline = True
    run.font.color.rgb = RGBColor(0x1F, 0x4E, 0x9A)
    link.append(run._r)
    paragraph._p.append(link)


def build(title: str, c: Form1Content, additional: AdditionalClaim | None = None) -> wordfile.DocxBuilt:
    document = docx.Document()
    props = document.core_properties
    props.title = title[:250]
    props.author = ""
    props.last_modified_by = ""
    props.comments = "Private working draft (Case Organizer)"

    # Heading and style of proceeding.
    right = document.add_paragraph()
    right.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    right.add_run(f"No. {c.file_number or '__________'}\n{c.registry or '__________'} Registry")
    _centred(document, f"In the {c.court}", bold=True)
    _centred(document, "Between")
    for name in _style_names(c.plaintiffs, "plaintiff"):
        _centred(document, name)
    _centred(document, "Plaintiff" if len(c.plaintiffs) <= 1 else "Plaintiffs")
    _centred(document, "and")
    for name in _style_names(c.defendants, "defendant"):
        _centred(document, name)
    _centred(document, "Defendant" if len(c.defendants) <= 1 else "Defendants")
    if additional and additional.extra_parties:
        _centred(document, "and")
        for name in _style_names(additional.extra_parties, additional.extra_role):
            _centred(document, name)
        _centred(document, additional.extra_role)
    document.add_heading(title, level=1)
    if additional:
        document.add_paragraph(f"Filed by: {', '.join(additional.filers) or '[filing parties]'}")
        document.add_paragraph(f"To: {', '.join(additional.recipients) or '[recipients]'}")
        _placeholder(
            document,
            f"Insert Form {additional.form_number}'s prescribed notice and time for responding in Form {additional.response_number}.",
        )
        _official_form_link(document, additional.form_number)
        document.add_heading(additional.claim_heading, level=1)
    else:
        if any(p.proposed for p in c.plaintiffs + c.defendants):
            _guide(document, "parties marked Proposed in the case become Named when the filed copy is recorded.")
        _placeholder(document, "Insert Form 1's notice to the defendants and time for response, as prescribed.")
        document.add_heading("Claim of the plaintiff" + ("s" if len(c.plaintiffs) > 1 else ""), level=1)

    # Part 1: facts, one heading per claim, evidence as a guide underneath.
    document.add_heading("Part 1: Statement of Facts", level=2)
    n = 1
    party_prompt = "The parties and any representative capacity." if additional else "The parties: who each plaintiff and defendant is."
    document.add_paragraph(f"{n}. [{party_prompt}]")
    n += 1
    for term in c.defined_terms:
        document.add_paragraph(f"{n}. {term}.")
        n += 1
    for claim in c.claims:
        document.add_heading(claim.title, level=3)
        _guide(
            document,
            f"{claim.local_id} · brought by {claim.by or 'not chosen'} · against {claim.against or 'not chosen'}.",
        )
        document.add_paragraph(f"{n}. [Material facts for this claim, one fact per paragraph.]")
        n += 1
        if claim.evidence:
            _guide(document, "evidence linked to this claim (remove before filing):")
            for e in claim.evidence:
                parts = [f"{e.label}{' ' + e.locator if e.locator else ''} ({e.direction.lower()})", e.note]
                if e.not_for_court:
                    parts.append("marked not for court: don't rely on it in the pleading")
                para = document.add_paragraph(style="List Bullet")
                run = para.add_run(" — ".join(x for x in parts if x))
                run.italic = True
                run.font.color.rgb = GUIDE_COLOUR

    # Part 2: relief in the Relief sought list's order.
    document.add_heading("Part 2: Relief Sought", level=2)
    if c.relief:
        for i, r in enumerate(c.relief, start=1):
            document.add_paragraph(f"{i}. {r.wording}")
            _guide(document, r.detail)
    else:
        _placeholder(document, "Relief sought: add items under Court case → Details → What is being asked for.")

    # Part 3: legal basis, per claim.
    document.add_heading("Part 3: Legal Basis", level=2)
    if c.claims:
        for i, claim in enumerate(c.claims, start=1):
            document.add_paragraph(f"{i}. [{claim.local_id} · {claim.title}: the cause of action and the law relied on.]")
    else:
        _placeholder(document, "Legal basis for each claim.")

    # Service and signature.
    document.add_paragraph("")
    service_label = additional.service_heading if additional else "Plaintiff's address for service"
    for address in c.service_addresses or ["[address]"]:
        document.add_paragraph(f"{service_label}: {address}")
    document.add_paragraph("Fax number address for service (if any): [ ]")
    document.add_paragraph("E-mail address for service (if any): [ ]")
    if not additional:
        document.add_paragraph("Place of trial: [ ]")
    document.add_paragraph("The address of the registry is: [ ]")
    document.add_paragraph("Date: [ ]")
    if additional:
        document.add_paragraph("Signature of [ ] filing party [ ] lawyer for filing parties: ____________________")
        document.add_paragraph("Printed name: [ ]")
        _placeholder(document, f"Add the Rule 7-1(1) notice prescribed in Form {additional.form_number}.")
    else:
        document.add_paragraph("Signature of [ ] plaintiff [ ] lawyer for plaintiff(s): ____________________")
        _placeholder(document, "Add the remaining parts of Form 1 (Rule 7-1(1) notice, endorsements, Appendix) as prescribed.")

    # Checklist: everything the case is still missing.
    document.add_heading("Checklist before filing (remove this section)", level=2)
    if c.gaps:
        for g in c.gaps:
            document.add_paragraph(g, style="List Bullet")
    else:
        document.add_paragraph("Nothing missing from the case's records. Write the bracketed parts and remove the guide notes.")

    buf = io.BytesIO()
    document.save(buf)
    data = buf.getvalue()
    return wordfile.DocxBuilt(data=data, text=wordfile.extract_text(data))
