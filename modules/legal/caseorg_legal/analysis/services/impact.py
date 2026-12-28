"""Review impact: which shown reasoning relies on one proposition, evidence use or step.

A read-only listing. Starting from the target, it lists the shown reasoning steps that name it as a
premise (with the premise group's kind), then, transitively, the steps that rely on those steps
("relies on I1"; depth at most 6, loops listed once), their conclusions and arguments, and the shown
challenges aimed at the target where it is a premise. Everything comes from
``reasoning_flags.load(proceeding)``, so a hidden step, challenge or source never appears and never
changes a flag. Nothing is changed, decided or deleted.
"""

from __future__ import annotations

from caseorg_core.cases.models import Proceeding

from ..models import PremiseGroup
from . import reasoning_flags
from .propositions import visible_propositions
from .common import AnalysisError

MAX_DEPTH = 6
NOTE = "A listing only: nothing is changed, decided or deleted."
NOT_FOUND = "No such record in this proceeding."

KIND_TEXT = {
    PremiseGroup.Kind.JOINT: "jointly required premise (group {label})",
    PremiseGroup.Kind.ALTERNATIVE: "any one of (group {label})",
    PremiseGroup.Kind.CONTEXT: "context (group {label})",
}


def _clip(text: str, limit: int = 300) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _names(p, kind: str, target_id: int) -> bool:
    if kind == "prop":
        return p.proposition_id == target_id
    if kind == "use":
        return p.evidence_use_id == target_id
    return p.inference_id == target_id


def _argument(step) -> dict | None:
    a = step.argument if step.argument_id else None
    return {"id": a.id, "title": a.title, "side": a.side} if a is not None else None


def impact(proceeding: Proceeding, kind: str, value) -> dict:
    """``ImpactResponse`` for ``prop`` (local id), ``use`` (id) or ``inference`` (local id)."""
    r = reasoning_flags.load(proceeding)
    if kind == "prop":
        prop = visible_propositions(proceeding).filter(local_id=str(value)).first()
        if prop is None:
            raise AnalysisError(NOT_FOUND, 404, "not_found")
        target = {"kind": "prop", "id": prop.id, "label": prop.local_id}
    elif kind == "use":
        try:
            use = r.uses.get(int(value))
        except (TypeError, ValueError):
            use = None
        if use is None:
            raise AnalysisError(NOT_FOUND, 404, "not_found")
        target = {"kind": "use", "id": use.id, "label": reasoning_flags.anchor_label(use.anchor)}
    elif kind == "inference":
        step = next((s for s in r.steps.values() if s.local_id == str(value)), None)
        if step is None:
            raise AnalysisError(NOT_FOUND, 404, "not_found")
        target = {"kind": "inference", "id": step.id, "label": step.local_id}
    else:
        raise AnalysisError("Choose one of prop, use or inference.", 400, "invalid")

    code = proceeding.code
    rows: dict[int, dict] = {}
    order: list[int] = []
    target_premises = []  # premise ids naming the target in shown steps

    frontier = []
    for sid in sorted(r.steps, key=lambda i: (r.steps[i].local_id, i)):
        s = r.steps[sid]
        if kind == "inference" and sid == target["id"]:
            continue
        hits = [(g, p) for g, p in r.premises(s) if _names(p, kind, target["id"])]
        if hits:
            target_premises += [p.id for _, p in hits]
            if kind == "inference":
                rel = f"relies on {target['label']}"
                if all(g.kind == PremiseGroup.Kind.CONTEXT for g, _ in hits):
                    rel += " (context only)"
            else:
                rel = "; ".join(dict.fromkeys(KIND_TEXT[g.kind].format(label=g.label) for g, _ in hits))
            rows[sid] = {"relation": rel, "depth": 1}
            order.append(sid)
            frontier.append(sid)

    depth = 1
    while frontier and depth < MAX_DEPTH:
        depth += 1
        nxt = []
        for base in frontier:
            for s, g, _p in sorted(r.dependents(base), key=lambda t: (t[0].local_id, t[0].id)):
                if s.id in rows or (kind == "inference" and s.id == target["id"]):
                    continue
                rel = f"relies on {r.steps[base].local_id}"
                if g.kind == PremiseGroup.Kind.CONTEXT:
                    rel += " (context only)"
                rows[s.id] = {"relation": rel, "depth": depth}
                order.append(s.id)
                nxt.append(s.id)
        frontier = nxt

    steps, arguments, conclusions = [], {}, {}
    for sid in order:
        s = r.steps[sid]
        ckind, cid, clabel = reasoning_flags.conclusion_of(s)
        arg = _argument(s)
        if arg is not None:
            arguments.setdefault(arg["id"], arg)
        conclusions.setdefault((ckind, cid), {"kind": ckind, "id": cid, "label": clabel})
        steps.append({
            "local_id": s.local_id,
            "reasoning": _clip(s.reasoning),
            "relation": rows[sid]["relation"],
            "depth": rows[sid]["depth"],
            "conclusion": {"kind": ckind, "label": clabel},
            "argument": arg,
            "review_status": s.review_status,
            "flags": r.flags.get(sid, []),
            "href": f"/c/{code}/analysis/proof?inference={s.local_id}",
        })

    premise_ids = set(target_premises)
    challenges = []
    for c in sorted(r.challenges.values(), key=lambda c: c.id):
        aimed = c.target_premise_id in premise_ids if c.target_premise_id else (
            kind == "inference" and c.target_id == target["id"])
        if not aimed:
            continue
        step = r.steps[c.target_id]
        if c.target_premise_id:
            tp = c.target_premise
            where = f"{reasoning_flags.premise_label(tp)} in {step.local_id} (group {tp.group.label})"
        else:
            where = step.local_id
        challenges.append({
            "id": c.id,
            "kind_label": reasoning_flags.KIND_LABEL.get(c.kind, c.kind),
            "target": where,
            "reasoning": _clip(c.reasoning),
        })

    return {
        "target": target,
        "steps": steps,
        "arguments": list(arguments.values()),
        "conclusions": list(conclusions.values()),
        "challenges": challenges,
        "note": NOTE,
    }
