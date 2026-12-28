"""Marked PDF: the transcript with excerpts shown as margin bars and written labels (fpdf2).

Made to be read in black and white: ours is a solid bar, theirs a hatched bar in its own column, and every
excerpt also has a written label ("Ours 45:12–45:16 · A2") beside its first line, so nothing depends on colour.
"""

from __future__ import annotations

from collections import defaultdict

from fpdf import FPDF

from caseorg_core.platform.fonts import font_path
from caseorg_core.transcripts.models import Transcript, TranscriptLine
from caseorg_core.transcripts.parser import range_label

from .models import Excerpt

LINE_H = 7.2
TEXT_SIZE = 9.5
BAR_W = 2.2


class MarkedPdf(FPDF):
    def __init__(self, transcript: Transcript):
        super().__init__(orientation="P", unit="mm", format="A4")
        self.transcript = transcript
        self.set_auto_page_break(auto=False)
        self.set_margins(14, 14, 14)
        self.add_font("Mono", "", str(font_path("DejaVuSansMono")))
        self.add_font("Body", "", str(font_path("DejaVuSans")))
        self.add_font("Body", "B", str(font_path("DejaVuSans-Bold")))

    def footer(self) -> None:
        self.set_y(-12)
        self.set_font("Body", "", 8)
        self.cell(0, 5, f"{self.transcript.label} · marked copy · sheet {self.page_no()}", align="C")


def _hatch(pdf: FPDF, x: float, y: float, w: float, h: float, step: float = 1.1) -> None:
    pdf.rect(x, y, w, h)
    k = 0.0
    while k < h + w:
        y0 = y + k
        s0, s1 = max(0.0, y0 - y - h), min(w, y0 - y)
        if s0 < s1:
            pdf.line(x + s0, y0 - s0, x + s1, y0 - s1)
        k += step


def _label(e: Excerpt) -> str:
    issues = ", ".join(i.claim.local_id for i in e.issues.all())
    side = "Ours" if e.side == Excerpt.Side.OURS else "Theirs"
    rng = range_label((e.from_page, e.from_line), (e.to_page, e.to_line))
    return f"{side} {rng}" + (f" · {issues}" if issues else "")


def build(transcript: Transcript, excerpts: list[Excerpt], *, only_marked: bool = False) -> bytes:
    pdf = MarkedPdf(transcript)
    lines = list(TranscriptLine.objects.filter(transcript=transcript).order_by("seq")
                 .values_list("page", "line", "speaker", "text"))
    pages: dict[int, list[tuple]] = defaultdict(list)
    for row in lines:
        pages[row[0]].append(row)
    spans = [(((e.from_page, e.from_line), (e.to_page, e.to_line)), e) for e in excerpts]
    starts = defaultdict(list)
    for (a, _b), e in spans:
        starts[a].append(e)

    x_no, x_ours, x_theirs, x_text = 14.0, 24.0, 27.5, 32.0
    text_w = 196 - 14 - x_text - 44  # room on the right for labels
    for number in sorted(pages):
        rows = pages[number]
        marked = [any(a <= (number, r[1]) <= b for (a, b), _ in spans) for r in rows]
        if only_marked and not any(marked):
            continue
        pdf.add_page()
        pdf.set_font("Body", "B", 10)
        pdf.cell(0, 6, f"{transcript.label}  {transcript.title}"[:110], new_x="LMARGIN", new_y="NEXT")
        pdf.set_font("Body", "", 9)
        pdf.cell(0, 5, f"Page {number}", new_x="LMARGIN", new_y="NEXT")
        pdf.ln(3)
        for page, line, speaker, text in rows:
            y = pdf.get_y()
            pdf.set_font("Mono", "", TEXT_SIZE)
            pdf.set_xy(x_no, y)
            pdf.cell(8, LINE_H, str(line), align="R")
            pdf.set_xy(x_text, y)
            pdf.multi_cell(text_w, LINE_H * 0.62, text or " ", new_x="LMARGIN", new_y="NEXT")
            h = max(LINE_H, pdf.get_y() - y)
            here = (page, line)
            pdf.set_fill_color(30, 30, 30)
            pdf.set_draw_color(30, 30, 30)
            pdf.set_line_width(0.2)
            for (a, b), e in spans:
                if a <= here <= b:
                    if e.side == Excerpt.Side.OURS:
                        pdf.rect(x_ours, y + 0.3, BAR_W, h - 0.6, style="F")
                    else:
                        _hatch(pdf, x_theirs, y + 0.3, BAR_W, h - 0.6)
            for e in starts.get(here, []):
                pdf.set_font("Body", "B" if e.side == Excerpt.Side.OURS else "", 7.5)
                pdf.set_xy(196 - 14 - 42, y)
                pdf.multi_cell(42, 3.4, _label(e))
            pdf.set_y(y + h)
    if pdf.page_no() == 0:
        pdf.add_page()
        pdf.set_font("Body", "", 10)
        pdf.cell(0, 8, "No pages have excerpts.")
    pdf.add_page()
    pdf.set_font("Body", "B", 10)
    pdf.cell(0, 6, "Key", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Body", "", 9)
    y = pdf.get_y() + 2
    pdf.rect(x_ours, y, BAR_W, 5, style="F")
    pdf.set_xy(x_text, y)
    pdf.cell(0, 5, "Ours: solid bar, label in bold", new_x="LMARGIN", new_y="NEXT")
    y = pdf.get_y() + 2
    _hatch(pdf, x_theirs, y, BAR_W, 5)
    pdf.set_xy(x_text, y)
    pdf.cell(0, 5, "Theirs (imported): hatched bar", new_x="LMARGIN", new_y="NEXT")
    return bytes(pdf.output())
