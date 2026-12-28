"""Proof and argument map projection.

``GET analysis/proof`` answers, for one proceeding: what must be established,
who asserts it, what evidence bears on it, which reasoning steps connect the
facts to the legal issue, and how that reasoning is challenged. The shape is
``ProofResponse`` in ``web/src/features/analysis/proof/types.ts``.

Visibility comes first (``reasoning_flags.load``): only shown steps,
challenges and visible sources are ever read here, so a hidden row cannot
shape a label, count, flag, cycle, ``truncated`` or an error. Scope ids from
another proceeding (or hidden ones) answer the same generic 404.

Scopes (exactly one):

- ``argument``: the argument's steps;
- ``claim``: steps concluding on the claim, one of its elements, or a
  proposition linked to it (ElementProposition);
- ``element``: the same for one element;
- ``inference``: one step's neighbourhood (plus the steps that rely on it).

From those root steps the map follows premise chains down ``depth`` levels (a
step one level further is shown as a collapsed stub), conclusions up to element
and claim, cited sources, authority pinpoints and (unless ``challenges=0``)
challenges with their challengers. Every edge is kept, loops included; loops
are listed in ``cycles`` for the layout to fall back on.

Relief resting on what the map shows, and court rulings linked to it, are added
by ``court``. A ruling node is the only thing here the court decided, and it is
shown only with its order or reasons, exact pinpoint and scope.

Nothing else here is a finding. A step is someone's reasoning; a flag is a
prompt to review; no edge count is a measure of strength.
"""

from __future__ import annotations

from collections import deque
from typing import Any
from urllib.parse import quote, urlencode

from django.db.models import Q

from caseorg_legal.arguments.models import Argument, EvidenceUse
from caseorg_legal.authorities.models import PinpointUse
from caseorg_core.cases.models import ClaimIssue, Proceeding
from caseorg_core.cases.roles import show_kept
from caseorg_core.transcripts import places

from ..models import ElementProposition, FactualProposition, InferenceChallenge, LegalElement, PremiseGroup
from . import court
from . import reasoning_flags as rf
from .common import AnalysisError

MAX_NODES = 300
MAX_EDGES = 800
DEFAULT_DEPTH = 3
MAX_DEPTH = 6
NOT_FOUND = "No such record in this proceeding."
SCOPES = ("argument", "claim", "element", "inference")

USE_KIND = {
    EvidenceUse.Direction.SUPPORTS: "SUPPORTS",
    EvidenceUse.Direction.CONTRADICTS: "CONTRADICTS",
    EvidenceUse.Direction.CONTEXT: "QUALIFIES",
}
EDGE_LABELS = {
    "SUPPORTS": "Supports",
    "CONTRADICTS": "Contradicts",
    "QUALIFIES": "Context for",
    "PREMISE": "Premise",
    "CONCLUDES": "Concludes",
    "PART_OF": "Part of",
    "RELATES_TO_ISSUE": "Relates to",
    "IN_ARGUMENT": "In argument",
    "CITES": "Cites",
    "RAISES": "Raises",
    "REBUTS": "Challenges the conclusion",
    "UNDERCUTS": "Challenges the reasoning",
    "CHALLENGES_PREMISE": "Challenges the premise",
    "GOVERNED_BY": "Governed by",
    "RELIEF_CLAIM": "Relief sought on this claim",
    "RELIEF_BASIS": "Basis for",
    "RULING_ON": "Court ruling linked to",
}


def not_found() -> AnalysisError:
    return AnalysisError(NOT_FOUND, 404, "not_found")


def _clip(text: str, limit: int = 160) -> str:
    return rf._clip(text, limit)


def _int(value) -> int:
    try:
        out = int(value)
    except (TypeError, ValueError):
        raise not_found() from None
    if out < 1:
        raise not_found()
    return out


def _reader_href(code: str, anchor) -> str:
    label = quote(anchor.version.evidence_item.label, safe="")
    href = f"/c/{code}/read/{label}?v={anchor.version.number}"
    if anchor.page_start:
        href += f"&page={anchor.page_start}"
    return href + f"&anchor={anchor.id}"


def _source(anchor) -> dict:
    return {"label": anchor.version.evidence_item.label, "version": anchor.version.number,
            "page": anchor.page_start, "anchor": anchor.id}


