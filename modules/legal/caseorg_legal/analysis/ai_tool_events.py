"""The event tools: incident brief, event context, paths between records and account comparison."""

from __future__ import annotations

from caseorg_legal.arguments.services import visible_uses
from caseorg_legal.arguments.sources import SourceScope
from caseorg_core.cases.models import ClaimIssue, Proceeding, ProceedingParty
from caseorg_core.cases.roles import shown
from caseorg_core.chronology.models import EventAccount
from caseorg_core.chronology.services import ChronologyError, View, event_or_404, event_payload
from caseorg_core.citations.models import Anchor

from .models import FactualProposition, Incident, IncidentEvent, KeyEventReview
from .services import incidents as incident_service
from .services import projection as P
from .services.common import AnalysisError
from .ai_tool_definitions import MAX_ITEMS, MAX_PATHS, MAX_PATH_DEPTH, MAX_QUOTE
from .ai_tool_shapes import (
    _Dest, _NotFound, _anchor_out, _cap, _clamp, _clip, _event_ref, _filter_event, _pages, _processing,
    _ref_value, _relation_out, _restrict_projection, _src_out,
)


# ------------------------------------------------------------------ get_incident_brief


def _incident_brief(args: dict, *, user, proceeding: Proceeding, dest: _Dest) -> dict:
    local_id = _ref_value(args.get("incident"), "incident", numeric=False)
    inc = Incident.objects.select_related("parent").filter(proceeding=proceeding, local_id=local_id).first()
    if inc is None:
        raise _NotFound
    ws = incident_service.workspace(inc)
    ws.payloads = {eid: _filter_event(p, dest) for eid, p in ws.payloads.items()}
    sections = ws.sections()
    events_out, n = {}, 0
    total = sum(len(v) for v in sections.values())
    for key in incident_service.SECTION_KEYS:
        rows = []
        for row in sections[key]:
            if n >= MAX_ITEMS:
                break
            e = row["event"]
            rows.append({
                **_event_ref(e), "role": row["role"], "note": _clip(row["note"]), "precision": e["precision"],
                "uncertain": e["uncertain"], "disputed": e["disputed"], "account_count": e["account_count"],
                "competing_count": e["competing_count"],
            })
            n += 1
        events_out[key] = rows
    sources = ws.sources()
    sources_cap, src_trunc = _cap(sources)
    proc = _processing(Anchor.objects.filter(id__in=[s["anchor_id"] for s in sources_cap]).values_list("version_id", flat=True))
    vid_of = dict(Anchor.objects.filter(id__in=[s["anchor_id"] for s in sources_cap]).values_list("id", "version_id"))
    relations = ws.relations()
    rel_cap, rel_trunc = _cap(relations)
    participants = ws.participants()
    part_cap, part_trunc = _cap(participants)
    span = ws.span()
    return {
        "incident": {
            "ref": f"incident:{inc.local_id}", "label": inc.label, "summary": _clip(inc.summary, MAX_QUOTE),
            "parent": f"incident:{inc.parent.local_id}" if inc.parent_id else None,
        },
        "span": {"date_label": span["date_label"], "uncertain": span["uncertain"], "core_count": span["core_count"]},
        "sections": events_out,
        "participants": [
            {"name": p["party"]["name"], "roles": p["roles"], "events": [f"event:{e}" for e in p["events"]]}
            for p in part_cap
        ],
        "issues": [
            {"ref": f"claim:{i['claim']}", "title": i["title"], "roles": i["roles"],
             "events": [f"event:{e}" for e in i["events"]]}
            for i in ws.issues()[:MAX_ITEMS]
        ],
        "sources": [
            {**_src_out(s), "accounts": s["accounts"], "events": [f"event:{e}" for e in s["events"]],
             "text_status": proc.get(vid_of.get(s["anchor_id"]), "not_processed")}
            for s in sources_cap
        ],
        "relations": [_relation_out(r) for r in rel_cap],
        "counts": {"events": total, "sources": len(sources), "relations": len(relations),
                   "participants": len(participants)},
        "truncated": total > MAX_ITEMS or src_trunc or rel_trunc or part_trunc,
    }


# ------------------------------------------------------------------ get_event_context


