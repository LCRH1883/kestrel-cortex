"""Render a frozen analysis snapshot into printable and offline files.

``render(data)`` takes ``SnapshotData`` (web/src/features/analysis/exports/types.ts) and returns
``[(name, media_type, bytes)]``:

- ``<kind>.pdf``: fpdf2 + DejaVuSans; landscape for matrices, diagrams and proof charts; stamped on every page;
  tables repeat their headings; legend, source index (S1… with paper locations in the chosen edition only) and
  authority index; page numbers. Diagram text never prints below 9 pt: a diagram goes on one A4 landscape page
  if it fits at 9 pt, else on one A3 landscape page, else in parts on A4 landscape pages ("Diagram n, part k of
  m"): bands of whole columns, a column taller than a page in sections, and a link to another part ending in a
  dashed stub label that names the far item and its part ("→ N12, part 3").
- ``<kind>.html``: the same content as one standalone printable page (inline CSS and inline SVG; no script, no
  external asset).
- ``diagram-<n>.svg``: one per relationship diagram or proof step, laid out by ``export_svg``, always whole and at
  full size (as is the HTML's inline copy).
- ``snapshot.json``: canonical JSON of ``data``.
- ``export.zip``: everything above + ``manifest.json`` (sha256/bytes) + ``verify_pack.py``.

Everything written comes from ``data`` plus fixed headings: nothing is looked up again. The bytes depend only on
``data`` (dates come from ``frozen_at``; the only producer/creator text is "Case Organizer"; ZIP entries are sorted
with fixed timestamps). Private-only material (gaps, review prompts, key events, worksheets) is never written for
a shareable audience even if it were present.
"""

from __future__ import annotations

import hashlib
import html
import io
import json
import zipfile
from datetime import datetime, timezone as dt_timezone

from fpdf import FPDF
from fpdf.fonts import FontFace

from caseorg_legal.binders.export import DEJAVU_BOLD, DEJAVU_REG, STAMP_PRIVATE, STAMP_SHAREABLE, VERIFY_PACK_PY

from . import export_svg as svgmod
from .export_svg import clean

MANIFEST_FORMAT = "case-organizer.analysis-export-manifest/1"
PRODUCER = "Case Organizer"
PRIVATE_ONLY_KINDS = {"key_events", "worksheet"}
LANDSCAPE_KINDS = {"matrix", "relationship", "proof"}

KIND_LABELS = {
    "chronology": "Chronology",
    "matrix": "Claim-element matrix",
    "relationship": "Incident relationship diagrams",
    "proof": "Proof chart",
    "key_events": "Key-event checklist",
    "worksheet": "Argument worksheet",
}

MEDIA = {
    "pdf": "application/pdf",
    "html": "text/html; charset=utf-8",
    "svg": "image/svg+xml",
    "json": "application/json",
    "zip": "application/zip",
}

ALL_FORMATS = ("pdf", "html", "svg", "json", "zip")
SVG_KINDS = {"relationship", "proof"}
PT = 0.352778  # mm per point

# Diagram text in the PDF never prints below 9 pt: the smallest diagram font (10 layout units) times the scale.
MIN_DIAGRAM_PT = 9.0
S_MAX = 0.32  # mm per layout unit: never drawn larger than about the SVG's print size
S_MIN = MIN_DIAGRAM_PT * PT / min(svgmod.HEADER_FS, svgmod.LABEL_FS, svgmod.EDGE_LABEL_FS)
A4_LANDSCAPE = (297.0, 210.0)
A3_LANDSCAPE = (420.0, 297.0)
PARTS_MORE = "Printed in parts to keep text at least 9 pt; the HTML and SVG files show the whole diagram."
PARTS_KEY = ("Dashed label: a link that continues on another part, naming the item at the other end and the part it "
             "is on.")
SMALL_NOTE = "This diagram is too large to print at 9 pt; the SVG file shows it at full size."


def formats_for(kind: str) -> tuple[str, ...]:
    """The file formats ``kind`` produces: an SVG only for relationship diagrams and proof charts."""
    return tuple(f for f in ALL_FORMATS if f != "svg" or kind in SVG_KINDS)


class RenderError(ValueError):
    """The snapshot data cannot be rendered for its audience (e.g. a private-only kind marked shareable)."""


# ---------------------------------------------------------------- shared text


def _stamp(data: dict) -> str:
    return STAMP_SHAREABLE if data.get("audience") == "shareable" else STAMP_PRIVATE


def _is_private(data: dict) -> bool:
    return data.get("audience") != "shareable"


def _frozen(data: dict) -> datetime:
    raw = str(data.get("frozen_at") or "")
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=dt_timezone.utc)
        return dt.astimezone(dt_timezone.utc).replace(microsecond=0)
    except ValueError:
        return datetime(2026, 1, 1, tzinfo=dt_timezone.utc)


def _frozen_text(data: dict) -> str:
    return _frozen(data).strftime("%Y-%m-%d %H:%M UTC")


def _kind_label(data: dict) -> str:
    return KIND_LABELS.get(data.get("kind", ""), clean(data.get("kind", "")).capitalize())


