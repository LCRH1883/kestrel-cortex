"""Printing a layout in parts: bands of whole columns, with stubs where a link is cut."""

from __future__ import annotations

from dataclasses import dataclass

from .export_svg_text import EDGE_LABEL_FS, EDGE_LABEL_LINE_H, LAYER_GAP, MARGIN, NODE_W, text_width, wrap
from .export_svg_layout import EdgePath, Layout, NodeBox, bezier_point

# ---------------------------------------------------------------- printing a diagram in parts

STUB_TEXT_W = 110.0  # text width of a stub label (the label box adds 10)
STUB_LEAD = 14.0  # connector between the cut and the stub label
CUT_PAD = 8.0  # how far a part reaches past its outer columns before a link is cut
STUB_GAP = 4.0
FLAT_STEPS = 16

Point = tuple[float, float]


@dataclass
class Stub:
    """A labelled end for a link that continues on another part, drawn beside the cut."""

    box: tuple[float, float, float, float]
    lines: list[str]
    bold_lines: int
    side: int  # +1 right of the part, -1 left of it
    connectors: list[list[Point]]  # cut point -> label edge
    arrow: tuple[Point, int] | None  # arrowhead at the label for a link that leaves this part


@dataclass
class Scene:
    """What one printed diagram page draws, in layout units."""

    nodes: list[NodeBox]
    lines: list[tuple[list[Point], bool]]  # polyline, dashed
    arrows: list[tuple[Point, int]]
    labels: list[tuple[tuple[float, float, float, float], list[str]]]
    stubs: list[Stub]
    bbox: tuple[float, float, float, float]  # x0, y0, x1, y1
    layers: tuple[int, int] = (0, 0)
    section: tuple[int, int] = (1, 1)  # (k, of n) for a tall column printed in sections

    @property
    def width(self) -> float:
        return self.bbox[2] - self.bbox[0]

    @property
    def height(self) -> float:
        return self.bbox[3] - self.bbox[1]


def edge_polyline(e: EdgePath) -> list[Point]:
    """The edge as a polyline from its source to its target (the same flattening the PDF draws)."""
    pts: list[Point] = []
    for seg in e.segments:
        for k in range(0 if not pts else 1, FLAT_STEPS + 1):
            pts.append(bezier_point(seg, k / FLAT_STEPS))
    return pts


def full_scene(lay: Layout) -> Scene:
    lines, arrows, labels = [], [], []
    for e in lay.edges:
        lines.append((edge_polyline(e), e.dashed))
        arrows.append((e.arrow_tip, e.arrow_dir))
        if e.label_box:
            labels.append((e.label_box, e.label_lines))
    return Scene(nodes=list(lay.nodes), lines=lines, arrows=arrows, labels=labels, stubs=[],
                 bbox=(0.0, 0.0, lay.width, lay.height), layers=(0, max(0, lay.n_layers - 1)))


def column_x(layer: int) -> float:
    return MARGIN + layer * (NODE_W + LAYER_GAP)


def _cut(pts: list[Point], x0: float, x1: float, forward: bool) -> tuple[list[Point], Point, int]:
    """Walk from the kept end until the line leaves [x0, x1]; return the kept piece, the cut point and its side."""
    seq = pts if forward else pts[::-1]
    kept = [seq[0]]
    for p in seq[1:]:
        if x0 <= p[0] <= x1:
            kept.append(p)
            continue
        q = kept[-1]
        bound = x1 if p[0] > x1 else x0
        t = (bound - q[0]) / (p[0] - q[0]) if p[0] != q[0] else 0.0
        exit_pt = (bound, q[1] + t * (p[1] - q[1]))
        kept.append(exit_pt)
        return (kept if forward else kept[::-1]), exit_pt, (1 if bound == x1 else -1)
    # Never left the band (cannot happen for whole layers): end where the line ends.
    last = kept[-1]
    return (kept if forward else kept[::-1]), last, (1 if last[0] >= (x0 + x1) / 2 else -1)