def _event_context(args: dict, *, user, proceeding: Proceeding, dest: _Dest) -> dict:
    event_id = _ref_value(args.get("event"), "event", numeric=True)
    try:
        event = event_or_404(proceeding, event_id)
    except ChronologyError:
        raise _NotFound from None
    view = View(proceeding)
    payload = event_payload(event, [view], view, strict=True)
    if payload is None:
        raise _NotFound
    payload = _filter_event(payload, dest)
    acc_cap, acc_trunc = _cap(payload["accounts"])
    proc = _processing(Anchor.objects.filter(
        id__in=[a["source"]["anchor_id"] for a in acc_cap if a["source"]]).values_list("version_id", flat=True))
    vid_of = dict(Anchor.objects.filter(
        id__in=[a["source"]["anchor_id"] for a in acc_cap if a["source"]]).values_list("id", "version_id"))
    accounts = []
    for a in acc_cap:
        src = _src_out(a["source"])
        if src:
            src["text_status"] = proc.get(vid_of.get(a["source"]["anchor_id"]), "not_processed")
        accounts.append({
            "id": a["id"], "relation": a["relation"], "relation_label": a["relation_label"],
            "party": a["party"]["name"] if a["party"] else None, "source_text": _clip(a["source_text"]),
            "date_label": a["date_label"], "date_text": a["date_text"], "differs_from_event": a["differs_from_event"],
            "wording": _clip(a["wording"], MAX_QUOTE), "source": src,
        })
    rel_cap, rel_trunc = _cap(payload["relations"])
    relations = [{
        "id": r["id"], "kind": r["kind"], "kind_label": r["kind_label"], "direction": r["direction"],
        "other": _event_ref(r["other"]), "review_status": r["review_status"], "dispute_state": r["dispute_state"],
        "proponent": r["proponent"], "explanation": _clip(r["explanation"]),
        "sources": [{"anchor": f"anchor:{s['anchor_id']}", "label": s.get("label"),
                     "pages": _pages(s.get("page_start"), s.get("page_end")), "direction": s.get("direction")}
                    for s in r["sources"] if s.get("anchor_id") is not None],
    } for r in rel_cap]
    memberships = (IncidentEvent.objects.filter(event=event, incident__proceeding=proceeding)
                   .select_related("incident").order_by("incident_id"))
    props = FactualProposition.objects.filter(proceeding=proceeding, event=event).order_by("id")
    prop_rows, prop_trunc = _cap([
        {"ref": f"prop:{p.local_id}", "text": _clip(p.text), "review_status": p.review_status,
         "dispute_state": p.dispute_state} for p in props
    ])
    review = KeyEventReview.objects.filter(proceeding=proceeding, event=event).first()
    return {
        "event": {
            "ref": f"event:{event.id}", "description": _clip(event.description, MAX_QUOTE), "kind": payload["kind"],
            "date_label": payload["date_label"], "precision": payload["precision"], "date_text": payload["date_text"],
            "dated": payload["dated"], "disputed": payload["disputed"],
        },
        "accounts": accounts,
        "roles": [{"party": r["party"]["name"], "role": r["role"], "role_label": r["role_label"]}
                  for r in payload["roles"][:MAX_ITEMS]],
        "relations": relations,
        "claims": [{"ref": f"claim:{c['claim']}", "title": c["title"], "role": c["role"]} for c in payload["claims"]],
        "incidents": [{"ref": f"incident:{m.incident.local_id}", "label": m.incident.label, "role": m.role}
                      for m in memberships[:MAX_ITEMS]],
        "propositions": prop_rows,
        "review": {"priority": review.priority, "explanation": _clip(review.explanation)} if review else None,
        "counts": {"accounts": payload["account_count"], "competing_accounts": payload["competing_count"],
                   "relations": len(payload["relations"])},
        "truncated": acc_trunc or rel_trunc or prop_trunc or len(payload["roles"]) > MAX_ITEMS,
    }


# ------------------------------------------------------------------ find_relationship_paths


def _to_node(proceeding: Proceeding, ref) -> str:
    s = str(ref or "").strip()
    kind = s.partition(":")[0] if ":" in s else ""
    if kind in ("event", "anchor", "use", "element"):
        return f"{kind}:{_ref_value(s, kind, numeric=True)}"
    if kind == "claim":
        obj = ClaimIssue.objects.filter(proceeding=proceeding, local_id=_ref_value(s, kind, numeric=False)).first()
    elif kind == "incident":
        obj = Incident.objects.filter(proceeding=proceeding, local_id=_ref_value(s, kind, numeric=False)).first()
    elif kind == "prop":
        obj = FactualProposition.objects.filter(proceeding=proceeding,
                                                local_id=_ref_value(s, kind, numeric=False)).first()
    elif kind == "party":
        pp = ProceedingParty.objects.filter(proceeding=proceeding, id=_ref_value(s, kind, numeric=True)).first()
        if pp is None:
            raise _NotFound
        return f"party:{shown(pp).party_id}"
    else:
        raise _NotFound
    if obj is None:
        raise _NotFound
    return f"{kind}:{obj.id}"


def _node_ref(proj: P.Projection, node_id: str, pp_of: dict[int, int]) -> str | None:
    n = proj.nodes[node_id]
    if n.kind in ("claim", "incident", "prop"):
        return f"{n.kind}:{n.obj.local_id}"
    if n.kind == "party":
        return f"party:{pp_of[n.obj.id]}" if n.obj.id in pp_of else None
    return node_id


