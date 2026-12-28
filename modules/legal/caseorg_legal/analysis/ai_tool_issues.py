"""The issue tools: evidence per element, key events and the proof behind a conclusion."""

from __future__ import annotations

from collections import deque

from caseorg_core.cases.models import ClaimIssue, Proceeding
from caseorg_core.chronology import date_compare
from caseorg_core.chronology.models import EventAccount, EventRelation, Precision

from .models import ElementProposition, Incident
from .services import metrics as metrics_service
from .services import projection as P
from .services import proof as proof_service
from .services import reasoning_flags as rf
from .services.common import AnalysisError
from .services.issue_matrix import issue_matrix
from .ai_tool_definitions import MAX_ITEMS, MAX_PROOF_DEPTH, MAX_QUOTE
from .ai_tool_shapes import (
    _Dest, _NotFound, _cap, _clamp, _clip, _event_ref, _evidence, _pins_out, _prop_out, _quote, _ref_value,
    _restrict_projection, _restricted_reasoning, _steps_on,
)


def _issue_matrix(args: dict, *, user, proceeding: Proceeding, dest: _Dest) -> dict:
    claim_lid = _ref_value(args.get("claim"), "claim", numeric=False)
    element_id = _ref_value(args["element"], "element", numeric=True) if args.get("element") else None
    data = issue_matrix(proceeding, user=user, claim_local_id=claim_lid)
    if not data["claims"]:
        raise _NotFound
    c = data["claims"][0]
    if element_id is not None and not any(e["id"] == element_id for e in c["elements"]):
        raise _NotFound
    r = _restricted_reasoning(proceeding, dest)
    ids = [u["anchor_id"] for d in c["evidence"].values() for u in d]
    for e in c["elements"]:
        for link in e["propositions"]:
            ids += [u["anchor_id"] for d in link["proposition"]["evidence"].values() for u in d]
    for link in c["propositions"]:
        ids += [u["anchor_id"] for d in link["proposition"]["evidence"].values() for u in d]
    dest.prime(ids)
    state = {"truncated": False}
    elements = []
    for e in c["elements"]:
        if element_id is not None and e["id"] != element_id:
            continue
        links = e["propositions"]
        if len(links) > MAX_ITEMS:
            state["truncated"] = True
        elements.append({
            "ref": f"element:{e['id']}", "label": e["label"], "description": _clip(e["description"]),
            "review_status": e["review_status"],
            "propositions": [_prop_out(link, dest, state) for link in links[:MAX_ITEMS]],
            "inferences": _steps_on(r, element_id=e["id"]),
            "authorities": _pins_out(e["authorities"]),
            "gaps": e["gaps"],
        })
    if len(elements) > MAX_ITEMS:
        state["truncated"] = True
        elements = elements[:MAX_ITEMS]
    out = {
        "claim": {"ref": f"claim:{c['local_id']}", "title": c["title"], "status": c["status"],
                  "advanced_by": (c.get("advanced_by") or {}).get("name"),
                  "brought_by": c.get("brought_by") or "", "against": c.get("against") or "",
                  "against_joinder": c.get("against_joinder") or "",
                  "positions": [{"party": (p.get("party") or {}).get("name"), "stance": p.get("stance"),
                                 "summary": _clip(p.get("summary"), 400)} for p in c["positions"][:MAX_ITEMS]]},
        "elements": elements,
    }
    if element_id is None:
        evidence, counts, rows = _evidence(c["evidence"], dest, state)
        claim_links = c["propositions"]
        if len(claim_links) > MAX_ITEMS:
            state["truncated"] = True
        out["claim"].update(
            evidence=evidence, counts=counts,
            propositions=[_prop_out(link, dest, state) for link in claim_links[:MAX_ITEMS]],
            inferences=_steps_on(r, claim_id=c["id"]), authorities=_pins_out(c["authorities"]),
            gaps=[g for g in c["gaps"] if g["code"] != "no_evidence"] + (
                [{"code": "no_evidence", "message": "No evidence or proposition linked yet"}]
                if not rows and not claim_links else []),
        )
    out["note"] = "Counts are navigation aids. A gap is a workflow prompt, never a finding that something is false."
    out["truncated"] = state["truncated"]
    return out


