"""The PDF page of an analysis export: fonts, stamp, footer, headings, tables and the cover block."""

from __future__ import annotations

from datetime import datetime

from fpdf import FPDF
from fpdf.fonts import FontFace

from caseorg_core.platform.fonts import font_path

from .export_render_text import _kind_label, _meta_lines, _stamp
from .export_svg import clean

PRODUCER = "Case Organizer"

PT = 0.352778  # mm per point


class _ExportPDF(FPDF):
    def __init__(self, *, orientation: str, stamp: str, footer_line: str, frozen: datetime):
        super().__init__(orientation=orientation, unit="mm", format="A4")
        self.stamp = stamp
        self.footer_line = footer_line
        self.set_creator(PRODUCER)
        self.set_producer(PRODUCER)
        self.set_creation_date(frozen)
        self.set_margins(12, 16, 12)
        self.set_auto_page_break(auto=True, margin=16)
        self.alias_nb_pages()
        self.unicode_font = True
        self.add_font("Body", "", str(font_path("DejaVuSans")))
        self.add_font("Body", "B", str(font_path("DejaVuSans-Bold")))
        self.fn = "Body"

    def t(self, text) -> str:
        s = clean(text)
        if not self.unicode_font:
            s = s.encode("latin-1", errors="replace").decode("latin-1")
        return s

    def header(self):
        self.set_y(6)
        self.set_font(self.fn, "B", 8)
        self.set_text_color(20, 20, 20)
        self.cell(0, 5, self.t(self.stamp), align="L")
        self.set_xy(self.l_margin, 16)

    def footer(self):
        self.set_y(-11)
        self.set_font(self.fn, "", 7.5)
        self.set_text_color(90, 90, 90)
        self.cell(0, 5, self.t(f"{self.stamp}  |  {self.footer_line}  |  Page {self.page_no()} of {{nb}}"), align="C")

    # -- helpers
    @property
    def usable_w(self) -> float:
        return self.w - self.l_margin - self.r_margin

    def ensure_space(self, mm: float):
        if self.get_y() + mm > self.h - self.b_margin:
            self.add_page()

    def lines_for(self, text: str, width: float, size: float, bold: bool = False) -> int:
        self.set_font(self.fn, "B" if bold else "", size)
        return len(self.multi_cell(width, 1, self.t(text), dry_run=True, output="LINES")) if text else 0

    def heading_h(self, text: str, width: float, size: float = 12) -> float:
        return 3 + self.lines_for(text, width, size, bold=True) * size * PT * 1.4

    def para_h(self, text: str, width: float, size: float = 9, bold: bool = False) -> float:
        return self.lines_for(text, width, size, bold) * size * PT * 1.45

    def heading(self, text: str, size: float = 12):
        self.ensure_space(28)
        self.ln(2)
        self.set_font(self.fn, "B", size)
        self.set_text_color(15, 15, 15)
        self.multi_cell(0, size * PT * 1.4, self.t(text), new_x="LMARGIN", new_y="NEXT")
        self.ln(1)

    def para(self, text: str, size: float = 9, bold: bool = False):
        self.set_font(self.fn, "B" if bold else "", size)
        self.set_text_color(25, 25, 25)
        self.multi_cell(0, size * PT * 1.45, self.t(text), new_x="LMARGIN", new_y="NEXT")

    def table(self, headers: list[str], rows: list[list[str]], widths: list[float], size: float = 8.2):
        if not rows:
            return
        total = sum(widths)
        widths = [w * self.usable_w / total for w in widths]
        self.set_font(self.fn, "", size)
        self.set_text_color(20, 20, 20)
        self.set_draw_color(160, 160, 160)
        self.set_line_width(0.2)
        style = FontFace(emphasis="BOLD", fill_color=(234, 236, 240), color=(10, 10, 10))
        self.set_fill_color(255, 255, 255)
        with super().table(
            cell_fill_mode="NONE",
            col_widths=widths,
            width=self.usable_w,
            line_height=size * PT * 1.45,
            text_align="LEFT",
            headings_style=style,
            repeat_headings=1,
            padding=1.2,
        ) as tbl:
            head = tbl.row()
            for h in headers:
                head.cell(self.t(h))
            for r in rows:
                row = tbl.row()
                for v in r:
                    row.cell(self.t(v))
        self.ln(3)


def _pdf_cover(pdf: _ExportPDF, data: dict):
    pdf.add_page()
    pdf.set_fill_color(235, 235, 235)
    pdf.set_draw_color(20, 20, 20)
    pdf.set_line_width(0.5)
    pdf.set_font(pdf.fn, "B", 10)
    pdf.set_text_color(10, 10, 10)
    pdf.cell(0, 8, pdf.t(_stamp(data)), border=1, fill=True, align="C", new_x="LMARGIN", new_y="NEXT")
    pdf.ln(3)
    pdf.set_font(pdf.fn, "B", 15)
    pdf.multi_cell(0, 7.5, pdf.t(data.get("title") or _kind_label(data)), new_x="LMARGIN", new_y="NEXT")
    pdf.set_font(pdf.fn, "", 9)
    pdf.set_text_color(60, 60, 60)
    pdf.cell(0, 5, pdf.t(_kind_label(data)), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(2)
    for label, value in _meta_lines(data):
        pdf.set_font(pdf.fn, "B", 8.5)
        pdf.set_text_color(40, 40, 40)
        pdf.cell(34, 4.6, pdf.t(label))
        pdf.set_font(pdf.fn, "", 8.5)
        pdf.multi_cell(0, 4.6, pdf.t(value), new_x="LMARGIN", new_y="NEXT")
    if data.get("notice"):
        pdf.ln(2)
        pdf.set_line_width(0.3)
        pdf.set_font(pdf.fn, "", 9)
        pdf.set_text_color(20, 20, 20)
        pdf.multi_cell(0, 5, pdf.t(data["notice"]), border=1, padding=2, new_x="LMARGIN", new_y="NEXT")
    pdf.ln(2)
