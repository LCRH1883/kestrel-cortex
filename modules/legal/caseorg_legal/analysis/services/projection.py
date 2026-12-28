"""Scoped relationship-map projection.

The graph is built only from rows each requested proceeding may see, before
any traversal: a hidden bridge must not shape paths, counts, labels or the
``truncated`` flag. Order of work, per request:

1. load candidate rows for the requested proceedings in bulk (a bounded number
   of queries, never one per row);
2. for every proceeding build one ``chronology.services.View`` (which wraps
   ``arguments.sources.SourceScope`` and so documents.scope / review.policy)
   and tag each node and edge with the cases it is visible in. An edge is
   eligible in a case only when both endpoints AND the record (with every
   source it rests on) are visible there;
3. apply the mode: ``union`` keeps what at least one case may see, ``strict``
   only what the primary case may see (compared cases then only add tags);
4. apply the request filters (relation family, review state, rejected rows);
5. only then expand from the roots (``neighbourhood``) or search for paths
   (``analysis.services.paths``).

Nothing here is a finding: an edge is a recorded link (someone's assertion, a
citation, a membership), and its absence means only that no eligible link is
recorded within the filters.
"""

from __future__ import annotations

import re
from collections import deque
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import quote

from django.db.models import Prefetch, Q

from caseorg_legal.arguments.models import EvidenceUse
from caseorg_legal.authorities.models import PinpointUse
from caseorg_core.cases.models import ClaimIssue, Proceeding, ProceedingParty
from caseorg_core.cases.roles import show_kept
from caseorg_core.chronology.models import ClaimEvent, Event, EventAccount, EventLink, EventRelation, EventRole, RelationSource
from caseorg_core.chronology.services import View, _source_payload
from caseorg_core.citations.models import Anchor
from caseorg_core.transcripts import places

from ..models import ElementProposition, Incident, IncidentEvent, LegalElement
from .propositions import visible_propositions
from .common import AnalysisError, text_place

MAX_NODES = 200
MAX_EDGES = 500
MAX_DEPTH = 3
NOT_FOUND = "No such record in this proceeding."

NODE_KINDS = ("claim", "element", "prop", "event", "incident", "use", "anchor", "party", "pin")
FAMILIES = ("issue", "provenance", "support", "participation", "timeline", "causal", "membership")
NODE_ID = re.compile(r"^(claim|element|prop|event|incident|use|anchor|party|pin):([1-9]\d{0,17})$")

EDGE_LABELS = {
    "PART_OF": "Part of",
    "RELATES_TO_ISSUE": "Relates to",
    "ABOUT": "About",
    "CITES": "Cites",
    "SUPPORTS": "Supports",
    "CONTRADICTS": "Contradicts",
    "QUALIFIES": "Context for",
    "DESCRIBES": "Describes",
    "PARTICIPATED_IN": "Took part in",
    "MEMBER_OF": "Member of",
    "GOVERNED_BY": "Governed by",
    "SAME_SOURCE": "Same source (reviewed)",
}
USE_KIND = {
    EvidenceUse.Direction.SUPPORTS: "SUPPORTS",
    EvidenceUse.Direction.CONTRADICTS: "CONTRADICTS",
    EvidenceUse.Direction.CONTEXT: "QUALIFIES",
}


def not_found() -> AnalysisError:
    return AnalysisError(NOT_FOUND, 404, "not_found")


def parse_node_id(value: str) -> tuple[str, int]:
    m = NODE_ID.match(value or "")
    if m is None:
        raise AnalysisError("Unrecognised record reference.", 400)
    return m.group(1), int(m.group(2))


def natural_key(node_or_edge_id: str) -> tuple[str, int]:
    prefix, _, num = node_or_edge_id.partition(":")
    return (prefix, int(num) if num.isdigit() else 0)


def _clip(text: str, limit: int = 120) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


# ------------------------------------------------------------------ data


@dataclass
class Node:
    id: str
    kind: str
    obj: Any
    cases: list[str]
    # Review / rejected filters hide a node from expansion unless the user named it as a root.
    filtered: bool = False