# ------------------------------------------------------------------ list_key_event_candidates


def _key_event_rows(proj: P.Projection, proceeding: Proceeding, dest: _Dest) -> tuple[list[dict], dict]:
    """The metrics service's event indicators, computed on the destination-restricted projection."""
    from datetime import date

    def date_key(e):
        return (e.date_start is None, e.date_start or date.max, e.id)

    all_events = sorted((n.obj for n in proj.nodes.values() if n.kind == "event"), key=date_key)
    events = {e.id: e for e in all_events[:metrics_service.MAX_EVENTS]}

    def adj(node_id: str, prefix: str):
        for edge_id, other, _rev in proj.adj.get(node_id, []):
            if edge_id.startswith(prefix):
                yield edge_id, other

    occ: dict[int, list[tuple]] = {}
    for eid in events:
        n, rows = f"event:{eid}", []
        for edge_id, anchor_node in adj(n, "acc:"):
            acc = proj.edges[edge_id].obj
            rows.append((anchor_node, (edge_id,), acc.evidence_use if acc.evidence_use_id else None, acc))
        for about_id, prop_node in adj(n, "about:"):
            for use_edge, use_node in adj(prop_node, "use:"):
                if use_edge != use_node:
                    continue
                cites = f"cites:{use_node.split(':')[1]}"
                if cites in proj.edges:
                    rows.append((proj.edges[cites].target, (about_id, use_edge, cites), proj.edges[use_edge].obj, None))
        occ[eid] = rows

    raw = []
    for e in proj.edges.values():
        if e.id.startswith("rel:"):
            a, b = int(e.source.split(":")[1]), int(e.target.split(":")[1])
            if a in events and b in events:
                raw.append((a, b, "relation", e.obj.get_kind_display(), [e.id]))
    by_anchor: dict[str, dict[int, list[str]]] = {}
    for eid, rows in occ.items():
        for anchor_node, edge_ids, _u, _a in rows:
            by_anchor.setdefault(anchor_node, {}).setdefault(eid, []).extend(edge_ids)
    for anchor_node in sorted(by_anchor, key=P.natural_key):
        evs = sorted(by_anchor[anchor_node])
        for i, a in enumerate(evs):
            for b in evs[i + 1:]:
                raw.append((a, b, "source", "Shared source",
                            sorted(set(by_anchor[anchor_node][a]) | set(by_anchor[anchor_node][b]))))
    G, _pairs, _collapsed = metrics_service.collapse(raw)
    G.add_nodes_from(events)
    ind = metrics_service.indicators(G)

    incidents_of = {eid: sorted((proj.nodes[nd].obj for _e, nd in adj(f"event:{eid}", "member:")), key=lambda i: i.id)
                    for eid in events}
    claims_of = {eid: [proj.nodes[nd].obj for _e, nd in adj(f"event:{eid}", "ce:")] for eid in events}
    members_of: dict[int, set[int]] = {}
    for eid, incs in incidents_of.items():
        for inc in incs:
            members_of.setdefault(inc.id, set()).add(eid)

    view = proj.primary
    accounts: dict[int, list] = {}
    for acc in EventAccount.objects.filter(event_id__in=list(events)).select_related(
            "evidence_use__anchor__version", "anchor__version"):
        anchor_id = acc.evidence_use.anchor_id if acc.evidence_use_id else acc.anchor_id
        if view.account_visible(acc) and (anchor_id is None or dest.anchor_ok(anchor_id)):
            accounts.setdefault(acc.event_id, []).append(acc)

    reviews = {r.event_id: metrics_service.review_payload(r)
               for r in metrics_service.reviews_qs(proceeding) if r.event_id in events}
    out = []
    for eid, e in events.items():
        direct_claims = sorted({c.local_id for c in claims_of[eid]}, key=metrics_service._natural)
        elements = {}
        for _about, prop_node in adj(f"event:{eid}", "about:"):
            for _ep, target in adj(prop_node, "ep:"):
                if target.startswith("element:"):
                    el = proj.nodes[target].obj
                    elements[el.id] = el
        direct_elements = [{"id": el.id, "label": el.label, "claim": el.claim.local_id}
                           for el in sorted(elements.values(), key=lambda x: (x.claim_id, x.order, x.id))]
        indirect = set()
        for inc in incidents_of[eid]:
            for other in members_of.get(inc.id, ()):
                indirect |= {c.local_id for c in claims_of[other]}
        neighbours = list(G.neighbors(eid)) if eid in G else []
        bridged, seen_inc = [], set()
        for x in [eid, *sorted(neighbours, key=lambda k: date_key(events[k]))]:
            for inc in incidents_of[x]:
                if inc.id not in seen_inc:
                    seen_inc.add(inc.id)
                    bridged.append(inc.local_id)
        uses, bare = {}, {}
        for anchor_node, _edges, use, acc in occ[eid]:
            if use is not None:
                uses[use.id] = use
            elif acc is not None:
                bare[acc.id] = proj.nodes[anchor_node].obj
        sources = metrics_service._count_sources(proceeding, list(uses.values()), list(bare.values()))
        accs = accounts.get(eid, [])
        competing = sum(1 for a in accs if a.relation == EventAccount.Relation.COMPETING)
        differing = date_compare.conflicting(e, accs)
        contrary = sum(
            1 for edge_id, _o in adj(f"event:{eid}", "rel:")
            if proj.edges[edge_id].dispute_state == EventRelation.DisputeState.DISPUTED
            or proj.edges[edge_id].obj.kind == EventRelation.Kind.ALTERNATIVE_EXPLANATION
        )
        gaps = []
        if e.precision == Precision.UNKNOWN:
            gaps.append({"code": "unknown_date", "message": "Date not recorded yet"})
        if sources["occurrences"] == 0:
            gaps.append({"code": "no_source", "message": "No source recorded for this event yet — a coverage gap, "
                                                         "not proof it did not happen"})
        node = proj.nodes[f"event:{eid}"]
        row = {
            "event": {"id": e.id, "description": e.description, "date_label": e.date_label},
            "incidents": [{"local_id": i.local_id, "label": i.label} for i in incidents_of[eid]],
            "review": reviews.get(eid),
            "metrics": {
                "issue_coverage": {"direct_claims": direct_claims, "direct_elements": direct_elements,
                                   "indirect_claims": sorted(indirect - set(direct_claims),
                                                             key=metrics_service._natural),
                                   "claim_level": metrics_service.claim_level_links(proj, eid, proceeding.id)},
                "cross_case": {"count": len(node.cases), "cases": list(node.cases)},
                **ind[eid],
                "bridges_incidents": bridged if len(bridged) >= 2 else [],
                "sources": sources,
                "dispute": {"disputed": bool(competing or differing), "competing_accounts": competing,
                            "contrary_relations": contrary},
                "gaps": gaps,
            },
        }
        row["explanation"] = metrics_service.explain(row)
        out.append(row)
    return out, events