def _paths(args: dict, *, user, proceeding: Proceeding, dest: _Dest) -> dict:
    start = _to_node(proceeding, args.get("from"))
    goal = _to_node(proceeding, args.get("to"))
    families = args.get("families") or None
    if families is not None:
        if not isinstance(families, list) or any(f not in P.FAMILIES for f in families):
            return {"error": "Unknown relation family. Use: " + ", ".join(P.FAMILIES) + "."}
    max_depth = _clamp(args.get("max_depth"), 1, MAX_PATH_DEPTH, MAX_PATH_DEPTH)
    max_paths = _clamp(args.get("max_paths"), 1, MAX_PATHS, 3)
    proj = _restrict_projection(P.build(proceeding, families=families, roots={start, goal}), dest)
    from .services.paths import paths_payload

    try:
        out = paths_payload(proj, start, goal, max_depth=max_depth, max_paths=max_paths)
    except AnalysisError as exc:
        if exc.status == 404:
            raise _NotFound from None
        return {"error": str(exc)}
    pp_of = dict(ProceedingParty.objects.filter(proceeding=proceeding).values_list("party_id", "id"))
    nodes = {n["id"]: n for n in out["nodes"]}

    def node_out(nid: str) -> dict:
        n = nodes[nid]
        return {"ref": _node_ref(proj, nid, pp_of), "kind": n["kind"], "label": n["label"], "sublabel": n["sublabel"],
                "review_status": n["review_status"]}

    return {
        "paths": [
            {
                "length": p["length"],
                "nodes": [node_out(nid) for nid in p["nodes"]],
                "hops": [{"from": _node_ref(proj, h["from"], pp_of), "to": _node_ref(proj, h["to"], pp_of),
                          "kind": h["kind"], "family": h["family"], "label": P.EDGE_LABELS.get(h["kind"], h["kind"]),
                          "reversed": h["reversed"], "review_status": proj.edges[h["edge"]].review_status,
                          "dispute_state": proj.edges[h["edge"]].dispute_state}
                         for h in p["hops"]],
            }
            for p in out["paths"]
        ],
        "message": out["message"],
        "note": "A path is a recorded connection, not a measure of causation or strength. A reversed hop was walked "
                "against its recorded direction.",
        "truncated": out["truncated"],
    }


# ------------------------------------------------------------------ compare_source_statements


def _compare(args: dict, *, user, proceeding: Proceeding, dest: _Dest) -> dict:
    ids = [_ref_value(args.get(k), "anchor", numeric=True) for k in ("a", "b")]
    sc = SourceScope(proceeding)
    found = {a.id: a for a in Anchor.objects.select_related("version__evidence_item").filter(id__in=ids)}
    anchors = []
    for aid in ids:
        a = found.get(aid)
        if a is None or not sc.anchor_visible(a) or not dest.anchor_ok(a.pk):
            raise _NotFound
        anchors.append(a)
    if ids[0] == ids[1]:
        return {"error": "Choose two different passages."}
    proc = _processing([a.version_id for a in anchors])
    view = View(proceeding)
    uses = visible_uses(proceeding, anchor_id__in=ids)

    def usage(a: Anchor) -> dict:
        evs = []
        for acc in (EventAccount.objects.filter(event__links__proceeding=proceeding)
                    .filter(anchor=a).select_related("event", "anchor__version").order_by("event_id")):
            if view.account_visible(acc) and acc.event_id not in [e["id"] for e in evs]:
                evs.append({"id": acc.event_id, "description": acc.event.description, "date_label": acc.event.date_label})
        for acc in (EventAccount.objects.filter(event__links__proceeding=proceeding, evidence_use__anchor=a)
                    .select_related("event", "evidence_use__anchor__version").order_by("event_id")):
            if view.account_visible(acc) and acc.event_id not in [e["id"] for e in evs]:
                evs.append({"id": acc.event_id, "description": acc.event.description, "date_label": acc.event.date_label})
        mine = [u for u in uses if u.anchor_id == a.id]
        return {
            **_anchor_out(a, proc),
            "title": a.version.evidence_item.title,
            "events": [_event_ref(e) for e in evs[:MAX_ITEMS]],
            "uses": [{"ref": f"use:{u.id}", "direction": u.direction, "target": u.target_label} for u in mine[:MAX_ITEMS]],
            "truncated": len(evs) > MAX_ITEMS or len(mine) > MAX_ITEMS,
        }

    a, b = usage(anchors[0]), usage(anchors[1])
    shared = [e for e in a["events"] if e["ref"] in {x["ref"] for x in b["events"]}]
    return {
        "a": a,
        "b": b,
        "same_document": anchors[0].version.evidence_item_id == anchors[1].version.evidence_item_id,
        "same_bytes": anchors[0].version.blob_id == anchors[1].version.blob_id,
        "shared_events": shared,
        "note": "Two passages side by side. Any difference is for you to assess; it is not a finding. To flag one for "
                "review, propose an 'inconsistency' suggestion citing both.",
        "truncated": a["truncated"] or b["truncated"],
    }
