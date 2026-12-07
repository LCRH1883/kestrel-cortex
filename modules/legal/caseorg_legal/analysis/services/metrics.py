"""Structural indicators for events.

The metric projection
---------------------
An undirected, unweighted simple ``networkx.Graph`` whose nodes are eligible EVENTS only. It is derived from
``analysis.services.projection.build`` (the relationship map's eligibility: visibility per case, compare
``union``/``strict``, rejected rows excluded), so a hidden source, account or relation can never shape it.
Two events are adjacent when:

- ``relations``: an eligible EventRelation links them (rejected relations excluded);
- ``sources``: an eligible account of each, or an eligible evidence use on an eligible proposition about each,
  cites the same eligible source passage (anchor);
- ``participants`` (off by default: one party in every event is a hub): they share a recorded participant.

Allegation, case, element, proposition, incident and party nodes are never nodes of the metric graph (hubs distort
rankings). Parallel links between the same two events collapse into one edge (counted in ``collapsed_parallel``);
the original projection edge ids are kept for drill-down. At most ``MAX_EVENTS`` events (earliest first by date)
are included; beyond that the projection is ``truncated`` and a coverage note says so.

Indicators are raw and separate: degree, betweenness, articulation and components describe connections in this
projection only, never importance, weight, strength or truth. Nothing here is combined into one score, and the
user's priority review (KeyEventReview) is stored and shown apart from every derived number: no indicator reads a
review and no review changes an indicator.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import Iterable

import networkx as nx

from caseorg_core.cases.models import Proceeding
from caseorg_core.chronology.models import EventAccount, EventRelation, Precision
from caseorg_core.chronology.services import _same_date

from ..models import KeyEventReview
from . import projection as P
from .common import AnalysisError

MAX_EVENTS = 2000
DEFAULT_LIMIT = 200
MAX_LIMIT = 500
LINKS = ("relations", "sources", "participants")
DEFAULT_LINKS = ("relations", "sources")
SORTS = ("priority", "issue_coverage", "degree", "betweenness", "articulation", "independent_sources", "dispute",
         "gaps", "cross_case", "date")
PRIORITY_RANK = {"high": 0, "medium": 1, "low": 2, "deferred": 3, "not_material": 4}
PRIORITY_TEXT = {"high": "high priority", "medium": "medium priority", "low": "low priority",
                 "deferred": "deferred", "not_material": "not material"}

LIMITS = [
    "Degree and betweenness describe connections in this projection only; they do not measure importance, weight "
    "or truth.",
    "An articulation point disconnects parts of this projection; it does not mean an argument fails.",
    "Source counts are a review aid, not evidentiary weight.",
    "Issue coverage counts recorded links to allegations and elements; it is breadth of relevance, not proof.",
    "Allegation-level links (a proposition linked to an allegation with no element) are listed separately; they are "
    "not counted as element coverage.",
    "Your priority is your own review. It is stored separately and never changes, or is changed by, any indicator.",
    "A gap is a workflow prompt, not an adverse conclusion.",
]


# ------------------------------------------------------------------ pure graph math


def collapse(links: Iterable[tuple]) -> tuple[nx.Graph, dict[tuple, list[dict]], int]:
    """Build the simple graph from parallel links.

    ``links``: ``(u, v, kind, label, edge_ids)``. Returns ``(G, pair_links, collapsed_parallel)`` where
    ``pair_links[(min, max)]`` keeps every original link (with its edge ids) and ``collapsed_parallel`` is the
    number of links folded into an existing edge. Self-links are ignored.
    """
    G = nx.Graph()
    pair_links: dict[tuple, list[dict]] = {}
    for u, v, kind, label, edge_ids in links:
        if u == v:
            continue
        key = (u, v) if u <= v else (v, u)
        pair_links.setdefault(key, []).append({"kind": kind, "label": label, "edge_ids": sorted(edge_ids)})
    for (u, v) in pair_links:
        G.add_edge(u, v)
    collapsed = sum(len(lst) - 1 for lst in pair_links.values())
    return G, pair_links, collapsed


def indicators(G: nx.Graph) -> dict:
    """Raw structural indicators per node of a simple undirected graph.

    degree = distinct neighbours; betweenness = ``nx.betweenness_centrality(normalized=True)`` rounded to 3 dp;
    articulation = ``nx.articulation_points``; component ids number ``nx.connected_components`` by their smallest
    member (1 = the component holding the smallest node).
    """
    bc = nx.betweenness_centrality(G, normalized=True) if G.number_of_nodes() else {}
    art = set(nx.articulation_points(G))
    comps = sorted((sorted(c) for c in nx.connected_components(G)), key=lambda c: c[0])
    comp_of = {}
    for i, members in enumerate(comps, start=1):
        for n in members:
            comp_of[n] = {"id": i, "size": len(members)}
    return {
        n: {
            "degree": G.degree(n),
            "betweenness": round(bc.get(n, 0.0), 3),
            "articulation": n in art,
            "component": comp_of[n],
        }
        for n in G.nodes
    }


# ------------------------------------------------------------------ source counts


def _count_sources(proceeding: Proceeding, uses: list, anchors: list) -> dict:
    """``analysis.services.origins.count_sources`` when present; distinct blobs otherwise."""
    try:
        from .origins import count_sources
    except ImportError:
        count_sources = None
    if count_sources is not None:
        return count_sources(proceeding, uses=uses, anchors=anchors)
    every = [u.anchor for u in uses] + list(anchors)

    def blobs(xs):
        return {a.version.blob_id for a in xs}

    return {
        "occurrences": len(uses) + len(anchors),
        "items": len({a.version.evidence_item_id for a in every}),
        "origins": len(blobs(every)),
        "supporting_origins": len(blobs(u.anchor for u in uses if u.direction == "supports")),
        "challenging_origins": len(blobs(u.anchor for u in uses if u.direction == "contradicts")),
        "unreviewed_candidates": 0,
    }


def _coverage(proceeding: Proceeding) -> dict:
    try:
        from .coverage import coverage
    except ImportError:
        return {"complete": True, "notes": []}
    out = coverage(proceeding)
    return {"complete": bool(out.get("complete", True)), "notes": list(out.get("notes", []))}


# ------------------------------------------------------------------ helpers


def _date_key(event) -> tuple:
    return (event.date_start is None, event.date_start or date.max, event.id)


def _plural(n: int, one: str, many: str | None = None) -> str:
    return f"{n} {one if n == 1 else (many or one + 's')}"


def _and(items: list[str]) -> str:
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]


def _pages(anchor) -> str:
    return P._pages(anchor)


def review_payload(r: KeyEventReview) -> dict:
    if r.event_id:
        target = {"kind": "event", "id": r.event_id}
    else:
        target = {"kind": "incident", "id": r.incident_id, "local_id": r.incident.local_id}
    return {
        "id": r.id,
        "revision": r.revision,
        "target": target,
        "priority": r.priority,
        "priority_label": r.get_priority_display(),
        "explanation": r.explanation,
        "claim": r.claim.local_id if r.claim_id else None,
        "elements": [{"id": el.id, "label": el.label, "claim": el.claim.local_id}
                     for el in sorted(r.elements.all(), key=lambda e: (e.claim_id, e.order, e.id))],
        "reviewed_by": r.reviewed_by.get_username(),
        "updated_at": r.updated_at.isoformat(),
    }


def reviews_qs(proceeding: Proceeding):
    return (KeyEventReview.objects.filter(proceeding=proceeding)
            .select_related("claim", "incident", "reviewed_by").prefetch_related("elements__claim"))


# ------------------------------------------------------------------ computation


@dataclass
class Metrics:
    proj: P.Projection
    links: list[str]
    events: dict[int, object]  # event id -> Event (capped, date order)
    graph: nx.Graph
    pair_links: dict[tuple, list[dict]]
    collapsed: int
    truncated: bool
    ind: dict
    rows: dict[int, dict] = field(default_factory=dict)  # event id -> KeyEventRow (without review)
    incident_reviews: list[dict] = field(default_factory=list)
    reviews: dict[int, dict] = field(default_factory=dict)  # event id -> review payload

    @property
    def primary(self) -> Proceeding:
        return self.proj.primary.proceeding


def parse_links(values: Iterable[str] | None) -> list[str]:
    out: list[str] = []
    for value in values or []:
        for part in str(value).split(","):
            part = part.strip()
            if not part:
                continue
            if part not in LINKS:
                raise AnalysisError("Unknown link type. Use relations, sources or participants.", 400)
            if part not in out:
                out.append(part)
    if not out:
        out = list(DEFAULT_LINKS)
    return [x for x in LINKS if x in out]


def compute(primary: Proceeding, compare: list[Proceeding] | None = None, *, mode: str = "union",
            links: Iterable[str] | None = None) -> Metrics:
    """Build the eligible projection, the event-only metric graph, the indicators and the per-event rows."""
    links = parse_links(links)
    proj = P.build(primary, compare, mode=mode)
    strict = proj.mode == "strict"
    code_of = {v.proceeding.id: v.code for v in proj.views}
    pcode = proj.primary.code

    all_events = sorted((n.obj for n in proj.nodes.values() if n.kind == "event"), key=_date_key)
    truncated = len(all_events) > MAX_EVENTS
    events = {e.id: e for e in all_events[:MAX_EVENTS]}

    def nid(eid: int) -> str:
        return f"event:{eid}"

    def adj(node_id: str, prefix: str):
        for edge_id, other, _rev in proj.adj.get(node_id, []):
            if edge_id.startswith(prefix):
                yield edge_id, other

    # --- per event: what it is linked to in the eligible projection
    occ: dict[int, list[tuple]] = {}  # (anchor node id, edge ids, use|None, account|None)
    parties: dict[int, list[tuple]] = {}
    for eid in events:
        n = nid(eid)
        rows = []
        for edge_id, anchor_node in adj(n, "acc:"):
            acc = proj.edges[edge_id].obj
            rows.append((anchor_node, (edge_id,), acc.evidence_use if acc.evidence_use_id else None, acc))
        for about_id, prop_node in adj(n, "about:"):
            for use_edge, use_node in adj(prop_node, "use:"):
                if use_edge != use_node:  # the "use:N" edge runs use node -> proposition
                    continue
                cites = f"cites:{use_node.split(':')[1]}"
                if cites in proj.edges:
                    rows.append((proj.edges[cites].target, (about_id, use_edge, cites), proj.edges[use_edge].obj, None))
        occ[eid] = rows
        parties[eid] = [(edge_id, party_node) for edge_id, party_node in adj(n, "role:")]

    # --- the metric graph's links
    raw_links: list[tuple] = []
    if "relations" in links:
        for e in proj.edges.values():
            if not e.id.startswith("rel:"):
                continue
            a, b = int(e.source.split(":")[1]), int(e.target.split(":")[1])
            if a in events and b in events:
                raw_links.append((a, b, "relation", e.obj.get_kind_display(), [e.id]))
    if "sources" in links:
        by_anchor: dict[str, dict[int, list[str]]] = {}
        for eid, rows in occ.items():
            for anchor_node, edge_ids, _u, _a in rows:
                by_anchor.setdefault(anchor_node, {}).setdefault(eid, []).extend(edge_ids)
        for anchor_node in sorted(by_anchor, key=P.natural_key):
            evs = sorted(by_anchor[anchor_node])
            if len(evs) < 2:
                continue
            a_obj = proj.nodes[anchor_node].obj
            label = f"Both cite {a_obj.version.evidence_item.label} {_pages(a_obj)}".strip()
            for i, a in enumerate(evs):
                for b in evs[i + 1:]:
                    raw_links.append((a, b, "source", label,
                                      sorted(set(by_anchor[anchor_node][a]) | set(by_anchor[anchor_node][b]))))
    if "participants" in links:
        by_party: dict[str, dict[int, list[str]]] = {}
        for eid, rows in parties.items():
            for edge_id, party_node in rows:
                by_party.setdefault(party_node, {}).setdefault(eid, []).append(edge_id)
        for party_node in sorted(by_party, key=P.natural_key):
            evs = sorted(by_party[party_node])
            if len(evs) < 2:
                continue
            label = f"Both involve {proj.nodes[party_node].obj.display_name}"
            for i, a in enumerate(evs):
                for b in evs[i + 1:]:
                    raw_links.append((a, b, "participant", label,
                                      sorted(set(by_party[party_node][a]) | set(by_party[party_node][b]))))

    G, pair_links, collapsed = collapse(raw_links)
    G.add_nodes_from(events)
    ind = indicators(G)
    m = Metrics(proj=proj, links=links, events=events, graph=G, pair_links=pair_links, collapsed=collapsed,
                truncated=truncated, ind=ind)

    # --- incidents, issue coverage
    def inc_label(inc) -> str:
        code = code_of[inc.proceeding_id]
        return inc.local_id if code == pcode else f"{code} {inc.local_id}"

    incidents_of: dict[int, list] = {}
    claims_of: dict[int, list] = {}
    for eid in events:
        incs = [proj.nodes[node].obj for _e, node in adj(nid(eid), "member:")]
        incidents_of[eid] = sorted(incs, key=lambda i: (i.proceeding_id != primary.id, i.proceeding_id, i.id))
        claims_of[eid] = [proj.nodes[node].obj for _e, node in adj(nid(eid), "ce:")
                          if proj.nodes[node].obj.proceeding_id == primary.id]
    members_of_incident: dict[int, set[int]] = {}
    for eid, incs in incidents_of.items():
        for inc in incs:
            members_of_incident.setdefault(inc.id, set()).add(eid)

    # --- accounts (dispute): every visible account, sourced or not, per the View rules
    accounts: dict[int, list] = {}
    for acc in EventAccount.objects.filter(event_id__in=list(events)).select_related(
        "evidence_use__anchor__version", "anchor__version"
    ):
        node = proj.nodes[nid(acc.event_id)]
        visible_in = [v.code for v in proj.views if v.code in node.cases and v.account_visible(acc)]
        if visible_in and (not strict or pcode in visible_in):
            accounts.setdefault(acc.event_id, []).append(acc)

    paper = None
    if primary.binders.exists():
        from .issue_matrix import _Paper

        paper = _Paper(primary)

    for eid, e in events.items():
        node = proj.nodes[nid(eid)]
        direct_claims = sorted({c.local_id for c in claims_of[eid]}, key=_natural)
        elements: dict[int, object] = {}
        for _about, prop_node in adj(nid(eid), "about:"):
            prop = proj.nodes[prop_node].obj
            if prop.proceeding_id != primary.id:
                continue
            for _ep, target in adj(prop_node, "ep:"):
                if target.startswith("element:"):
                    el = proj.nodes[target].obj
                    elements[el.id] = el
        direct_elements = [{"id": el.id, "label": el.label, "claim": el.claim.local_id}
                           for el in sorted(elements.values(), key=lambda x: (_natural(x.claim.local_id), x.order, x.id))]
        indirect = set()
        for inc in incidents_of[eid]:
            if inc.proceeding_id != primary.id:
                continue
            for other in members_of_incident.get(inc.id, ()):
                indirect |= {c.local_id for c in claims_of[other]}
        indirect_claims = sorted(indirect - set(direct_claims), key=_natural)

        neighbours = list(G.neighbors(eid)) if eid in G else []
        bridged = []
        seen_inc = set()
        for x in [eid, *sorted(neighbours, key=lambda k: _date_key(events[k]))]:
            for inc in incidents_of[x]:
                if inc.id not in seen_inc:
                    seen_inc.add(inc.id)
                    bridged.append(inc_label(inc))
        bridges_incidents = bridged if len(bridged) >= 2 else []

        uses = {}
        bare = {}
        for anchor_node, _edges, use, acc in occ[eid]:
            if use is not None:
                uses[use.id] = use
            elif acc is not None:
                bare[acc.id] = proj.nodes[anchor_node].obj
        sources = _count_sources(primary, list(uses.values()), list(bare.values()))

        accs = accounts.get(eid, [])
        competing = sum(1 for a in accs if a.relation == EventAccount.Relation.COMPETING)
        differing = sum(1 for a in accs if not _same_date(a, e))
        contrary = sum(
            1 for edge_id, _o in adj(nid(eid), "rel:")
            if proj.edges[edge_id].dispute_state == EventRelation.DisputeState.DISPUTED
            or proj.edges[edge_id].obj.kind == EventRelation.Kind.ALTERNATIVE_EXPLANATION
        )
        disputed = bool(competing or differing)

        gaps = []
        if e.precision == Precision.UNKNOWN:
            gaps.append({"code": "unknown_date", "message": "Date not recorded yet"})
        if sources["occurrences"] == 0:
            gaps.append({"code": "no_source",
                         "message": "No source recorded for this event yet — a coverage gap, not proof it did not "
                                    "happen"})
        if sources.get("unreviewed_candidates"):
            gaps.append({"code": "unreviewed_origin",
                         "message": f"{_plural(sources['unreviewed_candidates'], 'possible common origin')} among "
                                    "its sources not reviewed yet"})
        if paper is not None:
            for anchor_node, _edges, _u, _a in occ[eid]:
                node_a = proj.nodes[anchor_node]
                if pcode in node_a.cases and node_a.obj.page_start and not paper(node_a.obj.version,
                                                                                  node_a.obj.page_start):
                    gaps.append({"code": "no_paper",
                                 "message": "A cited page has no binder placement in this proceeding"})
                    break

        metrics = {
            "issue_coverage": {"direct_claims": direct_claims, "direct_elements": direct_elements,
                               "indirect_claims": indirect_claims,
                               "claim_level": claim_level_links(proj, eid, primary.id)},
            "cross_case": {"count": len(node.cases), "cases": list(node.cases)},
            **ind[eid],
            "bridges_incidents": bridges_incidents,
            "sources": sources,
            "dispute": {"disputed": disputed, "competing_accounts": competing, "contrary_relations": contrary},
            "gaps": gaps,
        }
        m.rows[eid] = {
            "event": {"id": e.id, "description": e.description, "date_label": e.date_label,
                      "precision": e.precision, "cases": list(node.cases), "disputed": disputed},
            "incidents": [{"local_id": inc_label(i), "label": i.label} for i in incidents_of[eid]],
            "review": None,
            "metrics": metrics,
            "explanation": "",
        }

    # --- the user's reviews: attached alongside, never read by any indicator above
    for r in reviews_qs(primary):
        payload = review_payload(r)
        if r.event_id:
            if r.event_id in m.rows:
                m.reviews[r.event_id] = payload
        else:
            m.incident_reviews.append(payload)
    for eid, row in m.rows.items():
        row["review"] = m.reviews.get(eid)
        row["explanation"] = explain(row)
    return m


def claim_level_links(proj: P.Projection, event_id: int, proceeding_id: int) -> list[dict]:
    """Allegation-level links (no element) of one event: ``[{"claim": local id, "propositions": [local ids]}]``.

    A proposition about the event linked to an allegation without naming an element. Read from the eligible
    projection only (a hidden or rejected proposition, link or event never counts) and from the given
    proceeding's propositions. Kept apart from ``direct_elements``: never merged into element coverage or a score.
    """
    by_claim: dict[str, set[str]] = {}
    for about_id, prop_node, _rev in proj.adj.get(f"event:{event_id}", []):
        if not about_id.startswith("about:"):
            continue
        prop = proj.nodes[prop_node].obj
        if prop.proceeding_id != proceeding_id:
            continue
        for ep_id, target, _r in proj.adj.get(prop_node, []):
            if ep_id.startswith("ep:") and target.startswith("claim:"):
                by_claim.setdefault(proj.nodes[target].obj.local_id, set()).add(prop.local_id)
    return [{"claim": c, "propositions": sorted(ps, key=_natural)}
            for c, ps in sorted(by_claim.items(), key=lambda kv: _natural(kv[0]))]


def _natural(local_id: str) -> tuple:
    import re

    m = re.match(r"^(.*?)(\d+)$", local_id or "")
    return (m.group(1), int(m.group(2))) if m else (local_id or "", 0)


# ------------------------------------------------------------------ explanation


def explain(row: dict) -> str:
    """One plain sentence from the raw indicators and the user's review. No ranking words."""
    mt = row["metrics"]
    cov = mt["issue_coverage"]
    parts: list[str] = []
    by_claim: dict[str, int] = {}
    for el in cov["direct_elements"]:
        by_claim[el["claim"]] = by_claim.get(el["claim"], 0) + 1
    issue = [f"{_plural(n, 'element')} of {c}" for c, n in by_claim.items()]
    others = [c for c in cov["direct_claims"] if c not in by_claim]
    if others:
        issue.append(f"allegation{'s' if len(others) > 1 else ''} {_and(others)}")
    if issue:
        parts.append("Linked to " + _and(issue))
    claim_level = [x["claim"] for x in cov.get("claim_level") or []]
    if claim_level:
        parts.append(f"{'linked' if parts else 'Linked'} to {_and(claim_level)} at allegation level (no element)")
    if cov["indirect_claims"]:
        parts.append(f"{'related' if parts else 'Related'} to {_and(cov['indirect_claims'])} through its incidents")
    deg = mt["degree"]
    parts.append(f"connected to {_plural(deg, 'other event')} in this projection" if deg
                 else "not connected to other events in this projection")
    if mt["bridges_incidents"]:
        parts.append(f"connects {_and(mt['bridges_incidents'])} in this projection")
    if mt["articulation"]:
        parts.append("removing it would disconnect part of this projection")
    src = mt["sources"]
    if src["occurrences"]:
        parts.append(f"{_plural(src['occurrences'], 'occurrence')} from {_plural(src['origins'], 'origin')}")
    else:
        parts.append("no source recorded yet")
    if mt["cross_case"]["count"] >= 2:
        parts.append(f"visible in {_and(mt['cross_case']['cases'])}")
    d = mt["dispute"]
    if d["competing_accounts"]:
        parts.append(_plural(d["competing_accounts"], "competing account"))
    if d["contrary_relations"]:
        parts.append(_plural(d["contrary_relations"], "disputed or alternative relation"))
    review = row.get("review")
    if review:
        parts.append(f"marked {PRIORITY_TEXT.get(review['priority'], review['priority'])} in review")
    sentence = "; ".join(parts)
    return sentence[:1].upper() + sentence[1:] + "."


