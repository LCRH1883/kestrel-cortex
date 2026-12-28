"""Deterministic diagram layout and SVG writer for frozen analysis exports.

No Graphviz: a small layered (Sugiyama-style) layout written here, left to right by edge direction.

1. Cycles are broken by reversing DFS back edges (visited in input order), so every drawn edge still points at
   its real target.
2. Layers by longest path; nodes without predecessors are pulled next to their nearest successor.
3. Edges spanning several layers get invisible waypoints, so a line never runs through a box.
4. Order inside a layer by repeated barycentre sweeps; ties keep input order.
5. Vertical positions follow the neighbours' centres with a fixed minimum gap.
6. Edge labels sit on their curve inside the gap between two layers, at the first candidate spot that touches
   no box and no other label.

The same ``Layout`` geometry is drawn into the SVG here and into the PDF by ``export_render``. For print, a layout
too large for one page at 9 pt is split by ``plan_parts`` into parts (bands of whole columns; a too-tall column in
sections between items); a link to another part is cut at the part's edge and ends in a stub naming the far item
and its part. The SVG always holds the whole layout. Every text is
escaped; the SVG has no script, no foreignObject, no href, no comments and no metadata.
"""

from __future__ import annotations

# Moved to modules of their own; still imported from here.
from .export_svg_text import (  # noqa: F401
    _CTRL,
    ARROW,
    ARROW_STEP,
    DUMMY_H,
    EDGE_LABEL_FS,
    EDGE_LABEL_LINE_H,
    EDGE_LABEL_W,
    FONT_FAMILY,
    HEADER_FS,
    HEADER_H,
    KIND_STYLE,
    LABEL_FS,
    LAYER_GAP,
    LINE_H,
    MARGIN,
    MAX_LABEL_LINES,
    MAX_PORT_NODE_H,
    NODE_GAP,
    NODE_PAD,
    NODE_W,
    PORT_PAD,
    SHAPE_WORDS,
    _estimate,
    _metrics,
    clean,
    esc,
    kind_style,
    text_width,
    wrap,
)
from .export_svg_layout import (  # noqa: F401
    EdgePath,
    Layout,
    NodeBox,
    _align_layer,
    _bary,
    _curve,
    _cy,
    _label_size,
    _layer_height,
    _node_height,
    _overlap,
    _place_label,
    _place_self_loop_label,
    _y_at_x,
    bezier_point,
    layout,
)
from .export_svg_parts import (  # noqa: F401
    CUT_PAD,
    FLAT_STEPS,
    STUB_GAP,
    STUB_LEAD,
    STUB_TEXT_W,
    Point,
    Scene,
    Stub,
    _cut,
    _sections,
    _stack,
    _stub_lines,
    _stub_size,
    column_x,
    edge_polyline,
    full_scene,
    part_scene,
    plan_parts,
)


# ---------------------------------------------------------------- builders from snapshot data


def relationship_layout(diagram: dict) -> Layout:
    nodes = []
    for n in diagram.get("nodes") or []:
        _, words = kind_style(n.get("kind", ""))
        nodes.append({"id": n["id"], "header": f"{n['id']} · {words}", "label": n.get("label", ""),
                      "kind": n.get("kind", "")})
    edges = []
    for e in diagram.get("edges") or []:
        label = clean(e.get("label", ""))
        lines = [clean(e.get("register") or "")]
        lines += wrap(label, EDGE_LABEL_W, EDGE_LABEL_FS, 2) if label else []
        edges.append({"id": e["id"], "from": e["from"], "to": e["to"], "label_lines": [x for x in lines if x]})
    return layout(nodes, edges)


