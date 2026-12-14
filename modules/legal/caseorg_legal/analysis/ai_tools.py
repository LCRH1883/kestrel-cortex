"""AI/MCP tools for the analysis workspace.

Registered into ``ai.services.tools`` (TOOL_DEFINITIONS, dispatch_tool) and so exposed to the provider tool loop and
the local stdio MCP server. Handlers take ``(args, *, user, proceeding, destination, run_id="", provider_name="",
model_id="")`` and return bounded JSON (lists of at most 25 rows, quotes of at most 1,000 characters, an explicit
``truncated`` flag).

Two filters apply to every read, in this order:

1. Visibility in the proceeding, exactly as the app computes it (``chronology.services.View``,
   ``arguments.sources.SourceScope``, ``reasoning_flags.load``, the relationship-map projection);
2. the destination: every account, evidence use, passage and citation whose document version is not in
   ``ai.services.scope.permitted_version_ids(user, proceeding, destination)`` is dropped, and so is every derived
   record (relation, reasoning step, challenge, path hop) that rests on a dropped source. Counts, flags, indicators
   and ``truncated`` are recomputed after filtering, so under ``hosted_ai`` privileged, sealed or ungranted material
   leaves no trace. Dropped rows are omitted, never redacted.

References are opaque: ``event:<id>``, ``anchor:<id>``, ``use:<id>``, ``incident:<local id>``, ``claim:<local id>``,
``element:<id>``, ``prop:<local id>``, ``inference:<local id>``, ``argument:<id>``, ``party:<proceeding-party id>``.
Unknown, foreign and hidden references all answer the same generic error.

Nothing returned is a finding: an indicator describes connections, a flag is a prompt to look again, and a
suggestion made with ``propose_graph_suggestion`` is a candidate the user reviews (it never approves anything).
"""

from __future__ import annotations

from collections import deque
from typing import Any

from caseorg_legal.arguments.services import visible_uses
from caseorg_legal.arguments.sources import SourceScope
from caseorg_core.cases.models import ClaimIssue, Proceeding, ProceedingParty
from caseorg_core.chronology.models import EventAccount, EventRelation, Precision
from caseorg_core.chronology.services import ChronologyError, View, _same_date, event_or_404, event_payload
from caseorg_core.citations.models import Anchor
from caseorg_core.review import policy

from .models import ElementProposition, FactualProposition, Incident, IncidentEvent, KeyEventReview
from .services import incidents as incident_service
from .services import metrics as metrics_service
from .services import projection as P
from .services import proof as proof_service
from .services import reasoning_flags as rf
from .services.common import AnalysisError
from .services.issue_matrix import issue_matrix

NOT_FOUND = "No such record in this proceeding."
MAX_ITEMS = 25
MAX_QUOTE = 1000
MAX_TEXT = 500
MAX_PATH_DEPTH = 4
MAX_PATHS = 5
MAX_PROOF_DEPTH = 3

SUGGESTION_KINDS = [
    "event", "date_assertion", "event_relation", "proposition", "incident_link", "inference", "common_origin",
    "inconsistency", "key_event", "search_term",
]
CITATION_ROLES = ["supports", "challenges", "describes", "context"]

_REF_DESC = (
    "Opaque reference, e.g. {example}. Unknown, foreign and hidden references all return the same not-found error."
)

TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "get_incident_brief",
        "description": (
            "An incident (a named group of events, not an assumed wrong) in this proceeding: date span, member "
            "events by section (before, during, after, competing, undated), participants, related allegations, "
            "cited passages and relations between events. Only material permitted for this destination."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "incident": {"type": "string", "description": _REF_DESC.format(example="incident:INC-1")},
            },
            "required": ["incident"],
        },
    },
    {
        "name": "get_event_context",
        "description": (
            "One event with its permitted accounts (each source's own wording and date), participants, relations "
            "to other events, linked allegations, incidents, propositions about it and the user's priority review."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "event": {"type": "string", "description": _REF_DESC.format(example="event:12")},
            },
            "required": ["event"],
        },
    },
    {
        "name": "get_issue_matrix",
        "description": (
            "Claim-element matrix for one allegation: elements, linked propositions, supporting / contrary / "
            "context evidence with exact passages, reasoning steps, authority pinpoints and coverage gaps. A gap is "
            "a workflow prompt, never proof that something is false."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "claim": {"type": "string", "description": _REF_DESC.format(example="claim:A1")},
                "element": {"type": "string", "description": "Optional element of that claim, e.g. element:7"},
            },
            "required": ["claim"],
        },
    },
    {
        "name": "find_relationship_paths",
        "description": (
            "Shortest recorded connections between two records on the relationship map (events, incidents, "
            "allegations, elements, propositions, evidence uses, passages, parties). A path is a navigation aid: "
            "its length is not a measure of causation or strength."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "from": {"type": "string", "description": _REF_DESC.format(example="event:12")},
                "to": {"type": "string", "description": _REF_DESC.format(example="claim:A1")},
                "families": {
                    "type": "array",
                    "items": {"type": "string", "enum": list(P.FAMILIES)},
                    "description": "Relation families to walk (default all)",
                },
                "max_depth": {"type": "integer", "minimum": 1, "maximum": MAX_PATH_DEPTH, "default": MAX_PATH_DEPTH},
                "max_paths": {"type": "integer", "minimum": 1, "maximum": MAX_PATHS, "default": 3},
            },
            "required": ["from", "to"],
        },
    },
    {
        "name": "list_key_event_candidates",
        "description": (
            "Events with raw structural indicators (connections, bridging, issue coverage, independent sources, "
            "dispute, gaps) and the user's own priority review, shown separately. Indicators describe connections in "
            "this projection only; they never measure importance, weight or truth."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "claim": {"type": "string", "description": "Optional allegation filter, e.g. claim:A1"},
                "incident": {"type": "string", "description": "Optional incident filter, e.g. incident:INC-1"},
                "sort": {"type": "string", "enum": list(metrics_service.SORTS), "default": "degree"},
                "limit": {"type": "integer", "minimum": 1, "maximum": MAX_ITEMS, "default": 15},
            },
        },
    },
    {
        "name": "get_argument_proof",
        "description": (
            "Reasoning steps for an argument, an allegation or one step: conclusions, grouped premises, cited "
            "passages, challenges and review prompts. A step is someone's reasoning; a prompt is a reason to look "
            "again, not an outcome. Give exactly one of argument, claim or inference."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "argument": {"type": "string", "description": "e.g. argument:5"},
                "claim": {"type": "string", "description": "e.g. claim:A1"},
                "inference": {"type": "string", "description": "e.g. inference:I3"},
            },
        },
    },
    {
        "name": "compare_source_statements",
        "description": (
            "Two permitted passages side by side with their exact text, document, pages and where this proceeding "
            "uses them. Any difference is for the user to assess; this tool decides nothing."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "a": {"type": "string", "description": _REF_DESC.format(example="anchor:52")},
                "b": {"type": "string", "description": _REF_DESC.format(example="anchor:53")},
            },
            "required": ["a", "b"],
        },
    },
    {
        "name": "propose_graph_suggestion",
        "description": (
            "Store ONE candidate for the user's review queue (an event, date, relation, proposition, incident link, "
            "reasoning step, common origin, possible inconsistency, key-event candidate or search term). Cite "
            "passages by opaque reference; the server resolves every reference and takes quotes from the passage "
            "itself. Nothing is created or approved until the user accepts it, and accepting is not a finding."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "kind": {"type": "string", "enum": SUGGESTION_KINDS},
                "payload": {"type": "object", "description": "Kind-specific fields using opaque references"},
                "rationale": {"type": "string", "maxLength": 4000},
                "unresolved_questions": {"type": "array", "items": {"type": "string", "maxLength": 500},
                                         "maxItems": 10},
                "citations": {
                    "type": "array",
                    "maxItems": 20,
                    "items": {
                        "type": "object",
                        "properties": {
                            "ref": {"type": "string", "description": "e.g. anchor:52 or use:8"},
                            "role": {"type": "string", "enum": CITATION_ROLES},
                        },
                        "required": ["ref", "role"],
                    },
                },
                "idempotency_key": {"type": "string", "maxLength": 160},
            },
            "required": ["kind", "payload", "rationale", "citations"],
        },
    },
]


# ------------------------------------------------------------------ helpers


class _NotFound(Exception):
    pass


def _not_found() -> dict:
    return {"error": NOT_FOUND}


