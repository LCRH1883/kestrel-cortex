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

import html
import re
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

DEJAVU_REG = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
DEJAVU_BOLD = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")

FONT_FAMILY = "DejaVu Sans, Verdana, Arial, sans-serif"

NODE_W = 164.0
NODE_PAD = 8.0
HEADER_FS = 10.0
LABEL_FS = 12.0
LINE_H = 15.0
HEADER_H = 15.0
MAX_LABEL_LINES = 6
LAYER_GAP = 128.0
NODE_GAP = 26.0
DUMMY_H = 14.0
EDGE_LABEL_FS = 10.0
EDGE_LABEL_W = 100.0
EDGE_LABEL_LINE_H = 12.5
MARGIN = 24.0
ARROW = 8.0
PORT_PAD = 10.0
ARROW_STEP = ARROW + 2.0  # minimum vertical pitch between incoming arrowheads on a node's edge
MAX_PORT_NODE_H = 280.0  # cap node height growth so a single node still fits one A4 page at 9 pt

_CTRL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

# Node kind -> (shape, words). Shape is drawn as well as the kind written inside the box: never colour alone.
KIND_STYLE = {
    "incident": ("double", "Incident"),
    "event": ("rounded", "Event"),
    "party": ("pill", "Party"),
    "person": ("pill", "Person"),
    "claim": ("notched", "Allegation"),
    "element": ("notched", "Element"),
    "prop": ("bar", "Proposition"),
    "proposition": ("bar", "Proposition"),
    "anchor": ("folded", "Source"),
    "source": ("folded", "Source"),
    "use": ("folded", "Source use"),
    "pin": ("thick", "Authority"),
    "authority": ("thick", "Authority"),
    "conclusion": ("thick", "Conclusion"),
    "group": ("rounded", "Group"),
    "premise": ("plain", "Premise"),
    "challenge": ("dashed", "Challenge"),
}

SHAPE_WORDS = {
    "double": "double border",
    "rounded": "rounded box",
    "pill": "oval ends",
    "notched": "cut corners",
    "bar": "bar on the left",
    "folded": "folded corner",
    "thick": "heavy border",
    "dashed": "dashed border",
    "plain": "plain box",
}


def clean(text: object) -> str:
    """Text safe for XML 1.0 and PDF: no control characters, normalised newlines."""
    s = "" if text is None else str(text)
    s = s.replace("\r\n", "\n").replace("\r", "\n").replace("\t", " ")
    return _CTRL.sub(" ", s)


def esc(text: object) -> str:
    return html.escape(clean(text), quote=True)


def kind_style(kind: str) -> tuple[str, str]:
    key = (kind or "").strip().lower()
    if key in KIND_STYLE:
        return KIND_STYLE[key]
    words = key.replace("_", " ").strip().capitalize() or "Item"
    return ("plain", words)


# ---------------------------------------------------------------- text metrics


@lru_cache(maxsize=2)
def _metrics(bold: bool) -> tuple[dict[int, int], int] | None:
    path = DEJAVU_BOLD if bold else DEJAVU_REG
    if not path.exists():
        return None
    try:
        from fontTools.ttLib import TTFont

        font = TTFont(str(path), lazy=True)
        cmap = font.getBestCmap() or {}
        hmtx = font["hmtx"]
        upm = font["head"].unitsPerEm
        widths = {cp: hmtx[name][0] for cp, name in cmap.items() if name in hmtx.metrics}
        return widths, upm
    except Exception:  # pragma: no cover - metrics are only a refinement
        return None


def text_width(text: str, size: float, *, bold: bool = False) -> float:
    m = _metrics(bold)
    if m is None:
        return sum(_estimate(ch) for ch in text) * size
    widths, upm = m
    default = widths.get(ord("n"), int(upm * 0.6))
    return sum(widths.get(ord(ch), default) for ch in text) * size / upm