def _stub_lines(items: list[tuple[str, bool, EdgePath]], part_of) -> tuple[list[str], int]:
    """Text for one stub: the far item and its part, then the link's register reference and relation."""
    outgoing = items[0][1]
    lead = "→ " if outgoing else "from "
    if len(items) == 1:
        far, _, e = items[0]
        head = wrap(f"{lead}{far}, part {part_of(far)[1]}", STUB_TEXT_W, EDGE_LABEL_FS, 4, bold=True)
        rest: list[str] = []
        for ln in e.label_lines:
            rest += wrap(ln, STUB_TEXT_W, EDGE_LABEL_FS, 3)
        return head + rest, len(head)
    groups: dict[object, tuple[str, list[str]]] = {}
    for far, _, _e in items:
        key, text = part_of(far)
        fars = groups.setdefault(key, (text, []))[1]
        if far not in fars:
            fars.append(far)
    head = []
    for text, fars in groups.values():
        head += wrap(f"{lead}{', '.join(fars)}, part {text}", STUB_TEXT_W, EDGE_LABEL_FS, 8, bold=True)
    refs = [e.label_lines[0] for _f, _o, e in items if e.label_lines]
    rest = wrap(", ".join(dict.fromkeys(refs)), STUB_TEXT_W, EDGE_LABEL_FS, 8) if refs else []
    return head + rest, len(head)


def _stub_size(lines: list[str], bold_lines: int) -> tuple[float, float]:
    w = max(text_width(ln, EDGE_LABEL_FS, bold=(k < bold_lines)) for k, ln in enumerate(lines)) + 10
    return max(w, 24.0), EDGE_LABEL_LINE_H * len(lines) + 6


def _stack(items: list[tuple[float, float]]) -> list[float]:
    """Tops for boxes of heights h_i wanted at centres c_i, kept in order with STUB_GAP between them."""
    offsets, acc = [], 0.0
    for _c, h in items:
        offsets.append(acc)
        acc += h + STUB_GAP
    blocks: list[list[float]] = []
    for (c, h), o in zip(items, offsets):
        blocks.append([c - h / 2 - o, 1.0])
        while len(blocks) > 1 and blocks[-2][0] > blocks[-1][0]:
            m2, c2 = blocks.pop()
            m1, c1 = blocks.pop()
            blocks.append([(m1 * c1 + m2 * c2) / (c1 + c2), c1 + c2])
    zs: list[float] = []
    for mean, count in blocks:
        zs.extend([mean] * int(count))
    return [round(z + o, 2) for z, o in zip(zs, offsets)]


def part_scene(lay: Layout, ids: set[str], layers: tuple[int, int], part_of, polylines=None) -> Scene:
    """One part: the nodes ``ids`` (whole columns ``layers``, or a section of one column) and their links.

    A link with both ends here is drawn whole, label included. A link to an item on another part is cut where it
    leaves the part's columns and ends in a stub naming the far item and its part (``part_of(id) -> (key, text)``).
    Links between two other parts are not drawn here.
    """
    a, b = layers
    x0, x1 = column_x(a) - CUT_PAD, column_x(b) + NODE_W + CUT_PAD
    polylines = polylines if polylines is not None else {e.id: edge_polyline(e) for e in lay.edges}
    nodes = [n for n in lay.nodes if n.id in ids]
    ys = [v for n in nodes for v in (n.y, n.y + n.h)]
    lines, arrows, labels = [], [], []
    groups: dict[tuple[str, int, bool], list[tuple[str, bool, EdgePath, Point]]] = {}
    for e in lay.edges:
        s_in, d_in = e.src in ids, e.dst in ids
        if not (s_in or d_in):
            continue
        pts = polylines[e.id]
        if s_in and d_in:
            lines.append((pts, e.dashed))
            arrows.append((e.arrow_tip, e.arrow_dir))
            ys += [p[1] for p in pts]
            if e.label_box:
                labels.append((e.label_box, e.label_lines))
                ys += [e.label_box[1], e.label_box[1] + e.label_box[3]]
            continue
        piece, exit_pt, side = _cut(pts, x0, x1, forward=s_in)
        lines.append((piece, e.dashed))
        if d_in:
            arrows.append((e.arrow_tip, e.arrow_dir))
        ys += [p[1] for p in piece]
        here, far = (e.src, e.dst) if s_in else (e.dst, e.src)
        groups.setdefault((here, side, s_in), []).append((far, s_in, e, exit_pt))

    stubs: list[Stub] = []
    for side in (-1, 1):
        entries = []
        for key, items in groups.items():
            if key[1] != side:
                continue
            text, bold = _stub_lines([(f, o, e) for f, o, e, _p in items], part_of)
            w, h = _stub_size(text, bold)
            cy = sum(p[1] for *_r, p in items) / len(items)
            entries.append((cy, h, w, text, bold, items))
        entries.sort(key=lambda t: t[0])  # stable: ties keep edge order
        tops = _stack([(cy, h) for cy, h, *_r in entries])
        for top, (_cy, h, w, text, bold, items) in zip(tops, entries):
            bx = x1 + STUB_LEAD if side == 1 else x0 - STUB_LEAD - w
            anchor = (bx if side == 1 else bx + w, round(top + h / 2, 2))
            outgoing = items[0][1]
            stubs.append(Stub(box=(round(bx, 2), top, round(w, 2), round(h, 2)), lines=text, bold_lines=bold,
                              side=side, connectors=[[p, anchor] for *_r, p in items],
                              arrow=(anchor, side) if outgoing else None))
            ys += [top, top + h]

    bx0 = min([x0] + [s.box[0] for s in stubs])
    bx1 = max([x1] + [s.box[0] + s.box[2] for s in stubs])
    by0 = min(ys, default=0.0) - 4
    by1 = max(ys, default=0.0) + 4
    return Scene(nodes=nodes, lines=lines, arrows=arrows, labels=labels, stubs=stubs,
                 bbox=(round(bx0, 2), round(by0, 2), round(bx1, 2), round(by1, 2)), layers=layers)