def _clip(text: str | None, limit: int = MAX_TEXT) -> str:
    text = text or ""
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _quote(text: str | None) -> dict:
    text = text or ""
    return {"quote": text[:MAX_QUOTE], "quote_truncated": len(text) > MAX_QUOTE}


def _ref_value(value, kind: str, *, numeric: bool):
    """The id (int) or local id (str) inside an opaque reference of ``kind``; raises _NotFound otherwise."""
    if isinstance(value, bool):
        raise _NotFound
    if isinstance(value, int):
        if numeric and 0 < value < 10**18:
            return value
        raise _NotFound
    s = str(value or "").strip()
    if ":" in s:
        prefix, _, s = s.partition(":")
        if prefix.strip() != kind:
            raise _NotFound
        s = s.strip()
    if not s or len(s) > 40:
        raise _NotFound
    if numeric:
        if not s.isdigit() or not 0 < int(s) < 10**18:
            raise _NotFound
        return int(s)
    return s


def _cap(rows: list, limit: int = MAX_ITEMS) -> tuple[list, bool]:
    return rows[:limit], len(rows) > limit


def _pages(start, end) -> str:
    return incident_service.pages_label(start, end)


class _Dest:
    """What one destination may receive: document versions permitted by review.policy, checked now."""

    def __init__(self, user, proceeding: Proceeding, destination: str):
        self.destination = destination
        self.versions = set(_permitted_version_ids(user, proceeding, destination))
        self._anchor_version: dict[int, int | None] = {}

    def prime(self, anchor_ids) -> None:
        missing = {int(a) for a in anchor_ids if a is not None and int(a) not in self._anchor_version}
        if not missing:
            return
        for aid, vid in Anchor.objects.filter(id__in=missing).values_list("id", "version_id"):
            self._anchor_version[aid] = vid
        for aid in missing:
            self._anchor_version.setdefault(aid, None)

    def version_ok(self, version_id) -> bool:
        return version_id is not None and version_id in self.versions

    def anchor_ok(self, anchor_id) -> bool:
        if anchor_id is None:
            return False
        self.prime([anchor_id])
        return self.version_ok(self._anchor_version.get(int(anchor_id)))

    def use_ok(self, use) -> bool:
        return use is not None and self.anchor_ok(use.anchor_id)


def _permitted_version_ids(user, proceeding, destination):
    from caseorg_core.ai.services import scope as ai_scope  # late: ai.services.tools imports this module

    return ai_scope.permitted_version_ids(user, proceeding, destination=destination)


def _processing(version_ids) -> dict[int, str]:
    """Text-processing state per document version (latest extraction run), so the model knows a quote's basis."""
    from caseorg_core.extraction.models import ExtractionRun

    out: dict[int, str] = {}
    for vid, status in (ExtractionRun.objects.filter(version_id__in=set(version_ids))
                        .order_by("version_id", "-generation").values_list("version_id", "status")):
        out.setdefault(vid, status)
    return out


def _anchor_out(anchor: Anchor, processing: dict[int, str] | None = None) -> dict:
    out = {
        "anchor": f"anchor:{anchor.id}",
        "label": anchor.version.evidence_item.label,
        "version": anchor.version.number,
        "pages": _pages(anchor.page_start, anchor.page_end),
        **_quote(anchor.quote or anchor.description),
    }
    if processing is not None:
        out["text_status"] = processing.get(anchor.version_id, "not_processed")
    return out


def _src_out(src: dict | None) -> dict | None:
    """A chronology source payload, without the use's interpretation."""
    if not src or src.get("anchor_id") is None:
        return None
    return {
        "anchor": f"anchor:{src['anchor_id']}",
        "label": src["label"],
        "version": src["version"],
        "pages": _pages(src.get("page_start"), src.get("page_end")),
        **_quote(src.get("quote")),
    }


def _event_ref(e: dict) -> dict:
    return {"ref": f"event:{e['id']}", "description": _clip(e.get("description")), "date_label": e.get("date_label")}


# ------------------------------------------------------------------ destination filters


