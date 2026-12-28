"""Layered left-to-right diagram layout: boxes, curves and the places of edge labels."""

from __future__ import annotations

from dataclasses import dataclass, field

from .export_svg_text import (
    ARROW_STEP, DUMMY_H, EDGE_LABEL_FS, EDGE_LABEL_LINE_H, EDGE_LABEL_W, HEADER_H, LABEL_FS, LAYER_GAP, LINE_H,
    MARGIN, MAX_LABEL_LINES, MAX_PORT_NODE_H, NODE_GAP, NODE_PAD, NODE_W, PORT_PAD, SHAPE_WORDS, clean, kind_style,
    text_width, wrap,
)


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
