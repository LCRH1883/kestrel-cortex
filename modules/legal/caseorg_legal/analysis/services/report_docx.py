"""Word (.docx) reports, built with python-docx from frozen report data.

Each section's header carries the header line and the audience stamp, so every page is marked. A cite is a real
hyperlink (relative, to the document's path inside the report pack) when "link each cite" is on.
"""

from __future__ import annotations

import io
from datetime import datetime

import docx
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.opc.constants import RELATIONSHIP_TYPE
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor

from .report_render import COLUMN_LABELS, cell, cites, page_header, rows_by_n

CREATOR = "Case Organizer"


def _hyperlink(paragraph, text: str, url: str) -> None:
    part = paragraph.part
    r_id = part.relate_to(url, RELATIONSHIP_TYPE.HYPERLINK, is_external=True)
    link = OxmlElement("w:hyperlink")
    link.set(qn("r:id"), r_id)
    run = OxmlElement("w:r")
    props = OxmlElement("w:rPr")
    style = OxmlElement("w:rStyle")
    style.set(qn("w:val"), "Hyperlink")
    props.append(style)
    color = OxmlElement("w:color")
    color.set(qn("w:val"), "1F4E9A")
    props.append(color)
    underline = OxmlElement("w:u")
    underline.set(qn("w:val"), "single")
    props.append(underline)
    run.append(props)
    t = OxmlElement("w:t")
    t.text = text
    t.set(qn("xml:space"), "preserve")
    run.append(t)
    link.append(run)
    paragraph._p.append(link)


def _add_cites(paragraph, data: dict, refs: list[str]) -> None:
    for k, (label, quote, link) in enumerate(cites(data, refs)):
        paragraph.add_run("; " if k else " ")
        if link:
            _hyperlink(paragraph, label, link)
        else:
            paragraph.add_run(label).underline = True
        if quote:
            paragraph.add_run(f" (“{quote}”)")


def _event_para(doc, data: dict, row: dict, *, number: int | None = None):
    p = doc.add_paragraph()
    if number is not None:
        p.add_run(f"{number}. ")
    p.add_run(f"{row['date_label']}.").bold = True
    p.add_run(f" {row['description']}")
    _add_cites(p, data, row.get("sources") or [])
    if row.get("dispute"):
        p.add_run(f" {row['dispute']}.").italic = True
    for note in row.get("notes") or []:
        p.add_run(f" Note: {note}").italic = True
    return p


def _italic(doc, text: str):
    p = doc.add_paragraph()
    if text:
        p.add_run(text).italic = True
    return p


def _new(data: dict):
    doc = docx.Document()
    doc.core_properties.author = CREATOR
    doc.core_properties.title = data.get("title") or ""
    try:
        doc.core_properties.created = datetime.fromisoformat(data["frozen_at"].replace("Z", "+00:00"))
    except (KeyError, ValueError):
        pass
    style = doc.styles["Normal"]
    style.font.name = "Calibri"
    style.font.size = Pt(11)
    for section in doc.sections:
        hp = section.header.paragraphs[0]
        hp.text = page_header(data)
        hp.alignment = WD_ALIGN_PARAGRAPH.CENTER
        for run in hp.runs:
            run.font.size = Pt(9)
            run.font.color.rgb = RGBColor(0x63, 0x6B, 0x78)
        fp = section.footer.paragraphs[0]
        fp.text = f"{data['proceeding']['code']} · {data.get('kind_label', '')} · {data['frozen_at'][:10]}"
        fp.alignment = WD_ALIGN_PARAGRAPH.CENTER
        for run in fp.runs:
            run.font.size = Pt(8)
    doc.add_heading(data.get("title") or "", level=1)
    meta = doc.add_paragraph()
    meta.add_run(f"{data['proceeding']['code']} {data['proceeding']['title']}".strip()).bold = True
    meta.add_run("\n" + "; ".join(data.get("filters") or []))
    _italic(doc, data.get("notice") or "")
    return doc


def _table(doc, headers: list[str], rows: list[list[str]]):
    table = doc.add_table(rows=1, cols=len(headers))
    table.style = "Table Grid"
    for i, h in enumerate(headers):
        c = table.rows[0].cells[i]
        c.text = h
        for run in c.paragraphs[0].runs:
            run.bold = True
    # Repeat the heading row on every page.
    tr_pr = table.rows[0]._tr.get_or_add_trPr()
    head = OxmlElement("w:tblHeader")
    head.set(qn("w:val"), "true")
    tr_pr.append(head)
    for values in rows:
        cells = table.add_row().cells
        for i, v in enumerate(values):
            cells[i].text = str(v or "")
    return table


