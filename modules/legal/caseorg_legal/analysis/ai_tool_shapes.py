"""What the analysis tools may return: the reader's destination check and short, permitted rows."""

from __future__ import annotations

from caseorg_core.cases.models import Proceeding
from caseorg_core.chronology import date_compare
from caseorg_core.chronology.models import EventAccount
from caseorg_core.citations.models import Anchor

from .models import FactualProposition
from .services import incidents as incident_service
from .services import projection as P
from .services import reasoning_flags as rf
from .ai_tool_definitions import MAX_ITEMS, MAX_QUOTE, MAX_TEXT, NOT_FOUND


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
        self.proceeding = proceeding
        self.versions = set(_permitted_version_ids(user, proceeding, destination))
        self._anchor_version: dict[int, int | None] = {}

    def prime(self, anchor_ids) -> None:
        missing = {int(a) for a in anchor_ids if a is not None and int(a) not in self._anchor_version}
        if not missing:
            return
        from caseorg_core.ai.services.scope import anchor_withheld

        for anchor in Anchor.objects.filter(id__in=missing).select_related("version"):
            if self.version_ok(anchor.version_id) and not anchor_withheld(anchor, self.proceeding, self.destination):
                self._anchor_version[anchor.pk] = anchor.version_id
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
    return {
        **payload,
        "accounts": accounts,
        "account_count": len(accounts),
        "relations": relations,
        "disputed": bool(competing or date_compare.conflicting(payload, accounts)),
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


def _clamp(val, lo: int, hi: int, default: int) -> int:
    try:
        n = int(val)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, n))