def proof_step_layout(step: dict) -> Layout:
    """Premises -> group -> conclusion; challenges point at the conclusion with a dashed line."""
    nodes = [{"id": "C", "header": f"{clean(step.get('local_id'))} · Conclusion",
              "label": step.get("conclusion", ""), "kind": "conclusion"}]
    edges = []
    for gi, g in enumerate(step.get("groups") or [], start=1):
        gid = f"G{gi}"
        head = " · ".join(x for x in (clean(g.get("label")), clean(g.get("kind_label"))) if x) or f"Group {gi}"
        nodes.append({"id": gid, "header": "Group", "label": head, "kind": "group"})
        edges.append({"id": f"{gid}-C", "from": gid, "to": "C", "label_lines": ["supports"]})
        for pi, p in enumerate(g.get("premises") or [], start=1):
            pid = f"{gid}P{pi}"
            refs = ", ".join(p.get("sources") or [])
            header = f"Premise {gi}.{pi}" + (f" · {refs}" if refs else "")
            nodes.append({"id": pid, "header": header, "label": p.get("label", ""), "kind": "premise"})
            edges.append({"id": f"{pid}-{gid}", "from": pid, "to": gid, "label_lines": []})
    for ci, c in enumerate(step.get("challenges") or [], start=1):
        cid = f"X{ci}"
        by = clean(c.get("by"))
        header = f"Challenge {ci}" + (f" · {by}" if by else "")
        label = " — ".join(x for x in (clean(c.get("kind_label")), clean(c.get("reasoning"))) if x)
        nodes.append({"id": cid, "header": header, "label": label, "kind": "challenge"})
        edges.append({"id": f"{cid}-C", "from": cid, "to": "C", "label_lines": ["challenges"], "dashed": True})
    return layout(nodes, edges)


# ---------------------------------------------------------------- SVG serialisation


def _f(v: float) -> str:
    s = f"{v:.2f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def shape_path(b: NodeBox) -> list[str]:
    """SVG elements (strings) for a node outline."""
    x, y, w, h = b.x, b.y, b.w, b.h
    stroke = 'fill="#ffffff" stroke="#1f2933"'
    if b.shape == "rounded":
        return [f'<rect x="{_f(x)}" y="{_f(y)}" width="{_f(w)}" height="{_f(h)}" rx="10" {stroke} stroke-width="1.2"/>']
    if b.shape == "pill":
        r = min(h / 2, 22)
        return [f'<rect x="{_f(x)}" y="{_f(y)}" width="{_f(w)}" height="{_f(h)}" rx="{_f(r)}" {stroke} stroke-width="1.2"/>']
    if b.shape == "double":
        return [
            f'<rect x="{_f(x)}" y="{_f(y)}" width="{_f(w)}" height="{_f(h)}" {stroke} stroke-width="1.2"/>',
            f'<rect x="{_f(x + 3)}" y="{_f(y + 3)}" width="{_f(w - 6)}" height="{_f(h - 6)}" fill="none" stroke="#1f2933" stroke-width="1"/>',
        ]
    if b.shape == "thick":
        return [f'<rect x="{_f(x)}" y="{_f(y)}" width="{_f(w)}" height="{_f(h)}" {stroke} stroke-width="2.6"/>']
    if b.shape == "dashed":
        return [f'<rect x="{_f(x)}" y="{_f(y)}" width="{_f(w)}" height="{_f(h)}" {stroke} stroke-width="1.2" stroke-dasharray="5 3"/>']
    if b.shape == "notched":
        c = 8
        pts = [(x + c, y), (x + w - c, y), (x + w, y + c), (x + w, y + h - c), (x + w - c, y + h), (x + c, y + h),
               (x, y + h - c), (x, y + c)]
        return [f'<polygon points="{" ".join(f"{_f(px)},{_f(py)}" for px, py in pts)}" {stroke} stroke-width="1.2"/>']
    if b.shape == "folded":
        c = 10
        pts = [(x, y), (x + w - c, y), (x + w, y + c), (x + w, y + h), (x, y + h)]
        return [
            f'<polygon points="{" ".join(f"{_f(px)},{_f(py)}" for px, py in pts)}" {stroke} stroke-width="1.2"/>',
            f'<polyline points="{_f(x + w - c)},{_f(y)} {_f(x + w - c)},{_f(y + c)} {_f(x + w)},{_f(y + c)}" fill="none" stroke="#1f2933" stroke-width="1"/>',
        ]
    if b.shape == "bar":
        return [
            f'<rect x="{_f(x)}" y="{_f(y)}" width="{_f(w)}" height="{_f(h)}" {stroke} stroke-width="1.2"/>',
            f'<rect x="{_f(x)}" y="{_f(y)}" width="5" height="{_f(h)}" fill="#1f2933" stroke="none"/>',
        ]
    return [f'<rect x="{_f(x)}" y="{_f(y)}" width="{_f(w)}" height="{_f(h)}" {stroke} stroke-width="1.2"/>']


def arrow_points(tip: tuple[float, float], direction: int) -> list[tuple[float, float]]:
    x, y = tip
    if direction == 0:  # self loop: arrow pointing down
        return [(x, y), (x - ARROW / 2, y - ARROW), (x + ARROW / 2, y - ARROW)]
    back = -direction * ARROW
    return [(x, y), (x + back, y - ARROW / 2), (x + back, y + ARROW / 2)]