def _estimate(ch: str) -> float:
    if ch in "il.,:;'|!()[]{} ":
        return 0.34
    if ch.isupper() or ch in "mwMW@%":
        return 0.78
    return 0.62


def wrap(text: str, max_w: float, size: float, max_lines: int, *, bold: bool = False) -> list[str]:
    """Greedy word wrap by measured width; long words are split; overflow ends with an ellipsis."""
    words = clean(text).split()
    lines: list[str] = []
    cur = ""
    for word in words:
        while text_width(word, size, bold=bold) > max_w:
            cut = len(word)
            while cut > 1 and text_width(word[:cut], size, bold=bold) > max_w:
                cut -= 1
            if cur:
                lines.append(cur)
                cur = ""
            lines.append(word[:cut])
            word = word[cut:]
        trial = f"{cur} {word}" if cur else word
        if text_width(trial, size, bold=bold) <= max_w:
            cur = trial
        else:
            if cur:
                lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        last = lines[-1]
        while last and text_width(last + "…", size, bold=bold) > max_w:
            last = last[:-1].rstrip()
        lines[-1] = last + "…"
    return lines or [""]


# ---------------------------------------------------------------- geometry


@dataclass
class NodeBox:
    id: str
    header: str
    lines: list[str]
    shape: str
    x: float = 0.0
    y: float = 0.0
    w: float = NODE_W
    h: float = 0.0
    dummy: bool = False
    layer: int = 0
    kind_words: str = ""


@dataclass
class EdgePath:
    id: str
    segments: list[tuple[tuple[float, float], tuple[float, float], tuple[float, float], tuple[float, float]]]
    label_lines: list[str]
    label_box: tuple[float, float, float, float] | None
    arrow_tip: tuple[float, float]
    arrow_dir: int  # +1 arrow points right, -1 left
    dashed: bool = False
    src: str = ""  # real source node id (segments always run from src to dst; the arrow is at dst)
    dst: str = ""


@dataclass
class Layout:
    width: float
    height: float
    nodes: list[NodeBox] = field(default_factory=list)
    edges: list[EdgePath] = field(default_factory=list)
    n_layers: int = 0

    def shapes_used(self) -> list[tuple[str, str]]:
        """(kind words, shape words) for the key, in first-use order."""
        seen: dict[str, str] = {}
        for n in self.nodes:
            if n.dummy:
                continue
            if n.kind_words and n.kind_words not in seen:
                seen[n.kind_words] = SHAPE_WORDS.get(n.shape, n.shape)
        return list(seen.items())


def _node_height(lines: list[str]) -> float:
    return NODE_PAD * 2 + HEADER_H + LINE_H * len(lines)