def _refs(refs) -> str:
    return ", ".join(clean(r) for r in (refs or []) if r)


def _dash(text) -> str:
    t = clean(text).strip()
    return t if t else "—"


def _pages(src: dict) -> str:
    parts = [f"v{src.get('version')}"] if src.get("version") is not None else []
    a, b = src.get("page_start"), src.get("page_end")
    if a is not None and b is not None and b != a:
        parts.append(f"pp. {a}–{b}")
    elif a is not None:
        parts.append(f"p. {a}")
    return " · ".join(parts) or "—"


def _paper(src: dict, data: dict) -> str:
    rows = src.get("paper") or []
    if rows and not src.get("paper_missing"):
        return "\n".join(
            f"{clean(p.get('edition'))} · vol {clean(p.get('volume'))} · tab {clean(p.get('tab'))} · "
            f"leaf {clean(p.get('leaf'))}"
            for p in rows
        )
    if not data.get("binder_edition"):
        return "No binder edition chosen for this export"
    return "No binder placement in this edition"


def _source_cell(src: dict) -> str:
    lines = [clean(src.get("evidence_label"))]
    labels = _refs(src.get("case_labels"))
    if labels:
        lines.append(f"Case labels: {labels}")
    if src.get("title"):
        lines.append(clean(src.get("title")))
    lines.append(_pages(src))
    return "\n".join(x for x in lines if x)


def _meta_lines(data: dict) -> list[tuple[str, str]]:
    proc = data.get("proceeding") or {}
    rows = [
        ("Proceeding", " — ".join(x for x in (clean(proc.get("code")), clean(proc.get("title"))) if x)),
        ("Scope", clean(data.get("scope"))),
    ]
    filters = [clean(f) for f in data.get("filters") or [] if f]
    if filters:
        rows.append(("Filters", "; ".join(filters)))
    rows.append(("Frozen", _frozen_text(data)))
    ed = data.get("binder_edition")
    if ed:
        ed_frozen = clean(ed.get("frozen_at"))[:10]
        sha = clean(ed.get("manifest_sha256"))[:16]
        rows.append(("Binder edition", f"{clean(ed.get('label'))} (frozen {ed_frozen}; manifest {sha})"))
    else:
        rows.append(("Binder edition", "None chosen: no paper locations"))
    inputs = clean((data.get("revisions") or {}).get("inputs_sha256"))
    if inputs:
        rows.append(("Inputs SHA-256", inputs))
    return rows


def _diagram_title(diagram: dict) -> str:
    return f"Diagram {diagram.get('n')}: {clean(diagram.get('title'))}"


def _step_title(step: dict) -> str:
    return f"{clean(step.get('local_id'))}: {clean(step.get('conclusion'))}"


def _diagram_specs(data: dict) -> list[dict]:
    """[{name, title, layout, caption}] for every diagram file, in a fixed order."""
    specs = []
    kind = data.get("kind")
    if kind == "relationship":
        for d in (data.get("relationship") or {}).get("diagrams") or []:
            lay = svgmod.relationship_layout(d)
            specs.append({
                "name": f"diagram-{d.get('n')}.svg",
                "n": d.get("n"),
                "title": _diagram_title(d),
                "layout": lay,
                "caption": ["Edge labels give the register number (R…) and the relation; the register lists the "
                            "explanation and sources for each."],
            })
    elif kind == "proof":
        for k, step in enumerate((data.get("proof") or {}).get("steps") or [], start=1):
            specs.append({
                "name": f"diagram-{k}.svg",
                "n": k,
                "title": _step_title(step),
                "layout": svgmod.proof_step_layout(step),
                "caption": ["Premises feed their group; each group supports the conclusion; challenges point at "
                            "the conclusion with a dashed line."],
            })
    return specs


# ---------------------------------------------------------------- PDF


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
        self.unicode_font = DEJAVU_REG.exists() and DEJAVU_BOLD.exists()
        if self.unicode_font:
            self.add_font("Body", "", str(DEJAVU_REG))
            self.add_font("Body", "B", str(DEJAVU_BOLD))
        self.fn = "Body" if self.unicode_font else "Helvetica"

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


def _shape_key(lay: svgmod.Layout, parts: bool = False) -> str:
    key = "; ".join(f"{k}: {v}" for k, v in lay.shapes_used())
    text = f"Shapes — {key}." if key else ""
    if parts:
        text += (" " if text else "") + PARTS_KEY
    return text