@dataclass
class Edge:
    id: str
    source: str
    target: str
    kind: str
    family: str
    obj: Any
    cases: list[str]
    review_status: str | None = None
    dispute_state: str | None = None


@dataclass
class Projection:
    """The eligible graph for a set of proceedings and filters. Contains authorised rows only."""

    primary: View
    views: list[View]
    mode: str
    nodes: dict[str, Node] = field(default_factory=dict)
    edges: dict[str, Edge] = field(default_factory=dict)
    party_sides: dict[int, set[str]] = field(default_factory=dict)
    # node id -> [(edge id, neighbour id, reversed)], sorted for deterministic traversal.
    adj: dict[str, list[tuple[str, str, bool]]] = field(default_factory=dict)

    @property
    def codes(self) -> list[str]:
        return [v.code for v in self.views]

    def has(self, node_id: str) -> bool:
        return node_id in self.nodes


def make_views(primary: Proceeding, compare: list[Proceeding] | None = None) -> tuple[View, list[View]]:
    first = View(primary)
    views = [first]
    seen = {primary.id}
    for p in compare or []:
        if p.id not in seen:
            seen.add(p.id)
            views.append(View(p))
    return first, views


# ------------------------------------------------------------------ build


def build(
    primary: Proceeding,
    compare: list[Proceeding] | None = None,
    *,
    mode: str = "union",
    families: list[str] | set[str] | None = None,
    review: str = "all",
    include_rejected: bool = False,
    roots: set[str] | frozenset[str] = frozenset(),
) -> Projection:
    """The eligible adjacency for these proceedings and filters (used by the graph and by path search).

    ``roots`` are exempt from the review / rejected node filters (the user asked for them by name); they
    are never exempt from visibility.
    """
    pv, views = make_views(primary, compare)
    strict = mode == "strict"
    proj = Projection(primary=pv, views=views, mode="strict" if strict else "union")
    fams = set(families) if families else set(FAMILIES)
    ids = [v.proceeding.id for v in views]
    code_of = {v.proceeding.id: v.code for v in views}
    order = {v.code: i for i, v in enumerate(views)}

    def keep(cases: list[str]) -> bool:
        return bool(cases) and (not strict or pv.code in cases)

    def node_filtered(status: str | None) -> bool:
        if status == "rejected" and not include_rejected:
            return True
        return review == "reviewed" and status not in (None, "reviewed")

    def add_node(nid: str, kind: str, obj, cases: list[str], status: str | None = None) -> None:
        if keep(cases):
            proj.nodes[nid] = Node(nid, kind, obj, cases, filtered=node_filtered(status) and nid not in roots)

    # --- events (visibility starts at EventLink)
    events = {
        e.id: e
        for e in Event.objects.filter(links__proceeding_id__in=ids).distinct().prefetch_related(
            Prefetch("links", queryset=EventLink.objects.only("id", "event_id", "proceeding_id"))
        )
    }
    ev_cases = {eid: [v.code for v in views if v.event_visible(e)] for eid, e in events.items()}
    for eid, e in events.items():
        add_node(f"event:{eid}", "event", e, ev_cases[eid])

    # --- claims, elements, propositions, incidents, pins: work product of one proceeding
    claims = {c.id: c for c in ClaimIssue.objects.filter(proceeding_id__in=ids).select_related("proceeding")}
    for c in claims.values():
        add_node(f"claim:{c.id}", "claim", c, [code_of[c.proceeding_id]])
    elements = {
        el.id: el for el in LegalElement.objects.filter(claim__proceeding_id__in=ids).select_related("claim")
    }
    for el in elements.values():
        add_node(f"element:{el.id}", "element", el, [code_of[el.claim.proceeding_id]], el.review_status)
    props = {
        p.id: p
        for view in views for p in visible_propositions(view.proceeding).select_related("advanced_by__party")
    }
    show_kept((props.values(), "advanced_by"))
    for p in props.values():
        add_node(f"prop:{p.id}", "prop", p, [code_of[p.proceeding_id]], p.review_status)
    incidents = {i.id: i for i in Incident.objects.filter(proceeding_id__in=ids)}
    for i in incidents.values():
        add_node(f"incident:{i.id}", "incident", i, [code_of[i.proceeding_id]])

    # --- evidence uses: a use is a node only in its own proceeding, and only while still permitted there.
    uses = {
        u.id: u
        for u in EvidenceUse.objects.filter(proceeding_id__in=ids).select_related(
            "claim", "proposition", "anchor__version__evidence_item", "anchor__version__blob"
        )
    }
    use_cases = {}
    for u in uses.values():
        view = next(v for v in views if v.proceeding.id == u.proceeding_id)
        use_cases[u.id] = [view.code] if u.id in view.sc.use_ids else []
        add_node(f"use:{u.id}", "use", u, use_cases[u.id], "reviewed" if u.review_status == "reviewed" else "proposed")

    accounts = list(
        EventAccount.objects.filter(event_id__in=events.keys()).select_related(
            "party", "anchor__version__evidence_item", "anchor__version__blob",
            "evidence_use__anchor__version__evidence_item", "evidence_use__anchor__version__blob",
            "evidence_use__claim", "evidence_use__proposition",
        )
    )
    # --- anchors: those cited by loaded uses and accounts (plus any anchor root)
    anchors: dict[int, Anchor] = {}
    for u in uses.values():
        anchors[u.anchor_id] = u.anchor
    for acc in accounts:
        a = acc.evidence_use.anchor if acc.evidence_use_id else acc.anchor
        if a is not None:
            anchors[a.id] = a
    extra = [int(m.group(2)) for m in map(NODE_ID.match, roots)
             if m and m.group(1) == "anchor" and int(m.group(2)) not in anchors]
    if extra:
        for a in Anchor.objects.filter(id__in=extra).select_related("version__evidence_item", "version__blob"):
            anchors[a.id] = a
    places.prime(anchors.values())
    anchor_cases = {aid: [v.code for v in views if v.sc.anchor_visible(a)] for aid, a in anchors.items()}
    for aid, a in anchors.items():
        add_node(f"anchor:{aid}", "anchor", a, anchor_cases[aid])

    pins = {
        pu.id: pu
        for pu in PinpointUse.objects.filter(proceeding_id__in=ids).select_related(
            "pinpoint__authority", "pinpoint__anchor__version__evidence_item", "claim", "element"
        )
    }
    for pu in pins.values():
        add_node(f"pin:{pu.id}", "pin", pu, [code_of[pu.proceeding_id]])

    # --- edges. ``cases`` is computed per view from the endpoints and the record itself.
    def both(a: list[str], b: list[str], record: list[str] | None = None) -> list[str]:
        out = [c for c in a if c in b]
        if record is not None:
            out = [c for c in out if c in record]
        return out

    candidates: list[Edge] = []

    def edge(eid, src, tgt, kind, family, obj, cases, review_status=None, dispute_state=None):
        candidates.append(Edge(eid, src, tgt, kind, family, obj, cases, review_status, dispute_state))

    for el in elements.values():
        c = [code_of[el.claim.proceeding_id]]
        edge(f"partof:{el.id}", f"element:{el.id}", f"claim:{el.claim_id}", "PART_OF", "issue", el, c,
             el.review_status)
    for ep in ElementProposition.objects.filter(proposition__proceeding_id__in=ids).select_related("claim"):
        prop = props.get(ep.proposition_id)
        if prop is None or ep.claim.proceeding_id != prop.proceeding_id:
            continue
        if ep.element_id and (ep.element_id not in elements or elements[ep.element_id].claim_id != ep.claim_id):
            continue
        target = f"element:{ep.element_id}" if ep.element_id else f"claim:{ep.claim_id}"
        edge(f"ep:{ep.id}", f"prop:{prop.id}", target, "RELATES_TO_ISSUE", "issue", ep,
             [code_of[prop.proceeding_id]], ep.review_status)
    for p in props.values():
        if p.event_id in events:
            edge(f"about:{p.id}", f"prop:{p.id}", f"event:{p.event_id}", "ABOUT", "issue", p,
                 both([code_of[p.proceeding_id]], ev_cases[p.event_id]), p.review_status, p.dispute_state)
    for ce in ClaimEvent.objects.filter(claim__proceeding_id__in=ids, event_id__in=events.keys()):
        claim = claims[ce.claim_id]
        edge(f"ce:{ce.id}", f"event:{ce.event_id}", f"claim:{claim.id}", "RELATES_TO_ISSUE", "issue", ce,
             both([code_of[claim.proceeding_id]], ev_cases[ce.event_id]))
    for u in uses.values():
        use_review = "reviewed" if u.review_status == "reviewed" else "proposed"
        edge(f"cites:{u.id}", f"use:{u.id}", f"anchor:{u.anchor_id}", "CITES", "provenance", u,
             both(use_cases[u.id], anchor_cases[u.anchor_id]))
        target = f"claim:{u.claim_id}" if u.claim_id else f"prop:{u.proposition_id}"
        edge(f"use:{u.id}", f"use:{u.id}", target, USE_KIND.get(u.direction, "QUALIFIES"), "support", u,
             list(use_cases[u.id]), use_review)
    for acc in accounts:
        a = acc.evidence_use.anchor if acc.evidence_use_id else acc.anchor
        if a is None:
            continue
        record = [v.code for v in views if v.account_visible(acc)]
        edge(f"acc:{acc.id}", f"anchor:{a.id}", f"event:{acc.event_id}", "DESCRIBES", "provenance", acc,
             both(both(anchor_cases[a.id], ev_cases[acc.event_id]), record))
    party_cases: dict[int, list[str]] = {}
    parties = {}
    roles = list(EventRole.objects.filter(event_id__in=events.keys()).select_related("party"))
    for r in roles:
        parties[r.party_id] = r.party
        seen = party_cases.setdefault(r.party_id, [])
        seen += [c for c in ev_cases[r.event_id] if c not in seen]
    for pid, proceeding_id, side in ProceedingParty.objects.filter(
        party_id__in=parties, proceeding_id__in=ids,
    ).values_list("party_id", "proceeding_id", "side"):
        if code_of[proceeding_id] in party_cases[pid] and (not strict or proceeding_id == primary.id):
            proj.party_sides.setdefault(pid, set()).add(side)
    for pid, party in parties.items():
        add_node(f"party:{pid}", "party", party, sorted(party_cases[pid], key=order.__getitem__))
    for r in roles:
        edge(f"role:{r.id}", f"party:{r.party_id}", f"event:{r.event_id}", "PARTICIPATED_IN", "participation", r,
             list(ev_cases[r.event_id]))
    rels = (
        EventRelation.objects.filter(from_event_id__in=events.keys(), to_event_id__in=events.keys())
        .filter(Q(proceeding__isnull=True) | Q(proceeding_id__in=ids))
        .select_related("proponent")
        .prefetch_related(Prefetch("sources", queryset=RelationSource.objects.select_related(
            "anchor__version__evidence_item", "evidence_use__anchor__version__evidence_item",
            "evidence_use__claim", "evidence_use__proposition",
        )))
    )
    for rel in rels:
        src, dst = events[rel.from_event_id], events[rel.to_event_id]
        cases = [v.code for v in views if v.event_visible(src) and v.relation_visible(rel, dst)]
        family = "timeline" if rel.kind == EventRelation.Kind.PRECEDES else "causal"
        edge(f"rel:{rel.id}", f"event:{src.id}", f"event:{dst.id}", rel.kind.upper(), family, rel, cases,
             rel.review_status, rel.dispute_state)
    for m in IncidentEvent.objects.filter(incident_id__in=incidents.keys(), event_id__in=events.keys()):
        inc = incidents[m.incident_id]
        edge(f"member:{m.id}", f"event:{m.event_id}", f"incident:{inc.id}", "MEMBER_OF", "membership", m,
             both([code_of[inc.proceeding_id]], ev_cases[m.event_id]))
    for pu in pins.values():
        if pu.element_id and pu.element_id in elements:
            src = f"element:{pu.element_id}"
        elif pu.claim_id and pu.claim_id in claims:
            src = f"claim:{pu.claim_id}"
        else:
            continue
        edge(f"gov:{pu.id}", src, f"pin:{pu.id}", "GOVERNED_BY", "issue", pu, [code_of[pu.proceeding_id]])

    # Passages of items a person reviewed as one source. A suggestion never makes an edge.
    from .origin_matches import passage_links

    joined: set[int] = set()
    for v in views:
        for group, aid, hub in passage_links(v.proceeding, [a for a in anchors.values() if v.code in anchor_cases[a.id]]):
            if aid not in joined:
                joined.add(aid)
                edge(f"same:{aid}", f"anchor:{aid}", f"anchor:{hub}", "SAME_SOURCE", "provenance", group, [v.code],
                     "reviewed")

    # --- eligibility, mode and filters; then adjacency.
    for e in candidates:
        if e.family not in fams or not keep(e.cases):
            continue
        a, b = proj.nodes.get(e.source), proj.nodes.get(e.target)
        if a is None or b is None or a.filtered or b.filtered:
            continue
        # Per case: both endpoints visible there (already folded into most records; enforce for all).
        e.cases = [c for c in e.cases if c in a.cases and c in b.cases]
        if not keep(e.cases):
            continue
        if e.review_status == "rejected" and not include_rejected:
            continue
        if review == "reviewed" and e.review_status not in (None, "reviewed"):
            continue
        proj.edges[e.id] = e
        proj.adj.setdefault(e.source, []).append((e.id, e.target, False))
        proj.adj.setdefault(e.target, []).append((e.id, e.source, True))
    for lst in proj.adj.values():
        lst.sort(key=lambda t: (natural_key(t[0]), natural_key(t[1])))
    return proj