def layout(nodes: list[dict], edges: list[dict]) -> Layout:
    """Lay out ``nodes`` [{id, header, label, kind}] and ``edges`` [{id, from, to, label, dashed?}]."""
    boxes: dict[str, NodeBox] = {}
    order_in: list[str] = []
    for n in nodes:
        nid = str(n["id"])
        if nid in boxes:
            continue
        shape, words = kind_style(n.get("kind", ""))
        lines = wrap(n.get("label", ""), NODE_W - 2 * NODE_PAD - 4, LABEL_FS, MAX_LABEL_LINES)
        boxes[nid] = NodeBox(id=nid, header=clean(n.get("header", "")), lines=lines, shape=n.get("shape") or shape,
                             kind_words=words)
        boxes[nid].h = _node_height(lines)
        order_in.append(nid)

    real_edges = [e for e in edges if str(e["from"]) in boxes and str(e["to"]) in boxes]

    # 1. break cycles (DFS in input order)
    succ: dict[str, list[tuple[str, int]]] = {nid: [] for nid in order_in}
    for i, e in enumerate(real_edges):
        succ[str(e["from"])].append((str(e["to"]), i))
    reversed_edges: set[int] = set()
    state: dict[str, int] = {}

    for root in order_in:
        if root in state:
            continue
        stack: list[tuple[str, int]] = [(root, 0)]
        state[root] = 1
        while stack:
            v, idx = stack[-1]
            if idx < len(succ[v]):
                stack[-1] = (v, idx + 1)
                w, ei = succ[v][idx]
                if w == v:
                    continue
                if state.get(w) == 1:
                    reversed_edges.add(ei)
                elif w not in state:
                    state[w] = 1
                    stack.append((w, 0))
            else:
                state[v] = 2
                stack.pop()

    dag: list[tuple[str, str, int]] = []  # (upper-layer-from, to, edge index)
    in_left: dict[str, int] = {}
    in_right: dict[str, int] = {}
    self_loops: dict[str, list[tuple[int, list[str]]]] = {}
    for i, e in enumerate(real_edges):
        a, b = str(e["from"]), str(e["to"])
        if a == b:
            lines = [ln for ln in (clean(x) for x in (e.get("label_lines") or [])) if ln]
            self_loops.setdefault(a, []).append((i, lines))
            continue
        if i in reversed_edges:
            a, b = b, a
            in_right[a] = in_right.get(a, 0) + 1
        else:
            in_left[b] = in_left.get(b, 0) + 1
        dag.append((a, b, i))

    # Give nodes with many incoming links enough vertical edge length to spread their arrowheads.
    for nid in order_in:
        max_in = max(in_left.get(nid, 0), in_right.get(nid, 0))
        if max_in > 1:
            needed = 2 * PORT_PAD + (max_in - 1) * ARROW_STEP
            boxes[nid].h = max(boxes[nid].h, min(needed, MAX_PORT_NODE_H))

    # Reserve vertical headroom above nodes with self-loops so each loop and its label stay clear.
    top_pad: dict[str, float] = {}
    loop_geom: dict[int, tuple[float, float]] = {}  # edge index -> (lift, label_top_offset_above_node)
    for nid, loops in self_loops.items():
        used = 0.0
        for k, (ei, lines) in enumerate(loops):
            lift = max(34.0 + k * 20.0, (used + 10.0) / 0.75 if k else 34.0)
            apex = 0.75 * lift
            if lines:
                _, lh = _label_size(lines)
                top_off = apex + 4.0 + lh
            else:
                top_off = apex + 4.0
            loop_geom[ei] = (lift, top_off)
            used = top_off + 4.0
        top_pad[nid] = used

    # 2. longest-path layering, then pull sources next to their successors
    preds: dict[str, list[str]] = {nid: [] for nid in order_in}
    succs: dict[str, list[str]] = {nid: [] for nid in order_in}
    for a, b, _ in dag:
        preds[b].append(a)
        succs[a].append(b)
    layer: dict[str, int] = {}

    def depth(v: str) -> int:
        # iterative longest path from sources
        if v in layer:
            return layer[v]
        stack = [v]
        while stack:
            x = stack[-1]
            pending = [p for p in preds[x] if p not in layer]
            if pending:
                stack.extend(pending)
                continue
            layer[x] = max((layer[p] + 1 for p in preds[x]), default=0)
            stack.pop()
        return layer[v]

    for nid in order_in:
        depth(nid)
    for nid in order_in:
        if not preds[nid] and succs[nid]:
            layer[nid] = max(0, min(layer[s] for s in succs[nid]) - 1)
    if layer:
        low = min(layer.values())
        for nid in layer:
            layer[nid] -= low

    # 3. waypoints for long edges
    chains: dict[int, list[str]] = {}
    for a, b, i in dag:
        chain = [a]
        for k in range(layer[a] + 1, layer[b]):
            did = f"__d{i}_{k}"
            boxes[did] = NodeBox(id=did, header="", lines=[], shape="dummy", w=0.0, h=DUMMY_H, dummy=True)
            layer[did] = k
            chain.append(did)
        chain.append(b)
        chains[i] = chain

    n_layers = max(layer.values(), default=-1) + 1
    layers: list[list[str]] = [[] for _ in range(n_layers)]
    for nid in order_in:
        layers[layer[nid]].append(nid)
    for i in sorted(chains):
        for did in chains[i][1:-1]:
            layers[layer[did]].append(did)

    up: dict[str, list[str]] = {nid: [] for nid in boxes}
    down: dict[str, list[str]] = {nid: [] for nid in boxes}
    for chain in chains.values():
        for u, v in zip(chain, chain[1:]):
            down[u].append(v)
            up[v].append(u)

    # 4. barycentre ordering
    pos: dict[str, int] = {}

    def index_layers():
        for lay in layers:
            for k, nid in enumerate(lay):
                pos[nid] = k

    index_layers()
    for _ in range(6):
        for li in range(1, n_layers):
            layers[li].sort(key=lambda v: (_bary(up[v], pos, pos[v]), pos[v]))
            index_layers()
        for li in range(n_layers - 2, -1, -1):
            layers[li].sort(key=lambda v: (_bary(down[v], pos, pos[v]), pos[v]))
            index_layers()

    # 5. coordinates
    for li, lay in enumerate(layers):
        x = MARGIN + li * (NODE_W + LAYER_GAP)
        for nid in lay:
            b = boxes[nid]
            b.layer = li
            b.x = x + (NODE_W / 2 if b.dummy else 0.0)
    for lay in layers:
        y = 0.0
        for nid in lay:
            y += top_pad.get(nid, 0.0)
            boxes[nid].y = y
            y += boxes[nid].h + NODE_GAP
    tallest = max((_layer_height(lay, boxes, top_pad) for lay in layers), default=0.0)
    for lay in layers:
        shift = (tallest - _layer_height(lay, boxes, top_pad)) / 2
        for nid in lay:
            boxes[nid].y += shift

    for _ in range(4):
        for li in list(range(1, n_layers)) + list(range(n_layers - 2, -1, -1)):
            nbrs = {nid: up[nid] + down[nid] for nid in layers[li]}
            _align_layer(layers[li], boxes, nbrs, top_pad)

    min_y = min((b.y - top_pad.get(b.id, 0.0) for b in boxes.values()), default=0.0)
    for b in boxes.values():
        b.y += MARGIN - min_y

    # 6. edges: ports, curves, labels
    out_ports: dict[str, list[tuple[float, int]]] = {}
    in_ports: dict[str, list[tuple[float, int]]] = {}
    for i, chain in chains.items():
        nxt, prv = boxes[chain[1]], boxes[chain[-2]]
        out_ports.setdefault(chain[0], []).append((_cy(nxt), i))
        in_ports.setdefault(chain[-1], []).append((_cy(prv), i))
    port_y: dict[tuple[str, int, str], float] = {}
    for side, ports in (("out", out_ports), ("in", in_ports)):
        for nid, lst in ports.items():
            lst.sort()
            b = boxes[nid]
            if len(lst) == 1:
                port_y[(nid, lst[0][1], side)] = round(_cy(b), 2)
                continue
            span = max(0.0, b.h - 2 * PORT_PAD)
            step = min(14.0, span / (len(lst) - 1))
            for k, (_, i) in enumerate(lst):
                port_y[(nid, i, side)] = round(_cy(b) + (k - (len(lst) - 1) / 2) * step, 2)

    placed: list[tuple[float, float, float, float]] = [
        (b.x, b.y, b.w, b.h) for b in boxes.values() if not b.dummy
    ]
    edge_paths: list[EdgePath] = []
    for i, e in enumerate(real_edges):
        a, b = str(e["from"]), str(e["to"])
        label_lines = [
            ln for ln in (clean(x) for x in (e.get("label_lines") or [])) if ln
        ]
        dashed = bool(e.get("dashed"))
        if a == b:
            nb = boxes[a]
            lift, top_off = loop_geom[i]
            p0 = (round(nb.x + nb.w * 0.65, 2), nb.y)
            p1 = (round(nb.x + nb.w * 0.35, 2), nb.y)
            seg = (p0, (round(p0[0] + 20, 2), round(p0[1] - lift, 2)),
                   (round(p1[0] - 20, 2), round(p1[1] - lift, 2)), p1)
            box = None
            if label_lines:
                lw, lh = _label_size(label_lines)
                box = _place_self_loop_label(nb, top_off, lw, lh, placed)
                placed.append(box)
            edge_paths.append(EdgePath(id=str(e["id"]), segments=[seg], label_lines=label_lines,
                                       label_box=box, arrow_tip=p1, arrow_dir=0, dashed=dashed, src=a, dst=b))
            continue
        chain = chains[i]
        pts: list[tuple[float, float]] = []
        first, last = boxes[chain[0]], boxes[chain[-1]]
        pts.append((first.x + first.w, port_y[(chain[0], i, "out")]))
        for did in chain[1:-1]:
            pts.append((boxes[did].x, _cy(boxes[did])))
        pts.append((last.x, port_y[(chain[-1], i, "in")]))
        segs = [_curve(p, q) for p, q in zip(pts, pts[1:])]
        is_rev = i in reversed_edges
        if is_rev:
            segs = [(d, c, bb, aa) for (aa, bb, c, d) in reversed(segs)]
        tip = segs[-1][3]
        arrow_dir = -1 if is_rev else 1
        box = None
        if label_lines:
            box = _place_label(segs, label_lines, placed)
            placed.append(box)
        edge_paths.append(EdgePath(id=str(e["id"]), segments=segs, label_lines=label_lines, label_box=box,
                                   arrow_tip=tip, arrow_dir=arrow_dir, dashed=dashed, src=a, dst=b))

    real = [b for b in boxes.values() if not b.dummy]
    width = max((b.x + b.w for b in real), default=0.0) + MARGIN
    height = max((b.y + b.h for b in boxes.values()), default=0.0) + MARGIN
    for bx in placed:
        width = max(width, bx[0] + bx[2] + MARGIN)
        height = max(height, bx[1] + bx[3] + MARGIN)
    ordered = [boxes[nid] for nid in order_in]
    return Layout(width=round(width, 2), height=round(height, 2), nodes=ordered, edges=edge_paths,
                  n_layers=n_layers)