def _pdf_scene(pdf: _ExportPDF, sc: svgmod.Scene, s: float):
    """Draw a scene at the current position, centred, at scale ``s`` (mm per layout unit)."""
    bx0, by0 = sc.bbox[0], sc.bbox[1]
    ox = pdf.l_margin + (pdf.usable_w - sc.width * s) / 2
    oy = pdf.get_y()

    def P(x, y):
        return ox + (x - bx0) * s, oy + (y - by0) * s

    def arrow(tip, direction):
        pdf.set_fill_color(62, 76, 89)
        pdf.polygon([P(*p) for p in svgmod.arrow_points(tip, direction)], style="F")

    pdf.set_draw_color(62, 76, 89)
    pdf.set_line_width(0.3)
    for pts, dashed in sc.lines:
        pdf.set_dash_pattern(dash=1.6, gap=1.1) if dashed else pdf.set_dash_pattern()
        pdf.polyline([P(*p) for p in pts], style="D")
        pdf.set_dash_pattern()
    for st in sc.stubs:
        for pts in st.connectors:
            pdf.polyline([P(*p) for p in pts], style="D")
    for tip, direction in sc.arrows:
        arrow(tip, direction)
    for st in sc.stubs:
        if st.arrow:
            arrow(*st.arrow)

    for n in sc.nodes:
        _pdf_shape(pdf, n, P, s)
        tx = n.x + svgmod.NODE_PAD + (4 if n.shape == "bar" else 0)
        pdf.set_text_color(62, 76, 89)
        pdf.set_font(pdf.fn, "B", svgmod.HEADER_FS * s / PT)
        pdf.text(*P(tx, n.y + svgmod.NODE_PAD + svgmod.HEADER_FS), pdf.t(n.header))
        pdf.set_text_color(15, 15, 15)
        pdf.set_font(pdf.fn, "", svgmod.LABEL_FS * s / PT)
        for k, ln in enumerate(n.lines):
            y = n.y + svgmod.NODE_PAD + svgmod.HEADER_H + svgmod.LABEL_FS + k * svgmod.LINE_H
            pdf.text(*P(tx, y), pdf.t(ln))

    boxes = [((x, y, w, h), lines, 1, False) for (x, y, w, h), lines in sc.labels]
    boxes += [(st.box, st.lines, st.bold_lines, True) for st in sc.stubs]
    for (x, y, w, h), lines, bold_lines, is_stub in boxes:
        pdf.set_fill_color(255, 255, 255)
        if is_stub:  # a link that continues on another part: dashed, darker border
            pdf.set_draw_color(31, 41, 51)
            pdf.set_line_width(0.3)
            pdf.set_dash_pattern(dash=1.2, gap=0.8)
        else:
            pdf.set_draw_color(154, 165, 177)
            pdf.set_line_width(0.2)
        pdf.rect(*P(x, y), w * s, h * s, style="DF")
        pdf.set_dash_pattern()
        pdf.set_text_color(15, 15, 15)
        for k, ln in enumerate(lines):
            pdf.set_font(pdf.fn, "B" if k < bold_lines else "", svgmod.EDGE_LABEL_FS * s / PT)
            yy = y + 3 + svgmod.EDGE_LABEL_FS + k * svgmod.EDGE_LABEL_LINE_H
            pdf.text(*P(x + 5, yy), pdf.t(ln))
    pdf.set_line_width(0.3)
    pdf.set_y(oy + sc.height * s + 2)


def _pdf_diagram(pdf: _ExportPDF, *, lay: svgmod.Layout, title: str, number, intro: list[str]) -> None:
    """A diagram with its heading (and ``intro`` paragraphs), never with text below 9 pt.

    The whole diagram on one A4 landscape page when it fits at 9 pt or more (the following tables continue on
    that page); else on one A3 landscape page; else in parts on A4 landscape pages: bands of whole columns, a tall
    column in sections, each link to another part ending in a labelled stub. After an A3 page or parts the
    following content starts on a new A4 landscape page.
    """
    key = _shape_key(lay)
    if not lay.nodes:
        pdf.add_page(orientation="L", format="A4")
        pdf.heading(title)
        for p in intro:
            pdf.para(p)
        return
    for fmt, (pw, ph) in (("A4", A4_LANDSCAPE), ("A3", A3_LANDSCAPE)):
        width = pw - pdf.l_margin - pdf.r_margin
        top = pdf.heading_h(title, width) + sum(pdf.para_h(p, width) for p in intro) + (1 if intro else 0)
        avail = ph - pdf.t_margin - pdf.b_margin - top - pdf.para_h(key, width) - 4
        s = min(width / lay.width, avail / lay.height, S_MAX)
        if s >= S_MIN:
            pdf.add_page(orientation="L", format=fmt)
            pdf.heading(title)
            for p in intro:
                pdf.para(p)
            if intro:
                pdf.ln(1)
            _pdf_scene(pdf, svgmod.full_scene(lay), s)
            if key:
                pdf.para(key, size=9)
            if fmt != "A4":
                pdf.add_page(orientation="L", format="A4")
            return

    pw, ph = A4_LANDSCAPE
    width = pw - pdf.l_margin - pdf.r_margin
    part_key = _shape_key(lay, parts=True)
    worst = _part_line(number, 99, 99, (98, 98), lay.n_layers + 90, (99, 99)) + " " + PARTS_MORE
    top = pdf.heading_h(title, width) + pdf.para_h(worst, width, bold=True) + 1
    avail = ph - pdf.t_margin - pdf.b_margin - top - pdf.para_h(part_key, width) - 4
    scenes = svgmod.plan_parts(lay, width / S_MAX, avail / S_MAX)
    if scenes is None:  # pragma: no cover - an item too large for any page: the old fit-to-page drawing
        pdf.add_page(orientation="L", format="A3")
        pdf.heading(title)
        pdf.para(SMALL_NOTE)
        width, avail = A3_LANDSCAPE[0] - 24, A3_LANDSCAPE[1] - pdf.get_y() - pdf.b_margin - 14
        _pdf_scene(pdf, svgmod.full_scene(lay), min(width / lay.width, avail / lay.height, S_MAX))
        if key:
            pdf.para(key, size=9)
    else:
        for k, sc in enumerate(scenes, start=1):
            pdf.add_page(orientation="L", format="A4")
            pdf.heading(title)
            line = _part_line(number, k, len(scenes), sc.layers, lay.n_layers, sc.section)
            pdf.para(f"{line} {PARTS_MORE}", bold=True)
            pdf.ln(1)
            _pdf_scene(pdf, sc, S_MAX)
            pdf.para(part_key, size=9)
    pdf.add_page(orientation="L", format="A4")
    for p in intro:
        pdf.para(p)
    if intro:
        pdf.ln(1)


