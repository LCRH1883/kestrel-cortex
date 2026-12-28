"""The chronology, matrix, relationship and key-event parts of a snapshot."""

from __future__ import annotations

from datetime import date

from caseorg_core.cases.models import ClaimIssue
from caseorg_core.cases.roles import show_kept
from caseorg_core.chronology.models import ClaimEvent, Event

from .snapshot_sources import (
    DIAGRAM_MAX_NODES, PRECISION_TEXT, Ctx, _anchor_of, _clip, _event_accounts, _event_cleared, _natural,
    _record_event, _relation_cleared, _relation_sources, not_found,
)


# ------------------------------------------------------------------ chronology


def _chronology(ctx: Ctx) -> dict:
    from . import timeline

    sc = ctx.scope
    tl = timeline.build(
        ctx.proceeding, [], lens=sc.kind, mode="strict", dimension="occurrence",
        claim=sc.id if sc.kind == "claim" else None, incident=sc.id if sc.kind == "incident" else None,
        date_from=ctx.date_from, date_to=ctx.date_to,
    )
    items = [i for i in tl["items"] if i["type"] == "event"]
    items += [i for i in tl["context"]["undated"] if i["type"] == "event"]
    ids = [i["event_id"] for i in items]
    events = Event.objects.in_bulk(ids)
    accounts = _event_accounts(ctx, ids)
    rows = []
    for item in items:
        event = events.get(item["event_id"])
        if event is None:
            continue
        accs = accounts.get(event.id, [])
        if not _event_cleared(ctx, event, accs):
            continue
        if item["competing_count"]:
            dispute = "Disputed"
        elif item["disputed"]:
            dispute = "Accounts differ"
        else:
            dispute = ""
        rows.append({
            "n": len(rows) + 1,
            "date_label": item["date_label"] or "Date unknown",
            "precision": PRECISION_TEXT.get(item["precision"], item["precision"]),
            "description": _clip(event.description, 2000),
            "dispute": dispute,
            "sources": _record_event(ctx, event, accs),
        })
    return {"chronology": {"rows": rows}}


# ------------------------------------------------------------------ matrix