def _bary(nbrs: list[str], pos: dict[str, int], default: int) -> float:
    if not nbrs:
        return float(default)
    return sum(pos[n] for n in nbrs) / len(nbrs)


def _cy(b: NodeBox) -> float:
    return b.y + b.h / 2


def _layer_height(lay: list[str], boxes: dict[str, NodeBox], top_pad: dict[str, float] | None = None) -> float:
    if not lay:
        return 0.0
    pads = top_pad or {}
    return sum(boxes[n].h + pads.get(n, 0.0) for n in lay) + NODE_GAP * (len(lay) - 1)


def _align_layer(lay: list[str], boxes: dict[str, NodeBox], nbrs: dict[str, list[str]],
                 top_pad: dict[str, float] | None = None) -> None:
    """Move nodes toward their neighbours' mean centre, keeping order and the minimum gap."""
    if not lay:
        return
    pads = top_pad or {}
    desired = []
    for nid in lay:
        b = boxes[nid]
        ns = nbrs[nid]
        target = sum(_cy(boxes[n]) for n in ns) / len(ns) if ns else _cy(b)
        desired.append(target - b.h / 2)
    # Least-squares placement under "keep order and gap" constraints: shifting by the cumulative offsets turns
    # it into isotonic regression, solved exactly by pooling adjacent violators.
    offsets: list[float] = []
    acc = 0.0
    for idx, nid in enumerate(lay):
        if idx > 0:
            acc += pads.get(nid, 0.0)
        offsets.append(acc)
        acc += boxes[nid].h + NODE_GAP
    targets = [d - o for d, o in zip(desired, offsets)]
    blocks: list[list[float]] = []  # [mean, count]
    for t in targets:
        blocks.append([t, 1.0])
        while len(blocks) > 1 and blocks[-2][0] > blocks[-1][0]:
            m2, c2 = blocks.pop()
            m1, c1 = blocks.pop()
            blocks.append([(m1 * c1 + m2 * c2) / (c1 + c2), c1 + c2])
    zs: list[float] = []
    for mean, count in blocks:
        zs.extend([mean] * int(count))
    ys = [z + o for z, o in zip(zs, offsets)]
    for nid, y in zip(lay, ys):
        boxes[nid].y = round(y, 2)