def _part_line(number, k: int, m: int, layers: tuple[int, int], n_layers: int, section: tuple[int, int]) -> str:
    a, b = layers
    cols = f"column {a + 1} of {n_layers}" if a == b else f"columns {a + 1}–{b + 1} of {n_layers}"
    sec = f", section {section[0]} of {section[1]} from the top" if section[1] > 1 else ""
    return f"Diagram {number}, part {k} of {m}: {cols}{sec}."


def _pdf_shape(pdf: _ExportPDF, n: svgmod.NodeBox, P, s: float):
    x, y = P(n.x, n.y)
    w, h = n.w * s, n.h * s
    pdf.set_fill_color(255, 255, 255)
    pdf.set_draw_color(31, 41, 51)
    pdf.set_line_width(0.3)
    if n.shape == "rounded":
        pdf.rect(x, y, w, h, style="DF", round_corners=True, corner_radius=10 * s)
    elif n.shape == "pill":
        pdf.rect(x, y, w, h, style="DF", round_corners=True, corner_radius=min(h / 2, 22 * s))
    elif n.shape == "double":
        pdf.rect(x, y, w, h, style="DF")
        pdf.set_line_width(0.25)
        pdf.rect(x + 3 * s, y + 3 * s, w - 6 * s, h - 6 * s, style="D")
    elif n.shape == "thick":
        pdf.set_line_width(0.7)
        pdf.rect(x, y, w, h, style="DF")
    elif n.shape == "dashed":
        pdf.set_dash_pattern(dash=1.4, gap=0.9)
        pdf.rect(x, y, w, h, style="DF")
        pdf.set_dash_pattern()
    elif n.shape == "notched":
        c = 8 * s
        pdf.polygon([(x + c, y), (x + w - c, y), (x + w, y + c), (x + w, y + h - c), (x + w - c, y + h),
                     (x + c, y + h), (x, y + h - c), (x, y + c)], style="DF")
    elif n.shape == "folded":
        c = 10 * s
        pdf.polygon([(x, y), (x + w - c, y), (x + w, y + c), (x + w, y + h), (x, y + h)], style="DF")
        pdf.polyline([(x + w - c, y), (x + w - c, y + c), (x + w, y + c)], style="D")
    elif n.shape == "bar":
        pdf.rect(x, y, w, h, style="DF")
        pdf.set_fill_color(31, 41, 51)
        pdf.rect(x, y, 5 * s, h, style="F")
    else:
        pdf.rect(x, y, w, h, style="DF")
    pdf.set_line_width(0.3)