def _events_by_issue(doc, data):
    by_n = rows_by_n(data)
    for issue in data.get("issues") or []:
        doc.add_heading(f"{issue['local_id']} {issue['title']}".strip(), level=2)
        if not issue["rows"]:
            _italic(doc, "No events.")
        for n in issue["rows"]:
            _event_para(doc, data, by_n[n], number=n)


def _detailed(doc, data):
    for row in data.get("rows") or []:
        doc.add_heading(f"{row['n']}. {row['date_label']}", level=3)
        doc.add_paragraph(row["description"])
        facts = []
        if row.get("kind"):
            facts.append(f"Kind: {row['kind']}")
        if row.get("issues"):
            facts.append("Issues: " + ", ".join(row["issues"]))
        if row.get("people"):
            facts.append("People: " + ", ".join(f"{p['name']} ({p['role']})" for p in row["people"]))
        if row.get("dispute"):
            facts.append(row["dispute"])
        if row.get("tags"):
            facts.append("Tags: " + ", ".join(row["tags"]))
        if facts:
            doc.add_paragraph(" · ".join(facts))
        if row.get("sources"):
            p = doc.add_paragraph("Sources:")
            _add_cites(p, data, row["sources"])
        for note in row.get("notes") or []:
            _italic(doc, f"Note: {note}")


def _chronology_table(doc, data):
    cols = (data.get("options") or {}).get("columns") or ["date", "event", "sources"]
    table = _table(doc, [COLUMN_LABELS[c] for c in cols], [])
    for row in data.get("rows") or []:
        cells = table.add_row().cells
        for i, c in enumerate(cols):
            if c == "sources" and (data.get("options") or {}).get("link_cites"):
                _add_cites(cells[i].paragraphs[0], data, row.get("sources") or [])
            else:
                cells[i].text = cell(data, row, c)


def _people(doc, data):
    by_n = rows_by_n(data)
    for person in data.get("people") or []:
        doc.add_heading(person["name"], level=2)
        _italic(doc, ", ".join(person["roles"]))
        for n in person["rows"]:
            _event_para(doc, data, by_n[n], number=n)


def _documents(doc, data):
    _table(doc, ["Document", "Title", "Case labels", "Pages cited", "Events"], [
        [d["evidence_label"], d["title"], ", ".join(d["case_labels"]), ", ".join(d["pages"]),
         ", ".join(str(n) for n in d["events"])]
        for d in data.get("documents") or []
    ])


def _exhibits(doc, data):
    _table(doc, ["Exhibit", "Document", "Title", "Hearing", "Status", "Date"], [
        [e["designation"], e["evidence_label"], e["title"], e["hearing"], e["status"], e["date"]]
        for e in data.get("exhibits") or []
    ])


def _things(doc, data):
    by_n = rows_by_n(data)
    if not data.get("things"):
        _italic(doc, "No place or thing is linked to these events.")
    for thing in data.get("things") or []:
        doc.add_heading(thing["name"], level=2)
        about = [thing["kind_label"]]
        if thing["aliases"]:
            about.append("also called " + ", ".join(thing["aliases"]))
        if thing["address"]:
            about.append(thing["address"])
        _italic(doc, " · ".join(about))
        if thing.get("notes"):
            _italic(doc, f"Note: {thing['notes']}")
        for e in thing["events"]:
            p = _event_para(doc, data, by_n[e["n"]], number=e["n"])
            p.add_run(f" ({', '.join(e['involvement'])})").italic = True


def _excerpts(doc, data):
    if not data.get("witnesses"):
        _italic(doc, "No excerpts match.")
    for group in data.get("witnesses") or []:
        doc.add_heading(group["witness"], level=2)
        for x in group["excerpts"]:
            p = doc.add_paragraph()
            p.add_run(x["cite"]).bold = True
            p.add_run(f" · {x['side']}")
            if x["issues"]:
                p.add_run(f" · issues {', '.join(x['issues'])}")
            if x.get("note"):
                p.add_run(f" · Note: {x['note']}").italic = True
            if x["text"]:
                q = doc.add_paragraph(x["text"])
                q.paragraph_format.left_indent = Pt(18)


BODIES = {
    "events_by_issue": _events_by_issue,
    "detailed_chronology": _detailed,
    "chronology_table": _chronology_table,
    "people_with_events": _people,
    "document_list": _documents,
    "exhibit_list": _exhibits,
    "places_and_things": _things,
    "transcript_excerpts": _excerpts,
}


def render(data: dict) -> bytes:
    doc = _new(data)
    BODIES[data["kind"]](doc, data)
    if not data.get("rows") and data["kind"] != "transcript_excerpts":
        _italic(doc, "No events match.")
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()