def _filter_event(payload: dict, dest: _Dest) -> dict:
    """Drop accounts and relations resting on a source the destination may not receive; recompute counts."""
    ids = [a["source"]["anchor_id"] for a in payload["accounts"] if a["source"]]
    ids += [s["anchor_id"] for r in payload["relations"] for s in r["sources"] if s.get("anchor_id") is not None]
    dest.prime(ids)
    accounts = [a for a in payload["accounts"] if a["source"] is None or dest.anchor_ok(a["source"]["anchor_id"])]
    relations = [
        r for r in payload["relations"]
        if all(dest.anchor_ok(s["anchor_id"]) for s in r["sources"] if s.get("anchor_id") is not None)
    ]
    competing = [a for a in accounts if a["relation"] == EventAccount.Relation.COMPETING]
    differing = [a for a in accounts if a["differs_from_event"]]
    return {
        **payload,
        "accounts": accounts,
        "account_count": len(accounts),
        "relations": relations,
        "disputed": bool(competing or differing),
        "competing_count": len(competing),
        "later_account_count": sum(1 for a in accounts if a["relation"] == EventAccount.Relation.LATER_ACCOUNT),
    }


def _restrict_projection(proj: P.Projection, dest: _Dest) -> P.Projection:
    """Remove passages, uses and every edge resting on a source the destination may not receive; rebuild adjacency."""
    ids = []
    for n in proj.nodes.values():
        if n.kind == "anchor":
            ids.append(n.obj.id)
        elif n.kind == "use":
            ids.append(n.obj.anchor_id)
    rel_sources: dict[str, list[int | None]] = {}
    for e in proj.edges.values():
        if e.id.startswith("rel:"):
            srcs = [rs.evidence_use.anchor_id if rs.evidence_use_id else rs.anchor_id for rs in e.obj.sources.all()]
            rel_sources[e.id] = srcs
            ids += srcs
    dest.prime([i for i in ids if i is not None])
    for nid in [nid for nid, n in proj.nodes.items()
                if (n.kind == "anchor" and not dest.anchor_ok(n.obj.id))
                or (n.kind == "use" and not dest.anchor_ok(n.obj.anchor_id))]:
        del proj.nodes[nid]
    kept = {}
    for eid, e in proj.edges.items():
        if e.source not in proj.nodes or e.target not in proj.nodes:
            continue
        if eid in rel_sources and not all(a is not None and dest.anchor_ok(a) for a in rel_sources[eid]):
            continue
        kept[eid] = e
    proj.edges = kept
    proj.adj = {}
    for e in kept.values():
        proj.adj.setdefault(e.source, []).append((e.id, e.target, False))
        proj.adj.setdefault(e.target, []).append((e.id, e.source, True))
    for lst in proj.adj.values():
        lst.sort(key=lambda t: (P.natural_key(t[0]), P.natural_key(t[1])))
    return proj


def _restricted_reasoning(proceeding: Proceeding, dest: _Dest) -> rf.Reasoning:
    """``reasoning_flags.load`` narrowed to the destination; loops and prompts recomputed on what remains."""
    r = rf.load(proceeding)

    def src_anchor(rs):
        return rs.evidence_use.anchor_id if rs.evidence_use_id else rs.anchor_id

    ids = [u.anchor_id for u in r.uses.values()]
    for s in r.steps.values():
        ids += [p.evidence_use.anchor_id for _g, p in r.premises(s) if p.evidence_use_id]
        ids += [src_anchor(rs) for rs in s.sources.all()]
    for c in r.challenges.values():
        ids += [src_anchor(rs) for rs in c.sources.all()]
        if c.by_use_id:
            ids.append(c.by_use.anchor_id)
    dest.prime([i for i in ids if i is not None])

    def src_ok(rs) -> bool:
        return dest.anchor_ok(src_anchor(rs))

    shown = {
        sid for sid, s in r.steps.items()
        if all(dest.use_ok(p.evidence_use) for _g, p in r.premises(s) if p.evidence_use_id)
        and all(src_ok(rs) for rs in s.sources.all())
    }
    changed = True
    while changed:
        changed = False
        for sid in list(shown):
            if any(p.inference_id and p.inference_id not in shown for _g, p in r.premises(r.steps[sid])):
                shown.discard(sid)
                changed = True
    r.steps = {sid: s for sid, s in r.steps.items() if sid in shown}
    r.uses = {uid: u for uid, u in r.uses.items() if dest.use_ok(u)}
    r.challenges = {
        cid: c for cid, c in r.challenges.items()
        if c.target_id in shown
        and (not c.by_use_id or dest.use_ok(c.by_use))
        and (not c.by_inference_id or c.by_inference_id in shown)
        and all(src_ok(rs) for rs in c.sources.all())
    }
    r.flags, r.cycles, r.in_cycle = {}, [], set()
    rf._cycles(r)
    rf._flags(r)
    return r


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