# ------------------------------------------------------------------ responses


def _sort_key(sort: str, events: dict):
    def key(row: dict):
        mt = row["metrics"]
        e = events[row["event"]["id"]]
        if sort == "date":
            return _date_key(e)
        if sort == "priority":
            r = row["review"]
            primary = PRIORITY_RANK.get(r["priority"], 5) if r else 5
        elif sort == "issue_coverage":
            cov = mt["issue_coverage"]
            primary = (-(len(cov["direct_claims"]) + len(cov["direct_elements"])), -len(cov["indirect_claims"]))
        elif sort == "degree":
            primary = -mt["degree"]
        elif sort == "betweenness":
            primary = -mt["betweenness"]
        elif sort == "articulation":
            primary = 0 if mt["articulation"] else 1
        elif sort == "independent_sources":
            primary = -mt["sources"]["origins"]
        elif sort == "dispute":
            d = mt["dispute"]
            primary = (0 if d["disputed"] else 1, -(d["competing_accounts"] + d["contrary_relations"]))
        elif sort == "gaps":
            primary = -len(mt["gaps"])
        elif sort == "cross_case":
            primary = -mt["cross_case"]["count"]
        else:
            primary = 0
        return (primary, *_date_key(e))

    return key


def description(m: Metrics) -> str:
    joins = []
    if "relations" in m.links:
        joins.append("an eligible event relation links them (rejected relations excluded)")
    if "sources" in m.links:
        joins.append("eligible accounts or evidence uses of both cite the same source passage")
    if "participants" in m.links:
        joins.append("they share a recorded participant")
    scope = "rows this case may see"
    if len(m.proj.views) > 1:
        others = _and([v.code for v in m.proj.views[1:]])
        scope = (f"rows {m.proj.primary.code} may see (compared cases {others} only add tags)"
                 if m.proj.mode == "strict" else f"rows {m.proj.primary.code} or {others} may see")
    return (
        "Events only, undirected and unweighted. Two events are joined when " + " or ".join(joins) + ". "
        "Parallel links between the same two events count as one edge. Computed on " + scope + "."
    )


