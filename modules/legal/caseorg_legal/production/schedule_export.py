"""Word and PDF copies of an approved privilege list, laid out like BC Form 22 Part 4.

Only the approved snapshot is printed: item number, date, description, grounds and the date an item was added in
a later version. Evidence labels, file names, private reasons and restriction details are never printed. Every
page says "DRAFT — not filed or served": the app never files or serves anything.

The PDF is the Word copy rendered by LibreOffice. Without LibreOffice a plain PDF is drawn instead (fpdf2, as the
drafts export does); it is marked UNVERIFIED on every page and in its file name, because nobody has checked that it
matches the Word copy.
"""

from __future__ import annotations

import io
from dataclasses import dataclass

import docx
from docx.enum.section import WD_ORIENT
from docx.shared import Pt
from fpdf import XPos, YPos

from caseorg_core import audit
from caseorg_core.chats.services.pdf_base import ChatPdf
from caseorg_core.drafts import wordfile

from .models import PrivilegeSchedule
from .schedule import ScheduleError

HEADER = "DRAFT — not filed or served"
TITLE = "Part 4: Documents for which privilege from production is claimed"
COLUMNS = ("Item", "Date", "Description of document", "Grounds for claiming privilege", "Date listed")
UNVERIFIED = "UNVERIFIED PDF: LibreOffice was not available. Check it against the Word copy before relying on it."
AUDIT_SCHEDULE_EXPORTED = "production.privilege_schedule_exported"


@dataclass
class ScheduleFile:
    content: bytes
    filename: str
    media_type: str
    verified: bool = True


def _approved(schedule: PrivilegeSchedule) -> dict:
    if not schedule.is_approved or not schedule.snapshot:
        raise ScheduleError("Approve this version (“I have checked this list”) before exporting it.")
    return schedule.snapshot


def _date(value: str | None) -> str:
    return value or "Undated"


def build_docx(schedule: PrivilegeSchedule) -> bytes:
    snap = _approved(schedule)
    proceeding = schedule.proceeding
    document = docx.Document()
    props = document.core_properties
    props.title = f"Draft privilege list, version {snap['version']}"
    props.author = ""
    props.last_modified_by = ""
    props.comments = HEADER
    section = document.sections[0]
    section.orientation = WD_ORIENT.LANDSCAPE
    section.page_width, section.page_height = section.page_height, section.page_width
    header = section.header.paragraphs[0]
    header.text = HEADER
    header.runs[0].bold = True
    banner = document.add_paragraph()
    banner.add_run(HEADER).bold = True
    if proceeding.court_file_number:
        document.add_paragraph(f"Court file no. {proceeding.court_file_number}")
    if proceeding.title:
        document.add_paragraph(proceeding.title)
    document.add_heading(TITLE, level=1)
    document.add_paragraph(f"Version {snap['version']}. Prepared with Cortex Case for checking; it is not a filed "
                           "or served document.")
    table = document.add_table(rows=1, cols=len(COLUMNS))
    table.style = "Table Grid"
    for cell, text in zip(table.rows[0].cells, COLUMNS):
        cell.text = ""
        cell.paragraphs[0].add_run(text).bold = True
    for row in snap["rows"]:
        cells = table.add_row().cells
        values = (str(row["doc_number"]), _date(row["doc_date"]), row["description"], row["grounds"],
                  row["listed_on"] or "")
        for cell, text in zip(cells, values):
            cell.text = text
    if not snap["rows"]:
        document.add_paragraph("No documents are listed.")
    for p in document.paragraphs:
        for r in p.runs:
            r.font.size = Pt(11)
    buf = io.BytesIO()
    document.save(buf)
    return buf.getvalue()


def _name(schedule: PrivilegeSchedule, ext: str, suffix: str = "") -> str:
    return f"DRAFT-privilege-list-{schedule.proceeding.code}-v{schedule.number}{suffix}.{ext}"


class _ListPdf(ChatPdf):
    def header(self) -> None:
        self.set_font(self.body, "B", 9)
        self.multi_cell(0, 5, f"{HEADER}\n{UNVERIFIED}", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.ln(2)


def build_unverified_pdf(schedule: PrivilegeSchedule) -> bytes:
    """The same content as the Word copy, drawn without LibreOffice; every page says it is unverified."""
    snap = _approved(schedule)
    proceeding = schedule.proceeding
    pdf = _ListPdf(orientation="L")
    pdf.set_title(f"Draft privilege list, version {snap['version']} (unverified)")
    pdf.add_page()
    pdf.set_font(pdf.body, "", 10)
    for line in (f"Court file no. {proceeding.court_file_number}" if proceeding.court_file_number else "",
                 proceeding.title or ""):
        if line:
            pdf.multi_cell(0, 5, pdf.clean(line), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_font(pdf.body, "B", 12)
    pdf.multi_cell(0, 7, TITLE, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_font(pdf.body, "", 10)
    pdf.multi_cell(0, 5, f"Version {snap['version']}. Prepared with Cortex Case for checking; it is not a filed or "
                         "served document.", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(2)
    if not snap["rows"]:
        pdf.multi_cell(0, 5, "No documents are listed.", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        return bytes(pdf.output())
    with pdf.table(col_widths=(12, 24, 110, 80, 24), text_align="LEFT", line_height=5) as table:
        head = table.row()
        for title in COLUMNS:
            head.cell(title)
        for row in snap["rows"]:
            cells = table.row()
            for value in (str(row["doc_number"]), _date(row["doc_date"]), row["description"], row["grounds"],
                          row["listed_on"] or ""):
                cells.cell(pdf.clean(value))
    return bytes(pdf.output())


def export(schedule: PrivilegeSchedule, user, fmt: str) -> ScheduleFile:
    """fmt "docx" or "pdf". The PDF is the same Word file rendered by LibreOffice (wordfile.freeze_pdf)."""
    data = build_docx(schedule)
    if fmt == "pdf":
        try:
            out = ScheduleFile(wordfile.freeze_pdf(data), _name(schedule, "pdf"), "application/pdf")
        except wordfile.ConversionFailed:
            out = ScheduleFile(build_unverified_pdf(schedule), _name(schedule, "pdf", "-UNVERIFIED"), "application/pdf",
                               verified=False)
    else:
        out = ScheduleFile(data, _name(schedule, "docx"), wordfile.MEDIA_TYPE)
    audit.record(user, AUDIT_SCHEDULE_EXPORTED, proceeding=schedule.proceeding,
                 target=("privilege list", schedule.id, f"version {schedule.number}"),
                 detail={"format": fmt, "verified": out.verified})
    return out