def _matrix(ctx: Ctx) -> dict:
    from caseorg_legal.arguments.models import EvidenceUse
    from caseorg_legal.authorities.models import PinpointUse

    from ..models import FactualProposition, LegalElement, PropositionPosition
    from .issue_matrix import issue_matrix

    claim_local = ctx.scope.id if ctx.scope.kind == "claim" else None
    m = issue_matrix(ctx.proceeding, user=ctx.user, claim_local_id=claim_local)

    # Load the records behind the payload ids once.
    use_ids, prop_ids, pos_ids, pin_ids, el_ids = set(), set(), set(), set(), set()
    for c in m["claims"]:
        for p in c.get("authorities", []):
            pin_ids.add(p["id"])
        groups = [("claim", c["propositions"])] + [("el", e["propositions"]) for e in c["elements"]]
        for e in c["elements"]:
            el_ids.add(e["id"])
            for p in e["authorities"]:
                pin_ids.add(p["id"])
        for _, links in groups:
            for link in links:
                prop = link["proposition"]
                prop_ids.add(prop["id"])
                for d in ("supports", "contradicts", "context"):
                    use_ids |= {u["id"] for u in prop["evidence"][d]}
                pos_ids |= {pos["id"] for pos in prop["positions"]}
    uses = EvidenceUse.objects.select_related("anchor__version__evidence_item", "proposition", "claim").in_bulk(use_ids)
    props = FactualProposition.objects.in_bulk(prop_ids)
    positions = PropositionPosition.objects.select_related("anchor__version__evidence_item", "party__party").in_bulk(pos_ids)
    show_kept((positions.values(), "party"))
    pins = PinpointUse.objects.select_related("pinpoint__authority").in_bulk(pin_ids)
    elements = LegalElement.objects.in_bulk(el_ids)
    claims = {c.id: c for c in ClaimIssue.objects.filter(id__in=[c["id"] for c in m["claims"]])}

    def prop_row(link: dict) -> dict | None:
        prop = props[link["proposition"]["id"]]
        payload = link["proposition"]
        by_dir: dict[str, list] = {}
        for d in ("supports", "contradicts", "context"):
            by_dir[d] = [uses[u["id"]] for u in payload["evidence"][d] if u["id"] in uses]
        all_uses = [u for d in by_dir.values() for u in d]
        if not ctx.gate.proposition_ok(prop):
            if ctx.gate.proposition_said(prop):
                ctx.omit("proposition", prop.id)
            return None
        ctx.record("proposition", prop)
        ctx.records.add(("element_proposition", link["link_id"], None))
        for u in all_uses:
            ctx.record("evidence_use", u)
        out_positions = []
        for pos_payload in payload["positions"]:
            pos = positions.get(pos_payload["id"])
            if pos is None:
                continue
            if not ctx.gate.source_ok(anchor=pos.anchor) or not ctx.gate.paragraph_ok(pos.paragraph):
                if pos.anchor is None or ctx.gate.sc.anchor_visible(pos.anchor):
                    ctx.omit("position", pos.id)
                continue
            ctx.record("position", pos)
            party = pos.party.party.display_name if pos.party_id else ""
            out_positions.append({"party": party, "stance": pos.get_stance_display()})
        return {
            "local_id": prop.local_id,
            "text": _clip(prop.text, 2000),
            "supporting": ctx.refs(u.anchor for u in by_dir["supports"]),
            "contrary": ctx.refs(u.anchor for u in by_dir["contradicts"]),
            "qualifying": ctx.refs(u.anchor for u in by_dir["context"]),
            "positions": out_positions,
        }, payload

    out_claims = []
    for c in m["claims"]:
        claim = claims[c["id"]]
        ctx.record("claim", claim)
        element_rows = []
        sections = [(elements[e["id"]], e) for e in c["elements"]]
        for el, e in sections:
            ctx.record("legal_element", el)
            props_out, gaps = [], []
            for link in e["propositions"]:
                got = prop_row(link)
                if got is None:
                    continue
                row, payload = got
                props_out.append(row)
                gaps += [f"{row['local_id']}: {g['message']}" for g in payload["gaps"]]
            element_rows.append({
                "label": el.label,
                "propositions": props_out,
                "authorities": [ctx.authority_ref(pins[p["id"]]) for p in e["authorities"] if p["id"] in pins],
                "gaps": ([g["message"] for g in e["gaps"]] + gaps) if ctx.private else [],
            })
        direct = [prop_row(link) for link in c["propositions"]]
        direct = [d for d in direct if d is not None]
        claim_pins = [ctx.authority_ref(pins[p["id"]]) for p in c.get("authorities", []) if p["id"] in pins]
        if direct or claim_pins:
            element_rows.append({
                "label": "The allegation as a whole",
                "propositions": [row for row, _ in direct],
                "authorities": claim_pins,
                "gaps": [f"{row['local_id']}: {g['message']}" for row, payload in direct for g in payload["gaps"]]
                if ctx.private else [],
            })
        out_claims.append({"local_id": claim.local_id, "title": claim.title, "elements": element_rows})
    return {"matrix": {"claims": out_claims}}


# ------------------------------------------------------------------ relationship


class _Diagrams:
    """Focused diagrams with global node (N…) and register (R…) numbering."""

    def __init__(self, ctx: Ctx):
        self.ctx = ctx
        self.node_ids: dict[str, str] = {}
        self.edge_refs: dict[str, tuple[str, str]] = {}  # projection edge id -> (E id, R ref)
        self.diagrams: list[dict] = []
        self.register: list[dict] = []

    def nid(self, key: str) -> str:
        if key not in self.node_ids:
            self.node_ids[key] = f"N{len(self.node_ids) + 1}"
        return self.node_ids[key]

    def edge(self, key: str, *, relation: str, src_label: str, dst_label: str, explanation: str,
             anchors) -> tuple[str, str]:
        if key not in self.edge_refs:
            ref = f"R{len(self.register) + 1}"
            self.edge_refs[key] = (f"E{len(self.register) + 1}", ref)
            self.register.append({"ref": ref, "relation": relation, "from": src_label, "to": dst_label,
                                  "explanation": explanation, "sources": self.ctx.refs(anchors)})
        return self.edge_refs[key]