def projection_payload(m: Metrics) -> dict:
    excluded = ["Allegation, case, element, proposition, incident and party nodes are not part of the projection "
                "(hubs distort rankings)",
                "Rejected relations and rows this case may not see"]
    if "participants" not in m.links:
        excluded.append("Shared participants (turned off: one party in every event is a hub)")
    if "relations" not in m.links:
        excluded.append("Event relations (turned off)")
    if "sources" not in m.links:
        excluded.append("Shared sources (turned off)")
    return {
        "links": list(m.links),
        "description": description(m),
        "events": m.graph.number_of_nodes(),
        "edges": m.graph.number_of_edges(),
        "collapsed_parallel": m.collapsed,
        "excluded": excluded,
        "truncated": m.truncated,
    }


def coverage_payload(m: Metrics) -> dict:
    cov = _coverage(m.primary)
    if m.truncated:
        cov["complete"] = False
        cov["notes"].append({"code": "metrics_truncated",
                             "message": f"Indicators were computed on the first {MAX_EVENTS} events by date only."})
    return cov


def resolve_claim(proceeding: Proceeding, local_id: str):
    from caseorg_core.cases.models import ClaimIssue

    claim = ClaimIssue.objects.filter(proceeding=proceeding, local_id=local_id).first()
    if claim is None:
        raise P.not_found()
    return claim