def _key_events(args: dict, *, user, proceeding: Proceeding, dest: _Dest) -> dict:
    sort = args.get("sort") or "degree"
    if sort not in metrics_service.SORTS:
        return {"error": "Unknown sort. Use: " + ", ".join(metrics_service.SORTS) + "."}
    limit = _clamp(args.get("limit"), 1, MAX_ITEMS, 15)
    claim = _ref_value(args["claim"], "claim", numeric=False) if args.get("claim") else None
    incident = _ref_value(args["incident"], "incident", numeric=False) if args.get("incident") else None
    if claim and not ClaimIssue.objects.filter(proceeding=proceeding, local_id=claim).exists():
        raise _NotFound
    if incident and not Incident.objects.filter(proceeding=proceeding, local_id=incident).exists():
        raise _NotFound
    proj = _restrict_projection(P.build(proceeding), dest)
    rows, events = _key_event_rows(proj, proceeding, dest)
    if claim:
        rows = [r for r in rows if claim in r["metrics"]["issue_coverage"]["direct_claims"]
                or claim in r["metrics"]["issue_coverage"]["indirect_claims"]
                or any(el["claim"] == claim for el in r["metrics"]["issue_coverage"]["direct_elements"])
                or any(x["claim"] == claim for x in r["metrics"]["issue_coverage"]["claim_level"])]
    if incident:
        rows = [r for r in rows if any(i["local_id"] == incident for i in r["incidents"])]
    rows.sort(key=metrics_service._sort_key(sort, events))
    out = []
    for r in rows[:limit]:
        mt = r["metrics"]
        out.append({
            "event": _event_ref(r["event"]),
            "incidents": [f"incident:{i['local_id']}" for i in r["incidents"]],
            "review": {"priority": r["review"]["priority"], "explanation": _clip(r["review"]["explanation"])}
            if r["review"] else None,
            "indicators": {"degree": mt["degree"], "betweenness": mt["betweenness"],
                           "articulation": mt["articulation"], "component_size": mt["component"]["size"],
                           "bridges_incidents": [f"incident:{x}" for x in mt["bridges_incidents"]]},
            "issue_coverage": {"claims": [f"claim:{c}" for c in mt["issue_coverage"]["direct_claims"]],
                               "elements": [f"element:{el['id']}" for el in mt["issue_coverage"]["direct_elements"]],
                               "through_incidents": [f"claim:{c}" for c in mt["issue_coverage"]["indirect_claims"]],
                               "claim_level": [{"claim": f"claim:{x['claim']}",
                                                "propositions": [f"prop:{p}" for p in x["propositions"]]}
                                               for x in mt["issue_coverage"]["claim_level"]]},
            "sources": {k: mt["sources"].get(k, 0) for k in ("occurrences", "items", "origins")},
            "dispute": mt["dispute"],
            "gaps": mt["gaps"],
            "explanation": r["explanation"],
        })
    return {
        "sort": sort,
        "rows": out,
        "total": len(rows),
        "limits": list(metrics_service.LIMITS),
        "truncated": len(rows) > limit,
    }