class _Map:
    """Ordered node and edge registry. Insertion order is priority order for the caps."""

    def __init__(self) -> None:
        self.nodes: dict[str, tuple[str, Any]] = {}  # id -> (kind, obj)
        self.edges: dict[str, dict] = {}

    def node(self, kind: str, obj, nid: str | None = None) -> str:
        nid = nid or f"{kind}:{obj.id}"
        if nid not in self.nodes:
            self.nodes[nid] = (kind, obj)
        return nid

    def edge(self, eid: str, source: str, target: str, kind: str, record: tuple[str, int], *, label: str | None = None,
             group: dict | None = None, role: str | None = None, review_status: str | None = None) -> None:
        if eid in self.edges:
            return
        self.edges[eid] = {
            "id": eid, "source": source, "target": target, "kind": kind,
            "label": label if label is not None else EDGE_LABELS[kind], "group": group, "role": role,
            "review_status": review_status, "record": {"type": record[0], "id": record[1]},
        }


def _group_payload(g: PremiseGroup) -> dict:
    return {"id": g.id, "label": g.label, "kind": g.kind, "kind_label": g.get_kind_display()}


# ------------------------------------------------------------------ scope


def _claim_of_step(step) -> ClaimIssue | None:
    if step.conclusion_claim_id:
        return step.conclusion_claim
    if step.conclusion_element_id:
        return step.conclusion_element.claim
    if step.argument_id:
        return step.argument.claim
    return None


def _resolve(proceeding: Proceeding, r: rf.Reasoning, kind: str, value, eps: list[ElementProposition]):
    """(scope payload, root step ids in order, initial scope nodes [(kind, obj)], scope claim or None)."""
    steps = r.steps
    if kind == "argument":
        arg = (Argument.objects.select_related("claim", "party__party")
               .filter(id=_int(value), proceeding=proceeding).first())
        if arg is None:
            raise not_found()
        roots = [s.id for s in steps.values() if s.argument_id == arg.id]
        scope = {"kind": "argument", "id": arg.id, "local_id": None, "label": _clip(arg.title),
                 "claim": {"local_id": arg.claim.local_id, "title": arg.claim.title}}
        return scope, roots, [("argument", arg)], arg.claim
    if kind == "claim":
        claim = ClaimIssue.objects.filter(proceeding=proceeding, local_id=str(value)).first()
        if claim is None:
            raise not_found()
        elements = list(LegalElement.objects.filter(claim=claim).select_related("claim").order_by("order", "id"))
        el_ids = {e.id for e in elements}
        prop_ids = {ep.proposition_id for ep in eps if ep.claim_id == claim.id}
        roots = [s.id for s in steps.values()
                 if s.conclusion_claim_id == claim.id or s.conclusion_element_id in el_ids
                 or s.conclusion_proposition_id in prop_ids]
        scope = {"kind": "claim", "id": claim.id, "local_id": claim.local_id, "label": _clip(f"{claim.local_id} {claim.title}"),
                 "claim": {"local_id": claim.local_id, "title": claim.title}}
        return scope, roots, [("claim", claim), *(("element", e) for e in elements)], claim
    if kind == "element":
        el = LegalElement.objects.select_related("claim").filter(id=_int(value), claim__proceeding=proceeding).first()
        if el is None:
            raise not_found()
        prop_ids = {ep.proposition_id for ep in eps if ep.element_id == el.id}
        roots = [s.id for s in steps.values()
                 if s.conclusion_element_id == el.id or s.conclusion_proposition_id in prop_ids]
        scope = {"kind": "element", "id": el.id, "local_id": None, "label": _clip(el.label),
                 "claim": {"local_id": el.claim.local_id, "title": el.claim.title}}
        return scope, roots, [("element", el), ("claim", el.claim)], el.claim
    # inference
    step = next((s for s in steps.values() if s.local_id == str(value)), None)
    if step is None:
        raise not_found()
    claim = _claim_of_step(step)
    scope = {"kind": "inference", "id": step.id, "local_id": step.local_id,
             "label": _clip(f"{step.local_id} {step.reasoning}"),
             "claim": {"local_id": claim.local_id, "title": claim.title} if claim else None}
    return scope, [step.id], [], claim


# ------------------------------------------------------------------ build


