"""Offline PDF export for working notes and drafts.

- Markdown / rich notes render deterministically via fpdf2 + DejaVuSans (full
  Unicode support, headings, bullets, checklists, blockquotes, tables, and
  inline links rendered cleanly as [Label]).
- Word (.docx) drafts render via headless LibreOffice (wordfile.freeze_pdf)
  with an automatic fpdf2 fallback from rev.text if LibreOffice is unavailable.
"""

from __future__ import annotations

import re
from pathlib import Path

from fpdf import FPDF, XPos, YPos

from . import wordfile
from .models import WorkingDocument, WorkingRevision

DEJAVU_REG = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
DEJAVU_BOLD = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")
DEJAVU_ITALIC = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Oblique.ttf")

_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
_CHECKLIST_RE = re.compile(r"^\s*[-*+]\s+\[([ xX])\]\s+(.*)$")
_BULLET_RE = re.compile(r"^\s*[-*+]\s+(.*)$")
_NUMBERED_RE = re.compile(r"^\s*(\d+[.)])\s+(.*)$")
_QUOTE_RE = re.compile(r"^\s{0,3}>\s?(.*)$")
_HR_RE = re.compile(r"^\s*(?:---+|\*\*\*+|___+)\s*$")
_TABLE_SEP_RE = re.compile(r"^\s*\|?(?:\s*:?-+:?\s*\|)+\s*:?-+:?\s*\|?\s*$")
_LINK_RE = re.compile(r"\[([^\]]+)\]\(([^)]+)\)")
_HTML_TAG_RE = re.compile(r"</?(?:u|mark|b|i|strong|em|br|span)[^>]*>", re.IGNORECASE)


def export_filename(doc: WorkingDocument, rev: WorkingRevision) -> str:
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", (doc.title or "").strip().lower()).strip("-")[:80]
    if not slug:
        slug = f"note-{doc.id}"
    return f"{slug}-rev{rev.number}.pdf"


def _clean_inline(text: str) -> str:
    """Convert inline Markdown links/formatting to clean printable text."""
    # Render [Label](caseorg://...) or [Label](/c/...) cleanly as [Label]
    text = _LINK_RE.sub(lambda m: f"[{m.group(1)}]", text)
    # Strip basic inline formatting markers without losing content
    text = re.sub(r"\*\*(.+?)\*\*", r"\1", text)
    text = re.sub(r"__(.+?)__", r"\1", text)
    text = re.sub(r"(?<!\*)\*(?!\*)(.+?)(?<!\*)\*(?!\*)", r"\1", text)
    text = re.sub(r"==(.+?)==", r"\1", text)
    text = re.sub(r"`([^`]+)`", r"\1", text)
    text = _HTML_TAG_RE.sub("", text)
    return text


def _safe_text(text: str, *, unicode_font: bool) -> str:
    if unicode_font:
        return text
    return text.encode("latin-1", errors="replace").decode("latin-1")


class _NotePDF(FPDF):
    def __init__(self, *, proceeding_code: str, rev_number: int, date_str: str) -> None:
        super().__init__(orientation="P", unit="mm", format="A4")
        self.proceeding_code = proceeding_code
        self.rev_number = rev_number
        self.date_str = date_str
        self.unicode_font = False
        self.font_family_name = "Helvetica"
        if DEJAVU_REG.exists():
            self.add_font("DejaVu", "", str(DEJAVU_REG))
            if DEJAVU_BOLD.exists():
                self.add_font("DejaVu", "B", str(DEJAVU_BOLD))
            if DEJAVU_ITALIC.exists():
                self.add_font("DejaVu", "I", str(DEJAVU_ITALIC))
            self.font_family_name = "DejaVu"
            self.unicode_font = True
        self.alias_nb_pages()
        self.set_margins(18, 18, 18)
        self.set_auto_page_break(auto=True, margin=18)

    def set_body_font(self, style: str = "", size: float = 10.0) -> None:
        if style == "I" and self.unicode_font and not DEJAVU_ITALIC.exists():
            style = ""
        if style == "B" and self.unicode_font and not DEJAVU_BOLD.exists():
            style = ""
        self.set_font(self.font_family_name, style, size)

    def s(self, text: str) -> str:
        return _safe_text(text, unicode_font=self.unicode_font)

    def footer(self) -> None:
        self.set_y(-13)
        self.set_draw_color(210, 210, 210)
        self.line(self.l_margin, self.get_y(), self.w - self.r_margin, self.get_y())
        self.set_y(-11)
        self.set_body_font("", 8)
        self.set_text_color(110, 110, 110)
        left = f"Proceeding {self.proceeding_code}  ·  Rev {self.rev_number}  ·  {self.date_str}"
        self.cell(0, 5, self.s(left), align="L")
        self.set_y(-11)
        self.cell(0, 5, f"Page {self.page_no()} / {{nb}}", align="R")
        self.set_text_color(25, 25, 25)