def _pdf_body(pdf: _ExportPDF, data: dict, specs: list[dict]):
    kind = data.get("kind")
    private = _is_private(data)
    if kind == "chronology":
        rows = [
            [str(r.get("n", "")), _dash(r.get("date_label")), _dash(r.get("precision")), _dash(r.get("description")),
             _dash(r.get("dispute")), _dash(_refs(r.get("sources")))]
            for r in (data.get("chronology") or {}).get("rows") or []
        ]
        pdf.heading("Chronology")
        pdf.table(["No.", "Date", "Precision", "What happened", "Dispute", "Sources"], rows, [9, 26, 20, 75, 20, 22])
    elif kind == "matrix":
        for claim in (data.get("matrix") or {}).get("claims") or []:
            pdf.heading(f"{clean(claim.get('local_id'))}: {clean(claim.get('title'))}")
            headers, widths, rows = _matrix_rows(claim, private)
            pdf.table(headers, rows, widths, size=7.8)
    elif kind == "relationship":
        rel = data.get("relationship") or {}
        by_name = {sp["title"]: sp for sp in specs}
        for d in rel.get("diagrams") or []:
            sp = by_name.get(_diagram_title(d))
            if sp:
                _pdf_diagram(pdf, lay=sp["layout"], title=_diagram_title(d), number=sp["n"], intro=[])
            else:
                pdf.add_page()
                pdf.heading(_diagram_title(d))
            pdf.heading("Nodes in this diagram", size=10)
            pdf.table(["Node", "Kind", "Label"],
                      [[clean(n.get("id")), svgmod.kind_style(n.get("kind", ""))[1], _dash(n.get("label"))]
                       for n in d.get("nodes") or []], [12, 22, 140])
        pdf.add_page()
        pdf.heading("Edge register")
        pdf.table(["Ref", "Relation", "From", "To", "Explanation", "Sources"],
                  [[clean(r.get("ref")), _dash(r.get("relation")), _dash(r.get("from")), _dash(r.get("to")),
                    _dash(r.get("explanation")), _dash(_refs(r.get("sources")))]
                   for r in rel.get("register") or []], [10, 26, 36, 36, 70, 18])
    elif kind == "proof":
        proof = data.get("proof") or {}
        for step, sp in zip(proof.get("steps") or [], specs):
            intro = [f"Reasoning: {clean(step['reasoning'])}"] if step.get("reasoning") else []
            _pdf_diagram(pdf, lay=sp["layout"], title=_step_title(step), number=sp["n"], intro=intro)
            _proof_tables_pdf(pdf, step, private)
        if proof.get("key"):
            pdf.add_page()
            pdf.heading("Key to the proof chart")
            pdf.table(["Term", "Meaning"], [[_dash(k.get("term")), _dash(k.get("meaning"))] for k in proof["key"]],
                      [40, 160])
    elif kind == "key_events" and private:
        pdf.heading("Key-event checklist")
        pdf.table(["Date", "What happened", "Priority", "Why it may matter", "Indicators"],
                  [[_dash(r.get("date_label")), _dash(r.get("description")), _dash(r.get("priority")),
                    _dash(r.get("explanation")), _dash(r.get("indicators"))]
                   for r in (data.get("key_events") or {}).get("rows") or []], [22, 60, 18, 50, 36])
    elif kind == "worksheet" and private:
        for arg in (data.get("worksheet") or {}).get("arguments") or []:
            side = clean(arg.get("side"))
            pdf.heading(clean(arg.get("title")) + (f" ({side})" if side else ""))
            for k, step in enumerate(arg.get("steps") or [], start=1):
                pdf.para(f"{k}. {clean(step)}")
            gaps = arg.get("gaps") or []
            if gaps:
                pdf.ln(1)
                pdf.para("Gaps to address", bold=True)
                for g in gaps:
                    pdf.para(f"• {clean(g)}")


def _matrix_rows(claim: dict, private: bool):
    show_gaps = private and any(el.get("gaps") for el in claim.get("elements") or [])
    headers = ["Element", "Proposition", "Supporting", "Contrary", "Qualifying", "Positions", "Authorities"]
    widths = [40, 84, 22, 22, 22, 40, 22]
    if show_gaps:
        headers.append("Gaps (private)")
        widths = [36, 70, 20, 20, 20, 36, 20, 40]
    rows = []
    for el in claim.get("elements") or []:
        props = el.get("propositions") or [{}]
        for k, p in enumerate(props):
            row = [
                _dash(el.get("label")) if k == 0 else "",
                _dash(f"{clean(p.get('local_id'))}: {clean(p.get('text'))}" if p else ""),
                _dash(_refs(p.get("supporting"))),
                _dash(_refs(p.get("contrary"))),
                _dash(_refs(p.get("qualifying"))),
                _dash("\n".join(f"{clean(x.get('party'))}: {clean(x.get('stance'))}" for x in p.get("positions") or [])),
                _dash(_refs(el.get("authorities"))) if k == 0 else "",
            ]
            if show_gaps:
                row.append(_dash("\n".join(f"• {clean(g)}" for g in el.get("gaps") or [])) if k == 0 else "")
            rows.append(row)
    return headers, widths, rows


def _proof_rows(step: dict):
    groups = []
    for g in step.get("groups") or []:
        for k, p in enumerate(g.get("premises") or []):
            groups.append([_dash(g.get("label")) if k == 0 else "", _dash(g.get("kind_label")) if k == 0 else "",
                           _dash(p.get("label")), _dash(_refs(p.get("sources")))])
    challenges = [[_dash(c.get("kind_label")), _dash(c.get("by")), _dash(c.get("reasoning")),
                   _dash(_refs(c.get("sources")))] for c in step.get("challenges") or []]
    return groups, challenges


def _proof_tables_pdf(pdf: _ExportPDF, step: dict, private: bool):
    groups, challenges = _proof_rows(step)
    if groups:
        pdf.heading("Premises", size=10)
        pdf.table(["Group", "How they combine", "Premise", "Sources"], groups, [24, 30, 120, 26])
    if challenges:
        pdf.heading("Challenges", size=10)
        pdf.table(["Kind", "By", "Reasoning", "Sources"], challenges, [28, 30, 116, 26])
    if step.get("authorities"):
        pdf.para(f"Authorities: {_refs(step.get('authorities'))}")
    if private and step.get("prompts"):
        pdf.para("Review prompts (private)", bold=True)
        for p in step["prompts"]:
            pdf.para(f"• {clean(p)}")