def _relationship(ctx: Ctx) -> dict:
    from . import projection as P

    view_cfg: dict = {}
    families = None
    if ctx.scope.kind == "view":
        view_cfg = ctx.scope.obj.config or {}
        families = [f for f in view_cfg.get("families") or [] if f in P.FAMILIES] or None
    proj = P.build(ctx.proceeding, None, mode="strict", families=families)

    event_objs = {int(n.split(":")[1]): proj.nodes[n].obj for n in proj.nodes if n.startswith("event:")}
    accounts = _event_accounts(ctx, event_objs.keys())

    cleared: dict[int, bool] = {}

    def event_ok(eid: int) -> bool:
        if eid not in cleared:
            e = event_objs[eid]
            cleared[eid] = ctx.in_window(e) and _event_cleared(ctx, e, accounts.get(eid, []))
        return cleared[eid]

    def label_of(node_key: str) -> tuple[str, str]:
        node = proj.nodes[node_key]
        o = node.obj
        if node.kind == "event":
            return _clip(f"{o.date_label or 'Date unknown'} — {o.description}", 140), "event"
        if node.kind == "incident":
            return _clip(f"{o.local_id} {o.label}", 140), "incident"
        if node.kind == "party":
            return _clip(o.display_name, 140), "party"
        return _clip(str(o), 140), node.kind

    D = _Diagrams(ctx)

    def edge_info(eid: str) -> dict | None:
        """Gate one projection edge; None when it may not appear."""
        e = proj.edges[eid]
        prefix = eid.split(":", 1)[0]
        o = e.obj
        if prefix == "rel":
            if not _relation_cleared(ctx, o):
                return None
            return {"label": o.get_kind_display(), "explanation": o.explanation,
                    "anchors": [_anchor_of(s) for s in _relation_sources(o)], "record": ("event_relation", o)}
        if prefix == "member":
            return {"label": f"Member ({o.get_role_display()})", "explanation": o.note if ctx.private else "",
                    "anchors": [], "record": ("incident_event", o)}
        if prefix == "role":
            return {"label": o.get_role_display(), "explanation": o.note if ctx.private else "",
                    "anchors": [], "record": ("event_role", o)}
        return None

    edge_cache: dict[str, dict | None] = {}

    def edge_ok(eid: str) -> dict | None:
        if eid not in edge_cache:
            edge_cache[eid] = edge_info(eid)
        return edge_cache[eid]

    def node_ok(key: str) -> bool:
        node = proj.nodes.get(key)
        if node is None:
            return False
        if node.kind == "event":
            return event_ok(int(key.split(":")[1]))
        return node.kind in ("incident", "party")

    def event_sort(key: str):
        o = proj.nodes[key].obj
        return (o.date_start is None, o.date_start or date.max, o.id)

    def emit(title: str, node_keys: list[str], edge_ids: list[str]) -> None:
        keys = [k for k in node_keys if node_ok(k)]
        keyset = set(keys)
        nodes = []
        for k in keys:
            label, kind = label_of(k)
            nodes.append({"id": D.nid(k), "label": label, "kind": kind})
            o = proj.nodes[k].obj
            if kind == "event":
                _record_event(ctx, o, accounts.get(o.id, []))
            elif kind == "incident":
                ctx.record("incident", o)
        edges = []
        for eid in edge_ids:
            e = proj.edges[eid]
            if e.source not in keyset or e.target not in keyset:
                continue
            info = edge_ok(eid)
            if info is None:
                continue
            ctx.record(info["record"][0], info["record"][1])
            src_label, _ = label_of(e.source)
            dst_label, _ = label_of(e.target)
            edge_id, ref = D.edge(eid, relation=info["label"], src_label=src_label, dst_label=dst_label,
                                  explanation=info["explanation"], anchors=info["anchors"])
            edges.append({"id": edge_id, "from": D.nid(e.source), "to": D.nid(e.target), "label": info["label"],
                          "register": ref})
        if nodes:
            D.diagrams.append({"n": len(D.diagrams) + 1, "title": title, "nodes": nodes, "edges": edges})

    def adjacent(key: str, prefix: str) -> list[tuple[str, str]]:
        return [(eid, other) for eid, other, _rev in proj.adj.get(key, []) if eid.startswith(prefix + ":")]

    def chunks(seq: list, size: int) -> list[list]:
        return [seq[i:i + size] for i in range(0, len(seq), size)] or [[]]

    placed: dict[str, int] = {}  # event key -> diagram group number (for the cross-links diagram)
    scoped: set[str] = set()  # event keys the scope asked for (before clearance)

    def group_diagram(title: str, head: str | None, event_keys: list[str], group_no: int) -> None:
        scoped.update(k for k in event_keys if k.startswith("event:"))
        event_keys = sorted({k for k in event_keys if node_ok(k)}, key=event_sort)
        for k in event_keys:
            placed.setdefault(k, group_no)
        head_keys = [head] if head else []
        parties: list[str] = []
        party_edges: list[str] = []
        for k in event_keys:
            for eid, other in adjacent(k, "role"):
                if other not in parties:
                    parties.append(other)
                party_edges.append(eid)
        budget = DIAGRAM_MAX_NODES - len(head_keys)
        if len(event_keys) + len(parties) <= budget:
            parts = [(event_keys, parties)]
        else:  # too many: leave parties to their own lists and split the events
            parts = [(c, []) for c in chunks(event_keys, budget)]
        for i, (evs, pts) in enumerate(parts, start=1):
            t = title if len(parts) == 1 else f"{title} (part {i} of {len(parts)})"
            keys = head_keys + evs + pts
            ks = set(keys)
            eids = sorted({eid for k in keys for eid, _o, _r in proj.adj.get(k, [])
                           if eid.split(":", 1)[0] in ("member", "rel", "role")
                           and proj.edges[eid].source in ks and proj.edges[eid].target in ks},
                          key=P.natural_key)
            emit(t, keys, eids)

    sc = ctx.scope
    if sc.kind == "view":
        roots = [r for r in view_cfg.get("roots") or [] if isinstance(r, str) and proj.has(r)]
        depth = max(1, min(int(view_cfg.get("depth") or 1), P.MAX_DEPTH))
        node_ids, _edge_ids, _trunc = P.neighbourhood(proj, roots, depth) if roots else ([], [], False)
        scoped.update(n for n in node_ids if n.startswith("event:"))
        keys = [n for n in node_ids if proj.nodes[n].kind in ("event", "incident", "party") and node_ok(n)]
        for i, part in enumerate(chunks(keys, DIAGRAM_MAX_NODES), start=1):
            ks = set(part)
            eids = sorted({eid for k in part for eid, _o, _r in proj.adj.get(k, [])
                           if eid.split(":", 1)[0] in ("member", "rel", "role")
                           and proj.edges[eid].source in ks and proj.edges[eid].target in ks}, key=P.natural_key)
            for k in part:
                placed.setdefault(k, i)
            emit("Selected view" if len(keys) <= DIAGRAM_MAX_NODES else f"Selected view (part {i})", part, eids)
    else:
        if sc.kind == "incident":
            inc_keys = [f"incident:{sc.obj.id}"]
            if not proj.has(inc_keys[0]):
                raise not_found()
            loose: list[str] = []
        else:
            if sc.kind == "claim":
                claim_events = {f"event:{eid}" for eid in
                                ClaimEvent.objects.filter(claim=sc.obj).values_list("event_id", flat=True)}
                claim_events = {k for k in claim_events if proj.has(k)}
            else:
                claim_events = {k for k in proj.nodes if k.startswith("event:")}
            incs = set()
            for k in claim_events:
                for _eid, other in adjacent(k, "member"):
                    incs.add(other)
            inc_keys = sorted(incs, key=lambda k: _natural(proj.nodes[k].obj.local_id))
            in_any = {other for k in inc_keys for _eid, other in adjacent(k, "member")}
            loose = [k for k in claim_events if k not in in_any]
            if sc.kind == "case":
                # Whole case: events outside incidents only where they carry a recorded relation.
                loose = [k for k in loose if adjacent(k, "rel")]
        group_no = 0
        for k in inc_keys:
            group_no += 1
            inc = proj.nodes[k].obj
            members = [other for _eid, other in adjacent(k, "member")]
            group_diagram(f"Incident {inc.local_id}: {inc.label}", k, members, group_no)
        if loose:
            group_no += 1
            group_diagram("Events not grouped in an incident", None, loose, group_no)

    # Cross-group links: recorded relations between events shown in different diagrams.
    cross = []
    for eid, e in sorted(proj.edges.items(), key=lambda kv: P.natural_key(kv[0])):
        if not eid.startswith("rel:"):
            continue
        a, b = placed.get(e.source), placed.get(e.target)
        if a is None or b is None or a == b:
            continue
        if not (node_ok(e.source) and node_ok(e.target)) or edge_ok(eid) is None:
            continue
        cross.append(eid)
    batch_nodes: list[str] = []
    batch_edges: list[str] = []
    batches = []
    for eid in cross:
        e = proj.edges[eid]
        new = [k for k in (e.source, e.target) if k not in batch_nodes]
        if batch_nodes and len(batch_nodes) + len(new) > DIAGRAM_MAX_NODES:
            batches.append((batch_nodes, batch_edges))
            batch_nodes, batch_edges = [], []
            new = [e.source, e.target]
        batch_nodes += new
        batch_edges.append(eid)
    if batch_edges:
        batches.append((batch_nodes, batch_edges))
    for i, (ns, es) in enumerate(batches, start=1):
        title = "Links between incidents" if len(batches) == 1 else f"Links between incidents (part {i})"
        emit(title, sorted(ns, key=event_sort), es)

    # Relations inside the scope left out for the audience (an endpoint or a source not cleared). App count only.
    for eid, e in proj.edges.items():
        if not eid.startswith("rel:") or e.source not in scoped or e.target not in scoped:
            continue
        a, b = event_objs[int(e.source.split(":")[1])], event_objs[int(e.target.split(":")[1])]
        if not (ctx.in_window(a) and ctx.in_window(b)):
            continue
        if not (node_ok(e.source) and node_ok(e.target)):
            if {("event", a.id), ("event", b.id)} & ctx._omitted:
                ctx.omit("event_relation", e.obj.id)
        else:
            edge_ok(eid)
    return {"relationship": {"diagrams": D.diagrams, "register": D.register}}