def _curve(p, q):
    dx = (q[0] - p[0]) / 2
    return (p, (p[0] + dx, p[1]), (q[0] - dx, q[1]), q)


def bezier_point(seg, t: float) -> tuple[float, float]:
    (x0, y0), (x1, y1), (x2, y2), (x3, y3) = seg
    mt = 1 - t
    x = mt**3 * x0 + 3 * mt * mt * t * x1 + 3 * mt * t * t * x2 + t**3 * x3
    y = mt**3 * y0 + 3 * mt * mt * t * y1 + 3 * mt * t * t * y2 + t**3 * y3
    return x, y


def _y_at_x(seg, x: float) -> float:
    lo, hi = 0.0, 1.0
    increasing = seg[3][0] >= seg[0][0]
    for _ in range(40):
        mid = (lo + hi) / 2
        px, _ = bezier_point(seg, mid)
        if (px < x) == increasing:
            lo = mid
        else:
            hi = mid
    return bezier_point(seg, (lo + hi) / 2)[1]


def _overlap(a, b, pad: float = 3.0) -> bool:
    return not (a[0] + a[2] + pad <= b[0] or b[0] + b[2] + pad <= a[0]
                or a[1] + a[3] + pad <= b[1] or b[1] + b[3] + pad <= a[1])