def key_events(primary: Proceeding, compare: list[Proceeding] | None = None, *, mode: str = "union",
               links: Iterable[str] | None = None, sort: str = "degree", claim: str | None = None,
               incident: str | None = None, limit: int = DEFAULT_LIMIT) -> dict:
    """``KeyEventsResponse`` for the primary proceeding (and compared cases)."""
    if sort not in SORTS:
        raise AnalysisError("Unknown sort.", 400)
    limit = max(1, min(int(limit or DEFAULT_LIMIT), MAX_LIMIT))
    m = compute(primary, compare, mode=mode, links=links)
    rows = list(m.rows.values())
    if claim:
        resolve_claim(primary, claim)

        def touches(row):
            cov = row["metrics"]["issue_coverage"]
            return (claim in cov["direct_claims"] or claim in cov["indirect_claims"]
                    or any(el["claim"] == claim for el in cov["direct_elements"])
                    or any(x["claim"] == claim for x in cov["claim_level"]))

        rows = [r for r in rows if touches(r)]
    if incident:
        from ..models import Incident

        inc = Incident.objects.filter(proceeding=primary, local_id=incident).first()
        if inc is None or not m.proj.has(f"incident:{inc.id}"):
            raise P.not_found()
        rows = [r for r in rows if any(i["local_id"] == inc.local_id for i in r["incidents"])]
    rows.sort(key=_sort_key(sort, m.events))
    return {
        "cases": m.proj.codes,
        "mode": m.proj.mode,
        "sort": sort,
        "projection": projection_payload(m),
        "rows": rows[:limit],
        "incident_reviews": m.incident_reviews,
        "coverage": coverage_payload(m),
        "limits": list(LIMITS),
    }


def key_event_detail(primary: Proceeding, event_id: int, compare: list[Proceeding] | None = None, *,
                     mode: str = "union", links: Iterable[str] | None = None) -> dict:
    """``KeyEventDetail``: the row plus neighbours with the original projection edge ids. Not visible → 404."""
    m = compute(primary, compare, mode=mode, links=links)
    if event_id not in m.rows:
        raise P.not_found()
    row = m.rows[event_id]
    neighbours = []
    for other in sorted(m.graph.neighbors(event_id), key=lambda k: _date_key(m.events[k])):
        key = (event_id, other) if event_id <= other else (other, event_id)
        neighbours.append({"event": m.rows[other]["event"], "links": m.pair_links[key]})
    code = m.proj.primary.code
    q = "".join(f"&compare={v.code}" for v in m.proj.views[1:])
    if m.proj.mode == "strict":
        q += "&mode=strict"
    timeline_q = q.lstrip("&")
    return {
        **row,
        "neighbours": neighbours,
        "map_href": f"/c/{code}/analysis/map?root=event:{event_id}&sel=event:{event_id}{q}",
        "timeline_href": f"/c/{code}/analysis/timeline?{timeline_q + '&' if timeline_q else ''}event={event_id}",
    }