def _pdf_indexes(pdf: _ExportPDF, data: dict, specs: list[dict]):
    legend = data.get("legend") or []
    shapes: dict[str, str] = {}
    for sp in specs:
        for k, v in sp["layout"].shapes_used():
            shapes.setdefault(k, v)
    if legend or shapes:
        pdf.heading("Legend")
        rows = [[_dash(x.get("label")), _dash(x.get("description"))] for x in legend]
        rows += [[k, f"Drawn as a box with {v}; the kind is also written inside the box."] for k, v in shapes.items()]
        pdf.table(["Term", "Meaning"], rows, [45, 155])
    pdf.heading("Source index")
    srcs = data.get("sources") or []
    if srcs:
        pdf.table(["Ref", "Source", "Paper location", "Quote"],
                  [[clean(s.get("ref")), _source_cell(s), _paper(s, data), _dash(s.get("quote"))] for s in srcs],
                  [10, 62, 48, 80], size=7.8)
    else:
        pdf.para("No sources are cited in this export.")
    auths = data.get("authorities") or []
    if auths:
        pdf.heading("Authority index")
        pdf.table(["Ref", "Citation", "Pinpoint", "Role"],
                  [[clean(a.get("ref")), _dash(a.get("citation")), _dash(a.get("pinpoint")), _dash(a.get("role"))]
                   for a in auths], [10, 120, 40, 30])


def render_pdf(data: dict, specs: list[dict] | None = None) -> bytes:
    specs = _diagram_specs(data) if specs is None else specs
    proc = data.get("proceeding") or {}
    footer = f"{clean(proc.get('code'))} · {_kind_label(data)} · frozen {_frozen_text(data)}"
    pdf = _ExportPDF(
        orientation="L" if data.get("kind") in LANDSCAPE_KINDS else "P",
        stamp=_stamp(data),
        footer_line=footer,
        frozen=_frozen(data),
    )
    _pdf_cover(pdf, data)
    _pdf_body(pdf, data, specs)
    _pdf_indexes(pdf, data, specs)
    return bytes(pdf.output())


# ---------------------------------------------------------------- HTML


def _h(text) -> str:
    return html.escape(clean(text), quote=True).replace("\n", "<br>")


def _html_table(headers: list[str], rows: list[list[str]], cls: str = "") -> str:
    if not rows:
        return ""
    head = "".join(f'<th scope="col">{_h(x)}</th>' for x in headers)
    body = "".join("<tr>" + "".join(f"<td>{_h(v)}</td>" for v in r) + "</tr>" for r in rows)
    c = f' class="{cls}"' if cls else ""
    return f"<table{c}><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


HTML_CSS = """
*{box-sizing:border-box}
body{font-family:"DejaVu Sans",Verdana,Arial,sans-serif;font-size:13px;line-height:1.45;color:#111;background:#fff;margin:24px 32px}
.stamp{display:block;border:2px solid #111;padding:4px 10px;font-weight:700;letter-spacing:.06em;text-align:center;margin:0 0 12px}
.print-stamp{display:none}
h1{font-size:21px;margin:6px 0 2px}
h2{font-size:16px;margin:22px 0 8px;break-after:avoid}
h3{font-size:14px;margin:16px 0 6px;break-after:avoid}
.kind{color:#444;margin:0 0 10px}
dl.meta{display:grid;grid-template-columns:max-content 1fr;gap:2px 14px;margin:0 0 12px}
dl.meta dt{font-weight:700}dl.meta dd{margin:0;word-break:break-word}
.notice{border:1px solid #111;padding:8px 10px;margin:10px 0 16px}
table{border-collapse:collapse;width:100%;margin:6px 0 14px;font-size:12px}
th,td{border:1px solid #9aa5b1;padding:4px 6px;text-align:left;vertical-align:top}
thead th{background:#eceef2}
tr{break-inside:avoid}
figure{margin:8px 0 12px;overflow-x:auto}
figure svg{max-width:100%;height:auto}
figcaption{font-weight:700;margin:0 0 6px}
ol,ul{margin:4px 0 10px 22px;padding:0}
@media print{
  body{margin:0}
  .print-stamp{display:block;position:fixed;top:0;left:0;right:0;font-size:10px;font-weight:700;text-align:right}
  section.page{break-before:page}
}
"""


