"""Excel (.xlsx) and PDF reports of tabular kinds.

Every spreadsheet cell holding text goes through ``documents.csv_export.text_cell``, so a value starting with
``=``, ``+``, ``-`` or ``@`` stays text (never a formula), and every cell is written with the string data type.
The sheet's print header carries the header line and the audience stamp; the first row repeats them.
"""

from __future__ import annotations

import io
from datetime import datetime

from caseorg_core.documents.csv_export import text_cell

from .report_render import COLUMN_LABELS, cell, page_header

PRODUCER = "Case Organizer"


def _table_for(data: dict) -> tuple[list[str], list[list[str]], list[float]]:
    """Headings, rows and relative widths for the report kind."""
    kind = data["kind"]
    if kind == "document_list":
        return (["Document", "Title", "Case labels", "Pages cited", "Events"], [
            [d["evidence_label"], d["title"], ", ".join(d["case_labels"]), ", ".join(d["pages"]),
             ", ".join(str(n) for n in d["events"])]
            for d in data.get("documents") or []
        ], [18, 50, 22, 20, 16])
    if kind == "exhibit_list":
        return (["Exhibit", "Document", "Title", "Hearing", "Status", "Date"], [
            [e["designation"], e["evidence_label"], e["title"], e["hearing"], e["status"], e["date"]]
            for e in data.get("exhibits") or []
        ], [16, 16, 50, 22, 14, 14])
    if kind == "places_and_things":
        by_n = {r["n"]: r for r in data.get("rows") or []}
        return (["Place or thing", "Kind", "Other names", "Address", "No.", "Date", "Event", "How involved"], [
            [t["name"], t["kind_label"], ", ".join(t["aliases"]), t["address"], str(e["n"]),
             by_n[e["n"]]["date_label"], by_n[e["n"]]["description"], ", ".join(e["involvement"])]
            for t in data.get("things") or [] for e in t["events"]
        ], [30, 14, 24, 24, 6, 18, 60, 20])
    if kind == "transcript_excerpts":
        notes = any(x.get("note") for g in data.get("witnesses") or [] for x in g["excerpts"])
        return (["Witness", "Transcript", "Page:line", "Side", "Issues", "Text"] + (["Note"] if notes else []), [
            [g["witness"], x["transcript"], x["range"], x["side"], ", ".join(x["issues"]), x["text"]]
            + ([x.get("note") or ""] if notes else [])
            for g in data.get("witnesses") or [] for x in g["excerpts"]
        ], [24, 14, 16, 16, 14, 70] + ([40] if notes else []))
    cols = (data.get("options") or {}).get("columns") or ["date", "event", "sources"]
    widths = {"date": 22, "event": 70, "kind": 12, "issues": 14, "people": 30, "sources": 40, "dispute": 14,
              "tags": 16, "notes": 40}
    return ([COLUMN_LABELS[c] for c in cols], [[cell(data, r, c) for c in cols] for r in data.get("rows") or []],
            [widths[c] for c in cols])


# ------------------------------------------------------------------ xlsx


def render_xlsx(data: dict) -> bytes:
    from openpyxl import Workbook
    from openpyxl.cell.cell import TYPE_STRING
    from openpyxl.styles import Alignment, Font

    headers, rows, widths = _table_for(data)
    wb = Workbook()
    ws = wb.active
    ws.title = "Report"
    wb.properties.creator = PRODUCER
    wb.properties.title = text_cell(data.get("title") or "")
    try:
        wb.properties.created = datetime.fromisoformat(data["frozen_at"].replace("Z", "+00:00")).replace(tzinfo=None)
    except (KeyError, ValueError):
        pass

    def put(r: int, c: int, value) -> None:
        target = ws.cell(row=r, column=c)
        target.value = text_cell(str(value if value is not None else ""))
        target.data_type = TYPE_STRING
        target.alignment = Alignment(wrap_text=True, vertical="top")

    put(1, 1, page_header(data))
    ws.cell(row=1, column=1).font = Font(bold=True)
    put(2, 1, data.get("title") or "")
    put(3, 1, "; ".join(data.get("filters") or []))
    head_row = 5
    for i, h in enumerate(headers, start=1):
        put(head_row, i, h)
        ws.cell(row=head_row, column=i).font = Font(bold=True)
    for r, values in enumerate(rows, start=head_row + 1):
        for c, v in enumerate(values, start=1):
            put(r, c, v)
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[ws.cell(row=head_row, column=i).column_letter].width = max(10, w * 0.9)
    ws.freeze_panes = ws.cell(row=head_row + 1, column=1)
    ws.print_title_rows = f"{head_row}:{head_row}"
    ws.oddHeader.center.text = page_header(data).replace("&", "&&")
    ws.evenHeader.center.text = ws.oddHeader.center.text
    ws.oddFooter.center.text = "Page &P of &N"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ------------------------------------------------------------------ pdf


def render_pdf(data: dict) -> bytes:
    from .export_render import _ExportPDF, _frozen

    headers, rows, widths = _table_for(data)
    frozen = _frozen(data)
    pdf = _ExportPDF(orientation="L", stamp=page_header(data),
                     footer_line=f"{data['proceeding']['code']} · {data.get('kind_label', '')}", frozen=frozen)
    pdf.set_title(data.get("title") or "")
    pdf.add_page()
    pdf.heading(data.get("title") or "", size=13)
    pdf.para(f"{data['proceeding']['code']} {data['proceeding']['title']}".strip(), bold=True)
    pdf.para("; ".join(data.get("filters") or []))
    pdf.para(data.get("notice") or "", size=8)
    pdf.ln(2)
    if rows:
        pdf.table(headers, rows, widths)
    else:
        pdf.para("No events match.")
    return bytes(pdf.output())