def svg_document(lay: Layout, *, title: str, stamp: str, caption_lines: list[str]) -> bytes:
    """A standalone SVG: stamp and title above, the diagram, then the shape key and caption below."""
    top = 58.0
    key = [f"{kind}: {shape}" for kind, shape in lay.shapes_used()]
    key_text = "Shapes — " + "; ".join(key) if key else ""
    bottom_lines = [ln for ln in [key_text, *caption_lines] if ln]
    width = max(lay.width, 640.0)
    wrapped_bottom: list[str] = []
    for ln in bottom_lines:
        wrapped_bottom += wrap(ln, width - 2 * MARGIN, 10, 4)
    height = top + lay.height + 14 * len(wrapped_bottom) + 18
    out: list[str] = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{_f(width)}" height="{_f(height)}" '
        f'viewBox="0 0 {_f(width)} {_f(height)}" font-family="{esc(FONT_FAMILY)}" role="img">',
        f"<title>{esc(title)}</title>",
        f'<rect x="0" y="0" width="{_f(width)}" height="{_f(height)}" fill="#ffffff"/>',
        f'<text x="{_f(MARGIN)}" y="22" font-size="11" font-weight="bold" fill="#111111">{esc(stamp)}</text>',
        f'<text x="{_f(MARGIN)}" y="42" font-size="14" font-weight="bold" fill="#111111">{esc(title)}</text>',
        f'<g transform="translate(0 {_f(top)})">',
    ]
    for e in lay.edges:
        d = f"M{_f(e.segments[0][0][0])} {_f(e.segments[0][0][1])}"
        for _, c1, c2, p in e.segments:
            d += f" C{_f(c1[0])} {_f(c1[1])} {_f(c2[0])} {_f(c2[1])} {_f(p[0])} {_f(p[1])}"
        dash = ' stroke-dasharray="6 4"' if e.dashed else ""
        out.append(f'<path d="{d}" fill="none" stroke="#3e4c59" stroke-width="1.3"{dash}/>')
        pts = arrow_points(e.arrow_tip, e.arrow_dir)
        out.append(f'<polygon points="{" ".join(f"{_f(px)},{_f(py)}" for px, py in pts)}" fill="#3e4c59"/>')
    for n in lay.nodes:
        out.extend(shape_path(n))
        tx = n.x + NODE_PAD + (4 if n.shape == "bar" else 0)
        ty = n.y + NODE_PAD + HEADER_FS
        out.append(f'<text x="{_f(tx)}" y="{_f(ty)}" font-size="{_f(HEADER_FS)}" font-weight="bold" fill="#3e4c59">{esc(n.header)}</text>')
        for k, ln in enumerate(n.lines):
            out.append(
                f'<text x="{_f(tx)}" y="{_f(n.y + NODE_PAD + HEADER_H + LABEL_FS + k * LINE_H)}" '
                f'font-size="{_f(LABEL_FS)}" fill="#111111">{esc(ln)}</text>'
            )
    for e in lay.edges:
        if not e.label_box:
            continue
        x, y, w, h = e.label_box
        out.append(f'<rect x="{_f(x)}" y="{_f(y)}" width="{_f(w)}" height="{_f(h)}" rx="3" fill="#ffffff" stroke="#9aa5b1" stroke-width="0.8"/>')
        for k, ln in enumerate(e.label_lines):
            weight = ' font-weight="bold"' if k == 0 else ""
            out.append(
                f'<text x="{_f(x + 5)}" y="{_f(y + 3 + EDGE_LABEL_FS + k * EDGE_LABEL_LINE_H)}" '
                f'font-size="{_f(EDGE_LABEL_FS)}"{weight} fill="#111111">{esc(ln)}</text>'
            )
    out.append("</g>")
    y = top + lay.height + 12
    for ln in wrapped_bottom:
        out.append(f'<text x="{_f(MARGIN)}" y="{_f(y)}" font-size="10" fill="#3e4c59">{esc(ln)}</text>')
        y += 14
    out.append("</svg>")
    return ("\n".join(out) + "\n").encode("utf-8")


def svg_fragment(svg: bytes) -> str:
    """Inline form for HTML: drop the XML declaration."""
    text = svg.decode("utf-8")
    if text.startswith("<?xml"):
        text = text.split("\n", 1)[1]
    return text