def build(
    proceeding: Proceeding, scope_kind: str, scope_value, *, challenges: bool = True, depth: int = DEFAULT_DEPTH,
    positions: dict | None = None, max_nodes: int = MAX_NODES, max_edges: int = MAX_EDGES,
) -> dict:
    if scope_kind not in SCOPES:
        raise AnalysisError("Choose an argument, claim, element or reasoning step.", 400)
    depth = max(0, min(int(depth), MAX_DEPTH))
    r = rf.load(proceeding)
    code = proceeding.code
    eps = list(
        ElementProposition.objects.filter(claim__proceeding=proceeding, proposition__proceeding=proceeding)
        .select_related("claim", "element__claim").order_by("id")
    )
    scope, roots, scope_nodes, scope_claim = _resolve(proceeding, r, scope_kind, scope_value, eps)
    m = _Map()
    for kind, obj in scope_nodes:
        m.node(kind, obj)

    # Premise chains, breadth first: level <= depth is expanded; one level further is a stub.
    level: dict[int, int] = {}
    queue = deque()
    for sid in roots:
        if sid not in level:
            level[sid] = 0
            queue.append(sid)
    order: list[int] = []
    while queue:
        sid = queue.popleft()
        order.append(sid)
        if level[sid] >= depth:
            continue
        for _g, p in r.premises(r.steps[sid]):
            if p.inference_id and p.inference_id not in level:
                level[p.inference_id] = level[sid] + 1
                queue.append(p.inference_id)
    expanded = order  # every step reached within depth; premise steps one level further are stubs
    expanded_set = set(expanded)
    premise_by_id = {p.id: p for sid in expanded for _g, p in r.premises(r.steps[sid])}

    groups_out: list[dict] = []
    use_objs: dict[int, Any] = dict(r.uses)

    def step_node(sid: int) -> str:
        return m.node("inference", r.steps[sid])

    def conclusion_node(step) -> str:
        if step.conclusion_proposition_id:
            return m.node("prop", step.conclusion_proposition)
        if step.conclusion_element_id:
            return m.node("element", step.conclusion_element)
        return m.node("claim", step.conclusion_claim)

    def premise_node(p) -> str:
        if p.proposition_id:
            return m.node("prop", p.proposition)
        if p.evidence_use_id:
            use_objs.setdefault(p.evidence_use_id, p.evidence_use)
            return m.node("use", p.evidence_use)
        return step_node(p.inference_id)

    def cite(rs, target: str) -> None:
        if rs.evidence_use_id:
            use_objs.setdefault(rs.evidence_use_id, rs.evidence_use)
            src = m.node("use", rs.evidence_use)
        else:
            src = m.node("anchor", rs.anchor)
        m.edge(f"cite:{rs.id}", src, target, "CITES", ("reasoning_source", rs.id),
               label=f"Cites ({rs.get_direction_display().lower()})", role=rs.direction)

    for sid in expanded:
        step = r.steps[sid]
        nid = step_node(sid)
        m.edge(f"concl:{sid}", nid, conclusion_node(step), "CONCLUDES", ("inference", sid),
               review_status=step.review_status)
        if step.argument_id:
            m.edge(f"inarg:{sid}", nid, m.node("argument", step.argument), "IN_ARGUMENT", ("inference", sid))
        for g in r.groups(step):
            gp = _group_payload(g)
            members = []
            for p in g.premises.all():
                pn = premise_node(p)
                members.append(pn)
                m.edge(f"premise:{p.id}", pn, nid, "PREMISE", ("inference_premise", p.id),
                       label=f"Premise · {g.label} ({g.get_kind_display().lower()})", group=gp)
            groups_out.append({**gp, "inference": nid, "premises": members})
        for rs in step.sources.all():
            cite(rs, nid)

    # Steps that rely on the scoped step (inference scope): shown as stubs.
    if scope_kind == "inference":
        for dep, g, p in r.dependents(roots[0]):
            m.edge(f"premise:{p.id}", step_node(roots[0]), step_node(dep.id), "PREMISE", ("inference_premise", p.id),
                   label=f"Premise · {g.label} ({g.get_kind_display().lower()})", group=_group_payload(g))

    # Conclusions up to element -> claim (within the scope's claim, when there is one).
    for nid, (kind, obj) in list(m.nodes.items()):
        if kind != "prop" or not any(r.steps[s].conclusion_proposition_id == obj.id for s in expanded):
            continue
        for ep in eps:
            if ep.proposition_id != obj.id or (scope_claim is not None and ep.claim_id != scope_claim.id):
                continue
            if ep.element_id:
                m.node("element", ep.element)
            else:
                m.node("claim", ep.claim)

    # Challenges (to expanded steps), with their challengers and cited sources.
    if challenges:
        for c in sorted(r.challenges.values(), key=lambda c: c.id):
            if c.target_id not in expanded_set:
                continue
            target = r.steps[c.target_id]
            cn = m.node("challenge", c)
            ck = c.get_kind_display()
            if c.target_premise_id:
                m.edge(f"chal:{c.id}", cn, premise_node(premise_by_id[c.target_premise_id]), "CHALLENGES_PREMISE",
                       ("inference_challenge", c.id), role=c.kind, review_status=c.review_status)
            elif c.kind == InferenceChallenge.Kind.REBUTTAL:
                m.edge(f"chal:{c.id}", cn, conclusion_node(target), "REBUTS", ("inference_challenge", c.id),
                       role=c.kind, review_status=c.review_status)
            else:
                label = "Competing cause" if c.kind == InferenceChallenge.Kind.COMPETING_CAUSE else None
                m.edge(f"chal:{c.id}", cn, step_node(c.target_id), "UNDERCUTS", ("inference_challenge", c.id),
                       label=label, role=c.kind, review_status=c.review_status)
            by = None
            if c.by_argument_id:
                by = m.node("argument", c.by_argument)
            elif c.by_proposition_id:
                by = m.node("prop", c.by_proposition)
            elif c.by_use_id:
                use_objs.setdefault(c.by_use_id, c.by_use)
                by = m.node("use", c.by_use)
            elif c.by_inference_id:
                by = step_node(c.by_inference_id)
            if by:
                m.edge(f"by:{c.id}", by, cn, "RAISES", ("inference_challenge", c.id), label=f"Raises ({ck.lower()})",
                       role=c.kind)
            for rs in c.sources.all():
                cite(rs, cn)

    # Elements sit under their claim. Relief hangs off both, and can bring in more of the claim's elements.
    def place_elements() -> None:
        for nid, (kind, obj) in list(m.nodes.items()):
            if kind == "element":
                m.edge(f"partof:{obj.id}", nid, m.node("claim", obj.claim), "PART_OF", ("legal_element", obj.id),
                       review_status=obj.review_status)

    place_elements()
    court.add_relief(m, proceeding, scope_claim)
    place_elements()

    # Evidence uses of propositions on the map, and targets of uses already on it.
    on_map_props = {obj.id for kind, obj in m.nodes.values() if kind == "prop"}
    for u in r.uses.values():
        if u.proposition_id in on_map_props:
            m.node("use", u)
    for nid, (kind, obj) in list(m.nodes.items()):
        if kind != "use":
            continue
        target = f"prop:{obj.proposition_id}" if obj.proposition_id else f"claim:{obj.claim_id}"
        if target in m.nodes:
            ek = USE_KIND.get(obj.direction, "QUALIFIES")
            m.edge(f"support:{obj.id}", nid, target, ek, ("evidence_use", obj.id), review_status=obj.review_status)

    # Proposition -> element / claim links among nodes on the map.
    for ep in eps:
        src = f"prop:{ep.proposition_id}"
        tgt = f"element:{ep.element_id}" if ep.element_id else f"claim:{ep.claim_id}"
        if src in m.nodes and tgt in m.nodes:
            m.edge(f"ep:{ep.id}", src, tgt, "RELATES_TO_ISSUE", ("element_proposition", ep.id),
                   label=f"Relates to ({ep.get_role_display().lower()})", review_status=ep.review_status)

    # Authority pinpoints on steps, elements, arguments and claims on the map.
    ids = {k: {obj.id for kind, obj in m.nodes.values() if kind == k} for k in ("inference", "element", "argument", "claim")}
    pins = (
        PinpointUse.objects.filter(proceeding=proceeding)
        .filter(Q(inference_id__in=ids["inference"]) | Q(element_id__in=ids["element"])
                | Q(argument_id__in=ids["argument"]) | Q(claim_id__in=ids["claim"]))
        .select_related("pinpoint__authority").order_by("id")
    )
    for pu in pins:
        if pu.inference_id:
            if pu.inference_id not in ids["inference"]:
                continue
            tgt = f"inference:{pu.inference_id}"
        elif pu.element_id:
            if pu.element_id not in ids["element"]:
                continue
            tgt = f"element:{pu.element_id}"
        elif pu.argument_id:
            if pu.argument_id not in ids["argument"]:
                continue
            tgt = f"argument:{pu.argument_id}"
        else:
            tgt = f"claim:{pu.claim_id}"
        pn = m.node("pin", pu)
        m.edge(f"gov:{pu.id}", pn, tgt, "GOVERNED_BY", ("pinpoint_use", pu.id),
               label=f"Governed by ({pu.get_role_display().lower()})", role=pu.role)

    court.add_rulings(m, proceeding)

    # ---- caps (everything registered is visible, so truncated never counts hidden rows)
    truncated = False
    node_ids = list(m.nodes)
    if len(node_ids) > max_nodes:
        truncated = True
        node_ids = node_ids[:max_nodes]
    present = set(node_ids)
    edges = [e for e in m.edges.values() if e["source"] in present and e["target"] in present]
    if len(edges) < len(m.edges):
        truncated = True
    if len(edges) > max_edges:
        truncated = True
        edges = edges[:max_edges]
    edge_ids = {e["id"] for e in edges}
    refs_ok = present | edge_ids

    nodes = _payloads(proceeding, r, m, node_ids, code, scope_claim, expanded_set, refs_ok)
    groups = [
        {**g, "premises": [p for p in g["premises"] if p in present]}
        for g in groups_out if g["inference"] in present
    ]
    cycles = [
        [f"inference:{s}" for s in cyc] for cyc in r.cycles if all(f"inference:{s}" in present for s in cyc)
    ]
    return {
        "scope": scope,
        "nodes": nodes,
        "edges": edges,
        "groups": groups,
        "cycles": cycles,
        "positions": {k: v for k, v in (positions or {}).items() if k in present},
        "truncated": truncated,
        "limits": {"nodes": max_nodes, "edges": max_edges, "depth": MAX_DEPTH},
    }