def render_html(data: dict, specs: list[dict] | None = None) -> bytes:
    specs = _diagram_specs(data) if specs is None else specs
    kind = data.get("kind")
    private = _is_private(data)
    stamp = _stamp(data)
    orient = "landscape" if kind in LANDSCAPE_KINDS else "portrait"
    parts: list[str] = [
        "<!DOCTYPE html>",
        '<html lang="en">',
        "<head>",
        '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        f"<title>{_h(data.get('title') or _kind_label(data))}</title>",
        f"<style>@page{{size:A4 {orient};margin:14mm 12mm}}{HTML_CSS}</style>",
        "</head>",
        "<body>",
        f'<div class="print-stamp" aria-hidden="true">{_h(stamp)}</div>',
        f'<div class="stamp">{_h(stamp)}</div>',
        f"<h1>{_h(data.get('title') or _kind_label(data))}</h1>",
        f'<p class="kind">{_h(_kind_label(data))}</p>',
        '<dl class="meta">' + "".join(f"<dt>{_h(k)}</dt><dd>{_h(v)}</dd>" for k, v in _meta_lines(data)) + "</dl>",
    ]
    if data.get("notice"):
        parts.append(f'<p class="notice">{_h(data["notice"])}</p>')

    svg_by_title = {sp["title"]: sp for sp in specs}
    if kind == "chronology":
        parts.append("<h2>Chronology</h2>")
        parts.append(_html_table(
            ["No.", "Date", "Precision", "What happened", "Dispute", "Sources"],
            [[str(r.get("n", "")), _dash(r.get("date_label")), _dash(r.get("precision")), _dash(r.get("description")),
              _dash(r.get("dispute")), _dash(_refs(r.get("sources")))]
             for r in (data.get("chronology") or {}).get("rows") or []]))
    elif kind == "matrix":
        for claim in (data.get("matrix") or {}).get("claims") or []:
            parts.append(f"<h2>{_h(clean(claim.get('local_id')) + ': ' + clean(claim.get('title')))}</h2>")
            headers, _, rows = _matrix_rows(claim, private)
            parts.append(_html_table(headers, rows))
    elif kind == "relationship":
        rel = data.get("relationship") or {}
        for d in rel.get("diagrams") or []:
            t = _diagram_title(d)
            parts.append(f'<section class="page"><h2>{_h(t)}</h2>')
            sp = svg_by_title.get(t)
            if sp:
                parts.append(f"<figure>{_inline_svg(sp, stamp)}</figure>")
            parts.append("<h3>Nodes in this diagram</h3>")
            parts.append(_html_table(["Node", "Kind", "Label"],
                                     [[clean(n.get("id")), svgmod.kind_style(n.get("kind", ""))[1],
                                       _dash(n.get("label"))] for n in d.get("nodes") or []]))
            parts.append("</section>")
        parts.append('<section class="page"><h2>Edge register</h2>')
        parts.append(_html_table(["Ref", "Relation", "From", "To", "Explanation", "Sources"],
                                 [[clean(r.get("ref")), _dash(r.get("relation")), _dash(r.get("from")),
                                   _dash(r.get("to")), _dash(r.get("explanation")), _dash(_refs(r.get("sources")))]
                                  for r in rel.get("register") or []]))
        parts.append("</section>")
    elif kind == "proof":
        proof = data.get("proof") or {}
        for step, sp in zip(proof.get("steps") or [], specs):
            parts.append(f'<section class="page"><h2>{_h(_step_title(step))}</h2>')
            if step.get("reasoning"):
                parts.append(f"<p>Reasoning: {_h(step['reasoning'])}</p>")
            parts.append(f"<figure>{_inline_svg(sp, stamp)}</figure>")
            groups, challenges = _proof_rows(step)
            if groups:
                parts.append("<h3>Premises</h3>" + _html_table(["Group", "How they combine", "Premise", "Sources"], groups))
            if challenges:
                parts.append("<h3>Challenges</h3>" + _html_table(["Kind", "By", "Reasoning", "Sources"], challenges))
            if step.get("authorities"):
                parts.append(f"<p>Authorities: {_h(_refs(step['authorities']))}</p>")
            if private and step.get("prompts"):
                parts.append("<h3>Review prompts (private)</h3><ul>"
                             + "".join(f"<li>{_h(p)}</li>" for p in step["prompts"]) + "</ul>")
            parts.append("</section>")
        if proof.get("key"):
            parts.append('<section class="page"><h2>Key to the proof chart</h2>')
            parts.append(_html_table(["Term", "Meaning"],
                                     [[_dash(k.get("term")), _dash(k.get("meaning"))] for k in proof["key"]]))
            parts.append("</section>")
    elif kind == "key_events" and private:
        parts.append("<h2>Key-event checklist</h2>")
        parts.append(_html_table(["Date", "What happened", "Priority", "Why it may matter", "Indicators"],
                                 [[_dash(r.get("date_label")), _dash(r.get("description")), _dash(r.get("priority")),
                                   _dash(r.get("explanation")), _dash(r.get("indicators"))]
                                  for r in (data.get("key_events") or {}).get("rows") or []]))
    elif kind == "worksheet" and private:
        for arg in (data.get("worksheet") or {}).get("arguments") or []:
            side = clean(arg.get("side"))
            parts.append(f"<h2>{_h(clean(arg.get('title')) + (f' ({side})' if side else ''))}</h2>")
            if arg.get("steps"):
                parts.append("<ol>" + "".join(f"<li>{_h(s)}</li>" for s in arg["steps"]) + "</ol>")
            if arg.get("gaps"):
                parts.append("<h3>Gaps to address</h3><ul>"
                             + "".join(f"<li>{_h(g)}</li>" for g in arg["gaps"]) + "</ul>")

    legend = data.get("legend") or []
    shapes: dict[str, str] = {}
    for sp in specs:
        for k, v in sp["layout"].shapes_used():
            shapes.setdefault(k, v)
    if legend or shapes:
        parts.append('<section class="page"><h2>Legend</h2>')
        rows = [[_dash(x.get("label")), _dash(x.get("description"))] for x in legend]
        rows += [[k, f"Drawn as a box with {v}; the kind is also written inside the box."] for k, v in shapes.items()]
        parts.append(_html_table(["Term", "Meaning"], rows))
        parts.append("</section>")
    parts.append("<h2>Source index</h2>")
    srcs = data.get("sources") or []
    if srcs:
        parts.append(_html_table(["Ref", "Source", "Paper location", "Quote"],
                                 [[clean(s.get("ref")), _source_cell(s), _paper(s, data), _dash(s.get("quote"))]
                                  for s in srcs]))
    else:
        parts.append("<p>No sources are cited in this export.</p>")
    if data.get("authorities"):
        parts.append("<h2>Authority index</h2>")
        parts.append(_html_table(["Ref", "Citation", "Pinpoint", "Role"],
                                 [[clean(a.get("ref")), _dash(a.get("citation")), _dash(a.get("pinpoint")),
                                   _dash(a.get("role"))] for a in data["authorities"]]))
    parts.append(f'<p class="kind">{_h(stamp)}</p>')
    parts.append("</body>")
    parts.append("</html>")
    return ("\n".join(p for p in parts if p) + "\n").encode("utf-8")