# ------------------------------------------------------------------ neighbourhood


def check_roots(proj: Projection, roots: list[str]) -> None:
    for r in roots:
        parse_node_id(r)
        if not proj.has(r):
            raise not_found()


def neighbourhood(
    proj: Projection, roots: list[str], depth: int = 1, *, max_nodes: int = MAX_NODES, max_edges: int = MAX_EDGES,
) -> tuple[list[str], list[str], bool]:
    """Roots plus eligible neighbours to ``depth`` hops, closest first. Returns (node ids, edge ids, truncated).

    ``truncated`` is true only when an eligible node or edge was left out by a cap.
    """
    dist: dict[str, int] = {}
    order: list[str] = []
    truncated = False
    for r in roots:
        if r not in dist:
            dist[r] = 0
            order.append(r)
    frontier = list(order)
    for d in range(1, depth + 1):
        nxt = []
        for n in frontier:
            for _eid, m, _rev in proj.adj.get(n, []):
                if m in dist:
                    continue
                if len(order) >= max_nodes:
                    truncated = True
                    continue
                dist[m] = d
                order.append(m)
                nxt.append(m)
        frontier = nxt
    chosen = set(order)
    edge_ids = sorted(
        {eid for n in order for eid, m, _ in proj.adj.get(n, []) if m in chosen},
        key=lambda eid: (
            min(dist[proj.edges[eid].source], dist[proj.edges[eid].target]),
            max(dist[proj.edges[eid].source], dist[proj.edges[eid].target]),
            natural_key(eid),
        ),
    )
    if len(edge_ids) > max_edges:
        truncated = True
        edge_ids = edge_ids[:max_edges]
        # Drop nodes no longer reachable from a root through the kept edges.
        kept = set(edge_ids)
        reach = set(roots)
        queue = deque(roots)
        while queue:
            n = queue.popleft()
            for eid, m, _ in proj.adj.get(n, []):
                if eid in kept and m not in reach:
                    reach.add(m)
                    queue.append(m)
        order = [n for n in order if n in reach]
    return order, edge_ids, truncated