def _relation_out(r: dict) -> dict:
    return {
        "id": r["id"],
        "kind": r["kind"],
        "kind_label": r["kind_label"],
        "from": f"event:{r['from_event']['id']}",
        "to": f"event:{r['to_event']['id']}",
        "review_status": r["review_status"],
        "dispute_state": r["dispute_state"],
        "proponent": r.get("proponent"),
        "explanation": _clip(r.get("explanation")),
        "sources": [
            {"anchor": f"anchor:{s['anchor_id']}", "label": s.get("label"),
             "pages": _pages(s.get("page_start"), s.get("page_end")), "direction": s.get("direction")}
            for s in r.get("sources", []) if s.get("anchor_id") is not None
        ],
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


# ------------------------------------------------------------------ get_issue_matrix


def _use_out(u: dict) -> dict:
    return {
        "ref": f"use:{u['id']}", "direction": u["direction"], "target": u["target"], "review_status": u["review_status"],
        "anchor": f"anchor:{u['anchor_id']}", "label": u["label"], "version": u["version"],
        "pages": _pages(u["page_start"], u["page_end"]), **_quote(u["quote"]),
        "explanation": _clip(u["explanation"]),
    }


def _evidence(groups: dict, dest: _Dest, state: dict) -> tuple[dict, dict, list[dict]]:
    """Filtered evidence (capped per direction), recomputed counts, and the full filtered rows."""
    kept = {d: [u for u in groups.get(d, []) if dest.anchor_ok(u["anchor_id"])] for d in ("supports", "contradicts", "context")}
    out = {}
    for d, rows in kept.items():
        if len(rows) > MAX_ITEMS:
            state["truncated"] = True
        out[d] = [_use_out(u) for u in rows[:MAX_ITEMS]]
    return out, {d: len(rows) for d, rows in kept.items()}, [u for rows in kept.values() for u in rows]


def _evidence_gaps(kept: dict, rows: list[dict]) -> list[dict]:
    gaps = []
    if not kept["supports"]:
        gaps.append({"code": "no_support",
                     "message": "No supporting source recorded (a coverage gap, not proof it is false)"})
    if any(u["review_status"] == "draft" for u in rows):
        gaps.append({"code": "unreviewed_link", "message": "Some linked passages are still drafts"})
    return gaps


def _prop_out(link: dict, dest: _Dest, state: dict) -> dict:
    p = link["proposition"]
    evidence, counts, rows = _evidence(p["evidence"], dest, state)
    gaps = _evidence_gaps(counts, rows)
    if p["dispute_state"] == FactualProposition.DisputeState.DISPUTED and not counts["contradicts"]:
        gaps.append({"code": "disputed_no_contrary",
                     "message": "Disputed, but no contrary source linked: what does the other side rely on?"})
    gaps += [g for g in p["gaps"] if g["code"] in ("no_position", "unreviewed")]
    return {
        "ref": f"prop:{p['local_id']}", "text": _clip(p["text"]), "role": link["role"],
        "link_review_status": link["review_status"], "review_status": p["review_status"],
        "dispute_state": p["dispute_state"],
        "event": f"event:{p['event']['id']}" if p.get("event") else None,
        "positions": [{"party": (pos.get("party") or {}).get("name"), "stance": pos["stance"],
                       "summary": _clip(pos.get("summary"), 400)} for pos in p["positions"][:MAX_ITEMS]],
        "evidence": evidence, "counts": counts, "gaps": gaps,
    }


def _pins_out(pins: list[dict]) -> list[dict]:
    out = []
    for pin in pins[:MAX_ITEMS]:
        pp, auth = pin.get("pinpoint") or {}, pin.get("authority") or {}
        out.append({"role": pin.get("role"), "citation": auth.get("citation") or auth.get("style_of_cause"),
                    "pinpoint": pp.get("label"), "proposition": _clip(pp.get("proposition"), 400)})
    return out


def _steps_on(r: rf.Reasoning, *, element_id=None, claim_id=None) -> list[dict]:
    out = []
    for s in r.steps.values():
        if (element_id and s.conclusion_element_id == element_id) or (
                claim_id and not s.conclusion_element_id and s.conclusion_claim_id == claim_id):
            out.append({"ref": f"inference:{s.local_id}", "reasoning": _clip(s.reasoning, 300),
                        "review_status": s.review_status,
                        "flags": [{"code": f["code"], "text": f["text"]} for f in r.flags.get(s.id, [])]})
    return out[:MAX_ITEMS]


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
        return f"party:{pp.party_id}"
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


def _clamp(val, lo: int, hi: int, default: int) -> int:
    try:
        n = int(val)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, n))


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
        differing = sum(1 for a in accs if not _same_date(a, e))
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