# ------------------------------------------------------------------ node payloads


def _payloads(proceeding, r: rf.Reasoning, m: _Map, node_ids: list[str], code: str, scope_claim, expanded: set[int],
              refs_ok: set[str]) -> list[dict]:
    by_kind: dict[str, set[int]] = {}
    for nid in node_ids:
        kind, obj = m.nodes[nid]
        by_kind.setdefault(kind, set()).add(obj.id)
    # Fresh, fully related rows for the kinds whose payload needs relations (bounded: one query per kind).
    props = {p.id: p for p in FactualProposition.objects.filter(id__in=by_kind.get("prop", ()))
             .select_related("advanced_by__party")}
    elements = {e.id: e for e in LegalElement.objects.filter(id__in=by_kind.get("element", ())).select_related("claim")}
    claims = {c.id: c for c in ClaimIssue.objects.filter(id__in=by_kind.get("claim", ()))}
    args = {a.id: a for a in Argument.objects.filter(id__in=by_kind.get("argument", ()))
            .select_related("claim", "party__party")}
    show_kept((props.values(), "advanced_by"), (args.values(), "party"))
    claim_q = {"claim": scope_claim.local_id} if scope_claim is not None else {}

    out = []
    for nid in node_ids:
        kind, obj = m.nodes[nid]
        n = {"id": nid, "kind": kind, "label": "", "sublabel": None, "side": None, "proponent": None,
             "review_status": None, "dispute_state": None, "flags": [], "href": None, "source": None,
             "record": {"type": kind, "id": obj.id, "local_id": None}, "detail": {}}
        if kind == "inference":
            s = obj
            proponent = rf.party_name(s.proponent) if s.proponent_id else None
            side = s.argument.side if s.argument_id else (s.proponent.side if s.proponent_id else None)
            ck, cid, clabel = rf.conclusion_of(s)
            n.update(
                label=_clip(f"{s.local_id} {s.reasoning}"), sublabel=f"{s.local_id} · {proponent or 'Working step'}",
                side=side, proponent=proponent, review_status=s.review_status,
                flags=[{**f, "refs": [x for x in f["refs"] if x in refs_ok]} for f in r.flags.get(s.id, [])],
                href=f"/c/{code}/analysis/proof?inference={quote(s.local_id, safe='')}",
                record={"type": "inference", "id": s.id, "local_id": s.local_id},
                detail={"local_id": s.local_id, "reasoning": _clip(s.reasoning, 2000), "revision": s.revision,
                        "conclusion": {"kind": ck, "id": cid, "label": clabel},
                        "argument_id": s.argument_id, "collapsed": s.id not in expanded},
            )
        elif kind == "challenge":
            c = obj
            proponent = rf.party_name(c.proponent) if c.proponent_id else None
            side = c.by_argument.side if c.by_argument_id else (c.proponent.side if c.proponent_id else None)
            target = r.steps[c.target_id]
            n.update(
                label=_clip(f"{c.get_kind_display()}: {c.reasoning}"), sublabel=f"Challenge to {target.local_id} · "
                f"{rf.challenger_name(c)}", side=side, proponent=proponent, review_status=c.review_status,
                href=f"/c/{code}/analysis/proof?inference={quote(target.local_id, safe='')}",
                record={"type": "inference_challenge", "id": c.id, "local_id": None},
                detail={"kind": c.kind, "kind_label": c.get_kind_display(), "target": target.local_id,
                        "target_premise": c.target_premise_id, "reasoning": _clip(c.reasoning, 2000),
                        "revision": c.revision},
            )
        elif kind == "argument":
            a = args[obj.id]
            party = rf.party_name(a.party) if a.party_id else None
            n.update(
                label=_clip(a.title), sublabel=" · ".join(x for x in (a.get_side_display(), party, a.claim.local_id) if x),
                side=a.side, proponent=party, review_status=a.status,
                href=f"/c/{code}/claims/{quote(a.claim.local_id, safe='')}?tab=arguments",
                record={"type": "argument", "id": a.id, "local_id": None},
                detail={"claim": a.claim.local_id, "text": _clip(a.text, 500), "status": a.status},
            )
        elif kind == "prop":
            p = props[obj.id]
            party = rf.party_name(p.advanced_by) if p.advanced_by_id else None
            n.update(
                label=_clip(f"{p.local_id} {p.text}"), sublabel=party or "Working proposition", proponent=party,
                review_status=p.review_status, dispute_state=p.dispute_state,
                href=f"/c/{code}/analysis/matrix?{urlencode({**claim_q, 'proposition': p.local_id})}",
                record={"type": "proposition", "id": p.id, "local_id": p.local_id},
                detail={"local_id": p.local_id, "text": _clip(p.text, 500)},
            )
        elif kind == "element":
            e = elements[obj.id]
            n.update(
                label=_clip(e.label), sublabel=f"Element of {e.claim.local_id}", review_status=e.review_status,
                href=f"/c/{code}/analysis/matrix?{urlencode({'claim': e.claim.local_id, 'element': e.id})}",
                record={"type": "legal_element", "id": e.id, "local_id": None},
                detail={"claim": e.claim.local_id, "description": _clip(e.description, 280)},
            )
        elif kind == "claim":
            c = claims[obj.id]
            n.update(
                label=_clip(f"{c.local_id} {c.title}"), sublabel=c.get_status_display(),
                href=f"/c/{code}/claims/{quote(c.local_id, safe='')}",
                record={"type": "claim", "id": c.id, "local_id": c.local_id},
                detail={"local_id": c.local_id, "title": c.title},
            )
        elif kind == "use":
            u = obj
            a = u.anchor
            own = u.proceeding_id == proceeding.id
            n.update(
                label=_clip(f"{rf.anchor_label(a)} · {u.get_direction_display()}"),
                sublabel=f"Evidence use for {u.target_label}", review_status=u.review_status,
                href=_reader_href(code, a), source=_source(a),
                record={"type": "evidence_use", "id": u.id, "local_id": None},
                detail={"target": u.target_label, "direction": u.direction,
                        "explanation": _clip(u.explanation, 1000) if own else None},
            )
        elif kind == "anchor":
            a = obj
            n.update(
                label=_clip(f"{a.version.evidence_item.label} v{a.version.number} {rf._pages(a)}".strip()),
                sublabel=_clip(places.shown(a), 80) or None, href=_reader_href(code, a), source=_source(a),
                record={"type": "anchor", "id": a.id, "local_id": None},
                detail={"quote": _clip(a.quote or a.description, 280)},
            )
        elif kind == "pin":
            pin = obj.pinpoint
            n.update(
                label=_clip(f"{pin.authority.style_of_cause} {pin.label}"), sublabel=obj.get_role_display(),
                href=f"/c/{code}/authorities?id={pin.authority_id}",
                record={"type": "pinpoint_use", "id": obj.id, "local_id": None},
                detail={"citation": pin.authority.citation, "pinpoint": pin.label,
                        "proposition": _clip(pin.proposition, 280), "role": obj.role},
            )
        elif kind in ("relief", "ruling"):
            n.update(court.node_payload(kind, obj, proceeding))
        out.append(n)
    return out