# ------------------------------------------------------------------ payloads


def _case_for(proj: Projection, cases: list[str]) -> str:
    return proj.primary.code if proj.primary.code in cases else cases[0]


def _reader_href(code: str, anchor) -> str:
    label = quote(anchor.version.evidence_item.label, safe="")
    href = f"/c/{code}/read/{label}?v={anchor.version.number}"
    if anchor.page_start:
        href += f"&page={anchor.page_start}"
    return href + f"&anchor={anchor.id}"


def _pages(anchor) -> str:
    if not anchor.page_start and anchor.segments:
        from caseorg_core.citations.services import anchor_locator, locator_label

        return locator_label(anchor.version, anchor, anchor_locator(anchor))
    if not anchor.page_start:
        return ""
    if place := text_place(anchor):
        return place
    if anchor.page_end and anchor.page_end != anchor.page_start:
        return f"pp. {anchor.page_start}–{anchor.page_end}"
    return f"p. {anchor.page_start}"


def node_payload(proj: Projection, node_id: str, roots: set[str] | frozenset[str] = frozenset()) -> dict:
    n = proj.nodes[node_id]
    o = n.obj
    code = _case_for(proj, n.cases)
    out = {"id": n.id, "kind": n.kind, "label": "", "sublabel": None, "cases": list(n.cases),
           "root": n.id in roots, "review_status": None, "dispute_state": None, "href": None, "detail": {}}
    if n.kind == "claim":
        out.update(label=_clip(f"{o.local_id} {o.title}"), sublabel=o.get_status_display(),
                   href=f"/c/{code}/claims/{o.local_id}", detail={"local_id": o.local_id, "title": o.title})
    elif n.kind == "element":
        out.update(label=_clip(o.label), sublabel=f"Element of {o.claim.local_id}", review_status=o.review_status,
                   href=f"/c/{code}/analysis/matrix?claim={o.claim.local_id}&element={o.id}",
                   detail={"claim": o.claim.local_id, "description": _clip(o.description, 280)})
    elif n.kind == "prop":
        party = o.advanced_by.party.display_name if o.advanced_by_id else None
        out.update(label=_clip(f"{o.local_id} {o.text}"), sublabel=party or "Working proposition",
                   review_status=o.review_status, dispute_state=o.dispute_state,
                   href=f"/c/{code}/analysis/matrix?proposition={o.local_id}",
                   detail={"local_id": o.local_id, "text": _clip(o.text, 500), "advanced_by": party})
    elif n.kind == "event":
        out.update(label=_clip(o.description), sublabel=o.date_label, date_start=o.date_start, date_end=o.date_end,
                   date_precision=o.precision, date_qualifier=o.date_qualifier, href=f"/c/{code}/chronology?event={o.id}",
                   detail={"date_label": o.date_label, "precision": o.precision, "kind": o.kind})
    elif n.kind == "incident":
        out.update(label=_clip(f"{o.local_id} {o.label}"), sublabel="Incident",
                   detail={"local_id": o.local_id, "summary": _clip(o.summary, 280)})
    elif n.kind == "use":
        a = o.anchor
        own = o.proceeding_id == proj.primary.proceeding.id
        out.update(
            label=_clip(f"{a.version.evidence_item.label} {_pages(a)} · {o.get_direction_display()}"),
            sublabel=f"Evidence use for {o.target_label}",
            review_status="reviewed" if o.review_status == "reviewed" else "proposed",
            href=_reader_href(code, a),
            detail={"target": o.target_label, "direction": o.direction,
                    # A use's interpretation belongs to its own proceeding.
                    "explanation": o.explanation if own else None},
        )
    elif n.kind == "anchor":
        out.update(
            label=_clip(f"{o.version.evidence_item.label} v{o.version.number} {_pages(o)}".strip()),
            sublabel=_clip(places.shown(o), 80) or None, href=_reader_href(code, o),
            detail={"label": o.version.evidence_item.label, "version": o.version.number,
                    "page_start": o.page_start, "page_end": o.page_end, "quote": _clip(o.quote or o.description, 280)},
        )
    elif n.kind == "party":
        out.update(label=_clip(o.display_name), sublabel=o.get_kind_display(), party_sides=sorted(proj.party_sides.get(o.id, ())),
                   href=f"/c/{code}/chronology?party={o.id}", detail={"name": o.name})
    elif n.kind == "pin":
        pin = o.pinpoint
        out.update(label=_clip(f"{pin.authority.style_of_cause} {pin.label}"), sublabel=o.get_role_display(),
                   href=f"/c/{code}/authorities?id={pin.authority_id}",
                   detail={"citation": pin.authority.citation, "pinpoint": pin.label,
                           "proposition": _clip(pin.proposition, 280), "role": o.role})
    if n.kind in {"use", "anchor"}:
        anchor = o.anchor if n.kind == "use" else o
        out["evidence_type"] = anchor.version.blob.media_type
    return out