def _inline_svg(spec: dict, stamp: str) -> str:
    frag = svgmod.svg_fragment(_svg_bytes(spec, stamp))
    # Inline SVG in HTML needs no namespace URL; leaving it out keeps the page free of any URL at all.
    return frag.replace(' xmlns="http://www.w3.org/2000/svg"', "", 1)


def _svg_bytes(spec: dict, stamp: str) -> bytes:
    return svgmod.svg_document(spec["layout"], title=spec["title"], stamp=stamp, caption_lines=spec["caption"])


# ---------------------------------------------------------------- JSON and ZIP


def canonical_json(data: dict) -> bytes:
    return (json.dumps(data, sort_keys=True, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def build_zip(files: dict[str, bytes], data: dict) -> bytes:
    """Deterministic ZIP: sorted entries, fixed timestamps, manifest.json and verify_pack.py included."""
    members = dict(files)
    members["verify_pack.py"] = VERIFY_PACK_PY.encode("utf-8")
    manifest = {
        "format": MANIFEST_FORMAT,
        "kind": data.get("kind"),
        "audience": data.get("audience"),
        "stamp": _stamp(data),
        "frozen_at": data.get("frozen_at"),
        "inputs_sha256": (data.get("revisions") or {}).get("inputs_sha256", ""),
        "files": {name: {"sha256": _sha(b), "bytes": len(b)} for name, b in sorted(members.items())},
    }
    members["manifest.json"] = (json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode(
        "utf-8")
    ts = _frozen(data)
    zip_dt = (max(1980, ts.year), ts.month, ts.day, ts.hour, ts.minute, ts.second)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name in sorted(members):
            info = zipfile.ZipInfo(filename=name, date_time=zip_dt)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = (0o755 if name.endswith(".py") else 0o644) << 16
            info.create_system = 3
            zf.writestr(info, members[name])
    return buf.getvalue()


# ---------------------------------------------------------------- entry point


def render(data: dict, formats: list[str] | tuple[str, ...] | None = None) -> list[tuple[str, str, bytes]]:
    """Render every file for ``data``; ``formats`` limits the loose files (the ZIP always holds all of them)."""
    kind = data.get("kind")
    if kind not in KIND_LABELS:
        raise RenderError("Unknown export kind.")
    if data.get("audience") == "shareable" and kind in PRIVATE_ONLY_KINDS:
        raise RenderError("This kind of export is private work product and cannot be shareable.")
    wanted = set(formats or ALL_FORMATS)

    specs = _diagram_specs(data)
    stamp = _stamp(data)
    files: dict[str, tuple[str, bytes]] = {
        f"{kind}.pdf": (MEDIA["pdf"], render_pdf(data, specs)),
        f"{kind}.html": (MEDIA["html"], render_html(data, specs)),
        "snapshot.json": (MEDIA["json"], canonical_json(data)),
    }
    for sp in specs:
        files[sp["name"]] = (MEDIA["svg"], _svg_bytes(sp, stamp))

    fmt_of = {"pdf": "pdf", "html": "html", "svg": "svg", "json": "json"}
    out = [
        (name, media, content)
        for name, (media, content) in sorted(files.items())
        if fmt_of[name.rsplit(".", 1)[1]] in wanted
    ]
    if "zip" in wanted:
        out.append(("export.zip", MEDIA["zip"], build_zip({n: c for n, (_, c) in files.items()}, data)))
    return sorted(out, key=lambda f: f[0])