# ------------------------------------------------------------------ compare_source_statements


def _compare(args: dict, *, user, proceeding: Proceeding, dest: _Dest) -> dict:
    ids = [_ref_value(args.get(k), "anchor", numeric=True) for k in ("a", "b")]
    sc = SourceScope(proceeding)
    found = {a.id: a for a in Anchor.objects.select_related("version__evidence_item").filter(id__in=ids)}
    anchors = []
    for aid in ids:
        a = found.get(aid)
        if a is None or not sc.anchor_visible(a) or not dest.version_ok(a.version_id):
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


# ------------------------------------------------------------------ propose_graph_suggestion


def _propose(args: dict, *, user, proceeding: Proceeding, destination: str, run_id: str = "", provider_name: str = "",
             model_id: str = "") -> dict:
    try:
        from .services import suggestions as suggestion_service
    except ImportError:
        return {"error": "Suggestions are not available yet."}
    candidate = {k: args[k] for k in ("kind", "payload", "rationale", "unresolved_questions", "citations",
                                      "idempotency_key") if k in args}
    try:
        suggestion, created = suggestion_service.propose(
            proceeding, user, candidate, origin="ai", provider_name=provider_name, model_id=model_id, run_id=run_id,
            destination=destination,
        )
    except AnalysisError as exc:
        return {"error": str(exc), "code": exc.code}
    return {
        "created": created,
        "suggestion": {"local_id": suggestion.local_id, "status": suggestion.status,
                       "citations_ok": suggestion.citations_ok, "problems": list(suggestion.problems or [])},
        "note": "Stored as a candidate for the user's review. Nothing is created until the user accepts it.",
    }


# ------------------------------------------------------------------ dispatch


def _read_tool(fn):
    def handler(args: dict, *, user, proceeding: Proceeding, destination: str, run_id: str = "",
                provider_name: str = "", model_id: str = "") -> dict[str, Any]:
        if destination not in policy.DESTINATIONS:
            return {"error": "Unknown destination."}
        if not isinstance(args, dict):
            return {"error": "Arguments must be an object."}
        try:
            return fn(args, user=user, proceeding=proceeding, dest=_Dest(user, proceeding, destination))
        except _NotFound:
            return _not_found()

    handler.__name__ = fn.__name__
    return handler


def _propose_tool(args: dict, *, user, proceeding: Proceeding, destination: str, run_id: str = "",
                  provider_name: str = "", model_id: str = "") -> dict[str, Any]:
    if destination not in policy.DESTINATIONS:
        return {"error": "Unknown destination."}
    if not isinstance(args, dict):
        return {"error": "Arguments must be an object."}
    return _propose(args, user=user, proceeding=proceeding, destination=destination, run_id=run_id,
                    provider_name=provider_name, model_id=model_id)


DISPATCHERS: dict[str, Any] = {
    "get_incident_brief": _read_tool(_incident_brief),
    "get_event_context": _read_tool(_event_context),
    "get_issue_matrix": _read_tool(_issue_matrix),
    "find_relationship_paths": _read_tool(_paths),
    "list_key_event_candidates": _read_tool(_key_events),
    "get_argument_proof": _read_tool(_proof),
    "compare_source_statements": _read_tool(_compare),
    "propose_graph_suggestion": _propose_tool,
}

TOOL_NAMES = [t["name"] for t in TOOL_DEFINITIONS]