def edge_payload(proj: Projection, edge_id: str) -> dict:
    e = proj.edges[edge_id]
    o = e.obj
    out = {"id": e.id, "source": e.source, "target": e.target, "kind": e.kind, "family": e.family,
           "label": EDGE_LABELS.get(e.kind, ""), "cases": list(e.cases), "review_status": e.review_status,
           "dispute_state": e.dispute_state, "proponent": None, "explanation": "",
           "record": {"type": "", "id": o.id}}
    kind = e.id.split(":", 1)[0]
    if kind == "partof":
        out["record"]["type"] = "legal_element"
    elif kind == "ep":
        out.update(label=o.get_role_display(), explanation=o.reasoning, record={"type": "element_proposition", "id": o.id})
    elif kind == "about":
        out["record"]["type"] = "proposition"
    elif kind == "ce":
        out.update(label=f"{EDGE_LABELS['RELATES_TO_ISSUE']} ({o.get_role_display()})",
                   record={"type": "claim_event", "id": o.id})
    elif kind in ("cites", "use"):
        own = o.proceeding_id == proj.primary.proceeding.id
        out["record"]["type"] = "evidence_use"
        if kind == "use" and own:
            out["explanation"] = o.explanation
    elif kind == "acc":
        out.update(label=f"Describes ({o.get_relation_display()})", record={"type": "event_account", "id": o.id},
                   proponent=o.party.display_name if o.party_id else None)
        src = _source_payload(o, proj.primary)
        if src:
            out["sources"] = [{**src, "direction": None, "note": o.source_text}]
    elif kind == "role":
        out.update(label=o.get_role_display(), record={"type": "event_role", "id": o.id})
    elif kind == "rel":
        out.update(label=o.get_kind_display(), explanation=o.explanation, record={"type": "event_relation", "id": o.id},
                   proponent=o.proponent.display_name if o.proponent_id else None,
                   sources=[{**(_source_payload(s, proj.primary) or {}), "direction": s.direction, "note": s.explanation}
                            for s in o.sources.all()])
    elif kind == "member":
        out.update(label=f"Member ({o.get_role_display()})", explanation=o.note,
                   record={"type": "incident_event", "id": o.id})
    elif kind == "same":
        own = o.proceeding_id == proj.primary.proceeding.id
        out.update(explanation=o.basis if own else "", record={"type": "source_origin_group", "id": o.id})
    elif kind == "gov":
        out.update(label=f"Governed by ({o.get_role_display()})", record={"type": "pinpoint_use", "id": o.id})
    return out


def cases_payload(proj: Projection) -> list[dict]:
    return [{"code": v.code, "title": v.proceeding.title} for v in proj.views]


def graph(
    proj: Projection, roots: list[str], depth: int = 1, positions: dict | None = None,
    *, max_nodes: int = MAX_NODES, max_edges: int = MAX_EDGES,
) -> dict:
    check_roots(proj, roots)
    depth = max(1, min(int(depth), MAX_DEPTH))
    node_ids, edge_ids, truncated = neighbourhood(proj, roots, depth, max_nodes=max_nodes, max_edges=max_edges)
    rootset = set(roots)
    present = set(node_ids)
    return {
        "cases": cases_payload(proj),
        "mode": proj.mode,
        "nodes": [node_payload(proj, n, rootset) for n in node_ids],
        "edges": [edge_payload(proj, e) for e in edge_ids],
        "positions": {k: v for k, v in (positions or {}).items() if k in present},
        "truncated": truncated,
        "limits": {"nodes": max_nodes, "edges": max_edges, "depth": MAX_DEPTH},
    }