def _label_size(lines: list[str]) -> tuple[float, float]:
    w = max(text_width(ln, EDGE_LABEL_FS, bold=(k == 0)) for k, ln in enumerate(lines)) + 10
    return min(max(w, 24.0), EDGE_LABEL_W + 10), EDGE_LABEL_LINE_H * len(lines) + 6


def _place_self_loop_label(nb: NodeBox, top_off: float, w: float, h: float, placed):
    """Place a self-loop's label centred above its arc, nudging if another label already occupies the spot."""
    cx = nb.x + nb.w / 2
    y0 = nb.y - top_off
    best = None
    best_hits = None
    for dy in (0.0, -(h + 4)):
        for dx in (0.0, -nb.w * 0.3, nb.w * 0.3):
            box = (round(cx + dx - w / 2, 2), round(y0 + dy, 2), round(w, 2), round(h, 2))
            hits = sum(1 for p in placed if _overlap(box, p))
            if hits == 0:
                return box
            if best_hits is None or hits < best_hits:
                best, best_hits = box, hits
    return best


def _place_label(segs, lines, placed):
    w, h = _label_size(lines)
    order = sorted(range(len(segs)), key=lambda k: (abs(k - (len(segs) - 1) / 2), k))
    best = None
    best_hits = None
    for k in order:
        seg = segs[k]
        x0, x1 = sorted((seg[0][0], seg[3][0]))
        lo, hi = x0 + w / 2 + 6, x1 - w / 2 - 6
        if hi < lo:
            lo = hi = (x0 + x1) / 2
        mid = (lo + hi) / 2
        span = (hi - lo) / 2
        for f in (0.0, -0.5, 0.5, -1.0, 1.0):
            cx = mid + f * span
            cy = _y_at_x(seg, cx)
            for dy in (0.0, -(h + 4), h + 4):
                box = (round(cx - w / 2, 2), round(cy + dy - h / 2, 2), round(w, 2), round(h, 2))
                hits = sum(1 for p in placed if _overlap(box, p)) + (0.5 if dy else 0)
                if hits == 0:
                    return box
                if best_hits is None or hits < best_hits:
                    best, best_hits = box, hits
    return best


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
