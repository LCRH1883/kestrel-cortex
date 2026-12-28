"""Diagrams in the PDF of an analysis export: on one page at 9 pt or more, else in parts."""

from __future__ import annotations

from . import export_svg as svgmod
from .export_render_page import PT, _ExportPDF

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