def _render_table(pdf: _NotePDF, rows: list[list[str]]) -> None:
    if not rows:
        return
    cols = max(len(r) for r in rows)
    if cols == 0:
        return
    usable = pdf.w - pdf.l_margin - pdf.r_margin
    col_w = usable / cols
    pdf.ln(1.5)
    for idx, row in enumerate(rows):
        padded = row + [""] * (cols - len(row))
        is_header = idx == 0
        pdf.set_body_font("B" if is_header else "", 9)
        if is_header:
            pdf.set_fill_color(242, 242, 240)
        else:
            pdf.set_fill_color(255, 255, 255)
        pdf.set_draw_color(200, 200, 200)
        for cell_text in padded:
            cleaned = pdf.s(_clean_inline(cell_text.strip()))
            if len(cleaned) > 60:
                cleaned = cleaned[:57] + "..."
            pdf.cell(col_w, 6.5, cleaned, border=1, fill=is_header)
        pdf.ln()
    pdf.ln(2)


def render_markdown_pdf(
    *,
    proceeding_code: str,
    proceeding_title: str,
    title: str,
    rev_number: int,
    created_at_str: str,
    text: str,
    source_links: list[dict] | None = None,
    block_links: list[dict] | None = None,
) -> bytes:
    """Render a Markdown/rich note to deterministic PDF bytes offline."""
    pdf = _NotePDF(proceeding_code=proceeding_code, rev_number=rev_number, date_str=created_at_str)
    pdf.add_page()
    usable = pdf.w - pdf.l_margin - pdf.r_margin

    # Proceeding header banner
    pdf.set_body_font("", 8.5)
    pdf.set_text_color(100, 100, 100)
    header_line = f"{proceeding_code} — {proceeding_title}" if proceeding_title else proceeding_code
    pdf.cell(0, 5, pdf.s(header_line), new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    # Document title
    pdf.set_body_font("B", 16)
    pdf.set_text_color(20, 20, 20)
    pdf.multi_cell(usable, 8, pdf.s(title or "Untitled note"))
    pdf.set_draw_color(190, 190, 190)
    pdf.ln(1)
    pdf.line(pdf.l_margin, pdf.get_y(), pdf.w - pdf.r_margin, pdf.get_y())
    pdf.ln(4)

    lines = (text or "").splitlines()
    i = 0
    in_code = False
    para_buf: list[str] = []

    def flush_para() -> None:
        if not para_buf:
            return
        joined = _clean_inline(" ".join(p.strip() for p in para_buf))
        para_buf.clear()
        pdf.set_body_font("", 10)
        pdf.set_text_color(30, 30, 30)
        pdf.set_x(pdf.l_margin)
        pdf.multi_cell(usable, 5.5, pdf.s(joined))
        pdf.ln(2)

    while i < len(lines):
        raw = lines[i]
        stripped = raw.strip()

        if stripped.startswith("```") or stripped.startswith("~~~"):
            flush_para()
            in_code = not in_code
            i += 1
            continue

        if in_code:
            pdf.set_body_font("", 8.5)
            pdf.set_fill_color(246, 246, 246)
            pdf.set_x(pdf.l_margin + 2)
            pdf.multi_cell(usable - 4, 4.8, pdf.s(raw), fill=True)
            i += 1
            continue

        if not stripped:
            flush_para()
            i += 1
            continue

        # Table detection: header row + separator row
        if "|" in raw and i + 1 < len(lines) and _TABLE_SEP_RE.match(lines[i + 1]):
            flush_para()
            table_rows: list[list[str]] = []
            header_cells = [c.strip() for c in raw.strip().strip("|").split("|")]
            table_rows.append(header_cells)
            i += 2
            while i < len(lines) and "|" in lines[i] and lines[i].strip():
                row_cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
                table_rows.append(row_cells)
                i += 1
            _render_table(pdf, table_rows)
            continue

        if _HR_RE.match(raw):
            flush_para()
            pdf.ln(2)
            pdf.set_draw_color(200, 200, 200)
            pdf.line(pdf.l_margin, pdf.get_y(), pdf.w - pdf.r_margin, pdf.get_y())
            pdf.ln(3)
            i += 1
            continue

        if m := _HEADING_RE.match(raw):
            flush_para()
            level = len(m.group(1))
            heading_text = _clean_inline(m.group(2))
            size = {1: 14, 2: 12, 3: 11}.get(level, 10.5)
            pdf.ln(2)
            pdf.set_body_font("B", size)
            pdf.set_text_color(20, 20, 20)
            pdf.set_x(pdf.l_margin)
            pdf.multi_cell(usable, size * 0.55, pdf.s(heading_text))
            pdf.ln(1.5)
            i += 1
            continue

        if m := _CHECKLIST_RE.match(raw):
            flush_para()
            checked = m.group(1).lower() == "x"
            mark = "☑" if (checked and pdf.unicode_font) else ("☐" if pdf.unicode_font else ("[x]" if checked else "[ ]"))
            body = _clean_inline(m.group(2))
            pdf.set_body_font("", 10)
            pdf.set_text_color(30, 30, 30)
            pdf.set_x(pdf.l_margin + 4)
            pdf.multi_cell(usable - 4, 5.5, pdf.s(f"{mark}  {body}"))
            pdf.ln(0.8)
            i += 1
            continue

        if m := _BULLET_RE.match(raw):
            flush_para()
            bullet = "•" if pdf.unicode_font else "-"
            body = _clean_inline(m.group(1))
            pdf.set_body_font("", 10)
            pdf.set_text_color(30, 30, 30)
            pdf.set_x(pdf.l_margin + 4)
            pdf.multi_cell(usable - 4, 5.5, pdf.s(f"{bullet}  {body}"))
            pdf.ln(0.8)
            i += 1
            continue

        if m := _NUMBERED_RE.match(raw):
            flush_para()
            num, body = m.group(1), _clean_inline(m.group(2))
            pdf.set_body_font("", 10)
            pdf.set_text_color(30, 30, 30)
            pdf.set_x(pdf.l_margin + 4)
            pdf.multi_cell(usable - 4, 5.5, pdf.s(f"{num} {body}"))
            pdf.ln(0.8)
            i += 1
            continue

        if m := _QUOTE_RE.match(raw):
            flush_para()
            quote_lines = [m.group(1)]
            i += 1
            while i < len(lines) and (qm := _QUOTE_RE.match(lines[i])):
                quote_lines.append(qm.group(1))
                i += 1
            quote_text = _clean_inline(" ".join(q.strip() for q in quote_lines if q.strip()))
            if quote_text:
                y_start = pdf.get_y()
                pdf.set_fill_color(250, 247, 238)
                pdf.set_body_font("I", 9.5)
                pdf.set_text_color(55, 50, 40)
                pdf.set_x(pdf.l_margin + 5)
                pdf.multi_cell(usable - 6, 5.2, pdf.s(quote_text), fill=True)
                y_end = pdf.get_y()
                pdf.set_draw_color(195, 175, 130)
                pdf.set_line_width(0.8)
                pdf.line(pdf.l_margin + 3, y_start, pdf.l_margin + 3, y_end)
                pdf.set_line_width(0.2)
                pdf.ln(2)
            continue

        para_buf.append(raw)
        i += 1

    flush_para()

    # Source links & block links summary
    all_sources = source_links or []
    all_block_links = block_links or []
    if all_sources or all_block_links:
        pdf.ln(4)
        pdf.set_draw_color(200, 200, 200)
        pdf.line(pdf.l_margin, pdf.get_y(), pdf.w - pdf.r_margin, pdf.get_y())
        pdf.ln(3)
        pdf.set_body_font("B", 11)
        pdf.set_text_color(20, 20, 20)
        pdf.cell(0, 6, "Linked Sources & References", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        pdf.set_body_font("", 9)
        pdf.set_text_color(50, 50, 50)
        for link in all_sources:
            if link.get("available"):
                lbl = f"{link.get('label', '')} v{link.get('version', '')}"
                if link.get("page_label"):
                    lbl += f" ({link['page_label']})"
                if link.get("title"):
                    lbl += f" — {link['title']}"
            else:
                lbl = f"Source {link.get('position', '')} (unavailable)"
            pdf.set_x(pdf.l_margin + 3)
            pdf.multi_cell(usable - 3, 4.8, pdf.s(f"- {lbl}"))
        for blink in all_block_links:
            lbl = f"[{blink.get('target_kind', '')}] {blink.get('target_ref', '')} — {blink.get('target_label', '')}"
            pdf.set_x(pdf.l_margin + 3)
            pdf.multi_cell(usable - 3, 4.8, pdf.s(f"- {lbl}"))

    return bytes(pdf.output())


def export_draft_pdf(
    doc: WorkingDocument,
    rev: WorkingRevision,
    *,
    title: str | None = None,
    source_links: list[dict] | None = None,
    block_links: list[dict] | None = None,
) -> bytes:
    """Export the current revision of a WorkingDocument to PDF bytes offline."""
    if doc.format == WorkingDocument.Format.DOCX:
        try:
            return wordfile.freeze_pdf(rev.blob.path.read_bytes())
        except (wordfile.ConversionFailed, OSError):
            # Fallback to fpdf2 from extracted revision text
            pass

    date_str = rev.created_at.strftime("%Y-%m-%d") if rev.created_at else ""
    return render_markdown_pdf(
        proceeding_code=doc.proceeding.code,
        proceeding_title=doc.proceeding.title,
        title=title if title is not None else doc.title,
        rev_number=rev.number,
        created_at_str=date_str,
        text=rev.text,
        source_links=source_links,
        block_links=block_links,
    )