def plan_parts(lay: Layout, max_w: float, max_h: float) -> list[Scene] | None:
    """Split ``lay`` into parts that each fit ``max_w`` x ``max_h`` layout units, or None if some item cannot.

    Parts are consecutive bands of whole columns (layers), left to right, as many columns per part as fit. A
    single column taller than a page is printed in sections, top to bottom, cut only between items. Parts are
    planned left to right; a stub to an item not yet placed is measured with the widest part number, so the
    final stubs (with real numbers, and links to the same part merged) are never larger than planned.
    """
    polylines = {e.id: edge_polyline(e) for e in lay.edges}
    placeholder = "9" * max(2, len(str(len(lay.nodes))))
    part_no: dict[str, int] = {}

    def provisional(nid: str):
        return ("n", part_no[nid]) if nid in part_no else ("?", nid), str(part_no.get(nid, placeholder))

    def final(nid: str):
        return part_no[nid], str(part_no[nid])

    def fits(sc: Scene) -> bool:
        return sc.width <= max_w + 1e-6 and sc.height <= max_h + 1e-6

    columns: list[list[NodeBox]] = [[] for _ in range(lay.n_layers)]
    for n in lay.nodes:
        columns[n.layer].append(n)
    for col in columns:
        col.sort(key=lambda n: (n.y, n.id))

    plan: list[tuple[tuple[int, int], list[str], tuple[int, int]]] = []

    def place(layers, ids, section=(1, 1)):
        plan.append((layers, ids, section))
        for nid in ids:
            part_no[nid] = len(plan)

    a = 0
    while a < lay.n_layers:
        best = None
        b = a
        while b < lay.n_layers:
            ids = [n.id for li in range(a, b + 1) for n in columns[li]]
            if fits(part_scene(lay, set(ids), (a, b), provisional, polylines)):
                best = (b, ids)
                b += 1
            else:
                break
        if best:
            if best[1]:
                place((a, best[0]), best[1])
            a = best[0] + 1
            continue
        sections = _sections(lay, columns[a], a, provisional, polylines, fits)
        if sections is None:
            return None
        for k, ids in enumerate(sections, start=1):
            place((a, a), ids, (k, len(sections)))
        a += 1

    scenes = []
    for layers, ids, section in plan:
        sc = part_scene(lay, set(ids), layers, final, polylines)
        if not fits(sc):
            return None
        sc.section = section
        scenes.append(sc)
    return scenes


def _sections(lay: Layout, column: list[NodeBox], li: int, part_of, polylines, fits) -> list[list[str]] | None:
    """Cut one tall column, top to bottom between items, into the fewest sections that fit, as even as fit."""
    ids = [n.id for n in column]

    def ok(chunk: list[str]) -> bool:
        return fits(part_scene(lay, set(chunk), (li, li), part_of, polylines))

    greedy: list[list[str]] = []
    cur: list[str] = []
    for nid in ids:
        if ok(cur + [nid]):
            cur.append(nid)
            continue
        if not cur:
            return None
        greedy.append(cur)
        cur = [nid]
        if not ok(cur):
            return None
    if cur:
        greedy.append(cur)
    k = len(greedy)
    size, extra = divmod(len(ids), k)
    even, start = [], 0
    for j in range(k):
        n = size + (1 if j < extra else 0)
        even.append(ids[start:start + n])
        start += n
    return even if all(ok(chunk) for chunk in even) else greedy