# ------------------------------------------------------------------ key events (private)


def _key_events(ctx: Ctx) -> dict:
    from . import metrics

    sc = ctx.scope
    out = metrics.key_events(
        ctx.proceeding, None, mode="strict", sort="priority",
        claim=sc.id if sc.kind == "claim" else None, incident=sc.id if sc.kind == "incident" else None,
        limit=metrics.MAX_LIMIT,
    )
    ids = [row["event"]["id"] for row in out["rows"]]
    events = Event.objects.in_bulk(ids)
    accounts = _event_accounts(ctx, ids)
    rows = []
    for row in out["rows"]:
        event = events.get(row["event"]["id"])
        if event is None or not ctx.in_window(event):
            continue
        accs = accounts.get(event.id, [])
        if not _event_cleared(ctx, event, accs):
            continue
        _record_event(ctx, event, accs)
        review = row.get("review") or {}
        if review:
            ctx.records.add(("key_event_review", review["id"], review["revision"]))
        rows.append({
            "date_label": event.date_label or "Date unknown",
            "description": _clip(event.description, 2000),
            "priority": review.get("priority_label", "") if review else "Not reviewed",
            "explanation": review.get("explanation", "") if review else "",
            "indicators": row.get("explanation", ""),
        })
    return {"key_events": {"rows": rows}}