# ------------------------------------------------------------------ get_argument_proof


def _proof(args: dict, *, user, proceeding: Proceeding, dest: _Dest) -> dict:
    given = [k for k in ("argument", "claim", "inference") if args.get(k) not in (None, "")]
    if len(given) != 1:
        return {"error": "Give exactly one of argument, claim or inference."}
    kind = given[0]
    value = _ref_value(args[kind], kind, numeric=kind == "argument")
    r = _restricted_reasoning(proceeding, dest)
    eps = list(ElementProposition.objects.filter(claim__proceeding=proceeding, proposition__proceeding=proceeding)
               .select_related("claim", "element__claim").order_by("id"))
    try:
        scope, roots, _nodes, _claim = proof_service._resolve(proceeding, r, kind, value, eps)
    except AnalysisError:
        raise _NotFound from None

    level, order, queue = {}, [], deque()
    for sid in roots:
        if sid not in level:
            level[sid] = 0
            queue.append(sid)
    while queue:
        sid = queue.popleft()
        order.append(sid)
        if level[sid] >= MAX_PROOF_DEPTH:
            continue
        for _g, p in r.premises(r.steps[sid]):
            if p.inference_id and p.inference_id not in level:
                level[p.inference_id] = level[sid] + 1
                queue.append(p.inference_id)
    steps, truncated = _cap(order)

    def conclusion(s) -> dict:
        ck, cid, label = rf.conclusion_of(s)
        if ck == "prop":
            ref = f"prop:{s.conclusion_proposition.local_id}"
        elif ck == "claim":
            ref = f"claim:{s.conclusion_claim.local_id}"
        else:
            ref = f"element:{cid}"
        return {"kind": ck, "ref": ref, "label": label}

    def premise(p) -> dict:
        if p.proposition_id:
            return {"kind": "prop", "ref": f"prop:{p.proposition.local_id}", "text": _clip(p.proposition.text)}
        if p.evidence_use_id:
            u = p.evidence_use
            return {"kind": "use", "ref": f"use:{u.id}", "anchor": f"anchor:{u.anchor_id}",
                    "label": rf.anchor_label(u.anchor), "direction": u.direction, **_quote(u.anchor.quote)}
        return {"kind": "inference", "ref": f"inference:{p.inference.local_id}"}

    def source(rs) -> dict:
        a = rs.evidence_use.anchor if rs.evidence_use_id else rs.anchor
        return {"direction": rs.direction, "anchor": f"anchor:{a.id}", "label": rf.anchor_label(a),
                "use": f"use:{rs.evidence_use_id}" if rs.evidence_use_id else None, **_quote(a.quote or a.description)}

    def challenger_ref(c) -> str | None:
        if c.by_argument_id:
            return f"argument:{c.by_argument_id}"
        if c.by_proposition_id:
            return f"prop:{c.by_proposition.local_id}"
        if c.by_use_id:
            return f"use:{c.by_use_id}"
        if c.by_inference_id:
            return f"inference:{c.by_inference.local_id}"
        return None

    out_steps = []
    for sid in steps:
        s = r.steps[sid]
        out_steps.append({
            "ref": f"inference:{s.local_id}",
            "reasoning": _clip(s.reasoning, MAX_QUOTE),
            "review_status": s.review_status,
            "proponent": rf.party_name(s.proponent) if s.proponent_id else None,
            "argument": f"argument:{s.argument_id}" if s.argument_id else None,
            "conclusion": conclusion(s),
            "groups": [{"label": g.label, "kind": g.kind, "premises": [premise(p) for p in g.premises.all()]}
                       for g in r.groups(s)],
            "sources": [source(rs) for rs in s.sources.all()][:MAX_ITEMS],
            "flags": [{"code": f["code"], "text": f["text"]} for f in r.flags.get(sid, [])],
            "challenges": [
                {"kind": c.kind, "kind_label": c.get_kind_display(), "reasoning": _clip(c.reasoning, MAX_QUOTE),
                 "review_status": c.review_status, "challenger": rf.challenger_name(c),
                 "challenger_ref": challenger_ref(c),
                 "target_premise": rf.premise_label(c.target_premise) if c.target_premise_id else None,
                 "sources": [source(rs) for rs in c.sources.all()][:MAX_ITEMS]}
                for c in sorted(r.step_challenges(sid), key=lambda c: c.id)
            ][:MAX_ITEMS],
            "collapsed": level[sid] >= MAX_PROOF_DEPTH and any(
                p.inference_id for _g, p in r.premises(s)),
        })
    shown = set(steps)
    scope_ref = {
        "argument": lambda: f"argument:{scope['id']}",
        "claim": lambda: f"claim:{scope['local_id']}",
        "inference": lambda: f"inference:{scope['local_id']}",
    }[kind]()
    return {
        "scope": {"kind": kind, "ref": scope_ref, "label": scope["label"]},
        "steps": out_steps,
        "cycles": [[f"inference:{r.steps[x].local_id}" for x in cyc] for cyc in r.cycles
                   if all(x in shown for x in cyc)],
        "note": "A step is someone's reasoning; a prompt is a reason to look again, not an outcome.",
        "truncated": truncated,
    }
