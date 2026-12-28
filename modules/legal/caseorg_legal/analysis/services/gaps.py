"""Analysis gaps: workflow prompts derived at read time, never adverse conclusions.

``derive(proceeding)`` lists what is not recorded yet for one proceeding, from rows it may see only
(``reasoning_flags.load`` for shown steps, challenges and visible evidence uses; documents.scope for items and
anchors). A gap says "no supporting source recorded", never "false", "fails" or "unproved".

Gap keys are stable and identify one gap (a Task records at most one per key, ``Task.gap_key``):

====================================  ==============================================================================
``prop:<id>:unsupported_premise``     proposition in a joint/alternative (non-context) premise group of a shown step,
                                      with no visible supporting evidence use
``premise:<id>:contested_premise``    InferencePremise targeted by a shown, not rejected, contrary-premise or
                                      credibility challenge
``element:<id>:unsupported_element``  element (not rejected) with no non-rejected supports/necessary proposition link
``element:<id>:missing_authority``    element (not rejected) with no element-level authority pinpoint here
``pin:<id>:unverified_authority``     AuthorityPinpoint (id of the pinpoint, not of the use) used in this proceeding
                                      whose ``verified_on`` is empty
``event:<id>:unknown_date``           event linked to this proceeding with precision "unknown"
``item:<id>:unprocessed_document``    visible evidence item whose current visible version has no READY extraction
``origin:<candidate key>:provenance`` possible common origin (``origins.candidates``) that needs review
                                      (``counted_once`` false) and no reviewed/independent group covers yet
``anchor:<id>:missing_binder``        passage cited by a visible use with no binder placement (only when the
                                      proceeding has binders)
====================================  ==============================================================================

Rows are ordered by type (the order above), then by target, and bounded (``MAX_GAPS``).
"""

from __future__ import annotations

import re
from collections import defaultdict
from urllib.parse import quote

from caseorg_core.cases.models import ClaimIssue, Proceeding
from caseorg_core.tasks.models import Task

from ..models import ElementProposition, InferenceChallenge, LegalElement, PremiseGroup, ReviewStatus
from .common import text_place
from .reasoning_flags import KIND_LABEL, challenger_name, load, premise_label

MAX_GAPS = 500

TYPE_ORDER = (
    "unsupported_premise", "contested_premise", "unsupported_element", "missing_authority", "unverified_authority",
    "unknown_date", "unprocessed_document", "provenance", "missing_binder",
)
TYPE_LABEL = dict(Task.GapType.choices)
CONTESTING = (InferenceChallenge.Kind.CONTRARY_PREMISE, InferenceChallenge.Kind.CREDIBILITY)
GROUP_KIND = {PremiseGroup.Kind.JOINT: "jointly required premise", PremiseGroup.Kind.ALTERNATIVE: "alternative premise"}

_NUM = re.compile(r"(\d+)")


def natural(value: str) -> tuple:
    return tuple(int(p) if p.isdigit() else p for p in _NUM.split(value or ""))


def _clip(text: str, limit: int = 80) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _pages(anchor) -> str:
    if not anchor.page_start:
        return ""
    if place := text_place(anchor):
        return place
    if anchor.page_end and anchor.page_end != anchor.page_start:
        return f"pp. {anchor.page_start}–{anchor.page_end}"
    return f"p. {anchor.page_start}"


def reader_href(code: str, anchor) -> str:
    label = quote(anchor.version.evidence_item.label, safe="")
    href = f"/c/{code}/read/{label}?v={anchor.version.number}"
    if anchor.page_start:
        href += f"&page={anchor.page_start}"
    return href + f"&anchor={anchor.id}"


def _row(gtype: str, key: str, message: str, target: dict, claims, *, title: str, sort: tuple) -> dict:
    claims = sorted(set(claims), key=natural)
    return {
        "key": key,
        "type": gtype,
        "type_label": TYPE_LABEL.get(gtype, gtype),
        "message": message,
        "target": target,
        "claim": claims[0] if claims else None,
        # internal, removed by public_row()
        "_claims": claims,
        "_title": title,
        "_sort": (TYPE_ORDER.index(gtype), *sort),
    }


def public_row(row: dict, task: dict | None = None) -> dict:
    out = {k: v for k, v in row.items() if not k.startswith("_")}
    out["task"] = task
    return out


def task_title(row: dict) -> str:
    return row["_title"]


def claims_of(row: dict) -> list[str]:
    return row["_claims"]


# ------------------------------------------------------------------ derivation


class _Ctx:
    def __init__(self, proceeding: Proceeding, reasoning=None):
        self.p = proceeding
        self.code = proceeding.code
        self.r = reasoning if reasoning is not None else load(proceeding)
        self.uses = list(self.r.uses.values())
        claims = ClaimIssue.objects.filter(proceeding=proceeding).only("id", "local_id")
        self.claim_local = {c.id: c.local_id for c in claims}
        # proposition id -> claim local ids it is linked to (element or claim level) in this proceeding
        self.prop_claims: dict[int, set[str]] = defaultdict(set)
        for ep in ElementProposition.objects.filter(claim__proceeding=proceeding, proposition__proceeding=proceeding):
            self.prop_claims[ep.proposition_id].add(self.claim_local[ep.claim_id])

    def use_claims(self, use) -> set[str]:
        out = set()
        if use.claim_id and use.claim_id in self.claim_local:
            out.add(self.claim_local[use.claim_id])
        if use.proposition_id:
            out |= self.prop_claims.get(use.proposition_id, set())
        return out

    def step_claims(self, step) -> set[str]:
        out = set()
        if step.argument_id and step.argument.claim_id in self.claim_local:
            out.add(self.claim_local[step.argument.claim_id])
        if step.conclusion_element_id:
            out.add(step.conclusion_element.claim.local_id)
        if step.conclusion_claim_id:
            out.add(step.conclusion_claim.local_id)
        if step.conclusion_proposition_id:
            out |= self.prop_claims.get(step.conclusion_proposition_id, set())
        return out


def _premise_gaps(c: _Ctx) -> list[dict]:
    supported = {u.proposition_id for u in c.uses if u.proposition_id and u.direction == "supports"}
    by_prop: dict[int, dict] = {}
    for step in sorted(c.r.steps.values(), key=lambda s: natural(s.local_id)):
        for g in step.groups.all():
            if g.kind == PremiseGroup.Kind.CONTEXT:
                continue
            for p in g.premises.all():
                if not p.proposition_id or p.proposition_id in supported:
                    continue
                entry = by_prop.setdefault(p.proposition_id, {"prop": p.proposition, "roles": [], "claims": set()})
                entry["roles"].append((GROUP_KIND.get(g.kind, "premise"), step.local_id))
                entry["claims"] |= c.step_claims(step) | c.prop_claims.get(p.proposition_id, set())
    out = []
    for pid, e in by_prop.items():
        prop = e["prop"]
        kind, first = e["roles"][0]
        steps = ", ".join(dict.fromkeys(s for _, s in e["roles"]))
        out.append(_row(
            "unsupported_premise", f"prop:{pid}:unsupported_premise",
            f"No supporting source recorded for {prop.local_id} ({kind} of {steps}) — a coverage gap, "
            "not proof it is false.",
            {"kind": "prop", "id": pid, "local_id": prop.local_id, "label": _clip(f"{prop.local_id} {prop.text}"),
             "href": f"/c/{c.code}/analysis/matrix?proposition={quote(prop.local_id, safe='')}"},
            e["claims"],
            title=f"Find a supporting source for {prop.local_id} ({kind} of {first})",
            sort=(natural(prop.local_id), pid),
        ))
    return out


def _premise_target(c: _Ctx, p, step) -> dict:
    if p.proposition_id:
        prop = p.proposition
        return {"kind": "prop", "id": prop.id, "local_id": prop.local_id, "label": _clip(f"{prop.local_id} {prop.text}"),
                "href": f"/c/{c.code}/analysis/proof?inference={quote(step.local_id, safe='')}"}
    if p.inference_id:
        s = p.inference
        return {"kind": "inference", "id": s.id, "local_id": s.local_id, "label": _clip(f"{s.local_id} {s.reasoning}"),
                "href": f"/c/{c.code}/analysis/proof?inference={quote(step.local_id, safe='')}"}
    use = p.evidence_use
    return {"kind": "use", "id": use.id, "label": premise_label(p), "href": reader_href(c.code, use.anchor)}


def _contested_gaps(c: _Ctx) -> list[dict]:
    by_premise: dict[int, list] = defaultdict(list)
    for ch in c.r.challenges.values():
        if ch.target_premise_id and ch.kind in CONTESTING and ch.review_status != ReviewStatus.REJECTED:
            by_premise[ch.target_premise_id].append(ch)
    out = []
    for step in c.r.steps.values():
        for g in step.groups.all():
            for p in g.premises.all():
                chs = sorted(by_premise.get(p.id, []), key=lambda x: x.id)
                if not chs:
                    continue
                label = premise_label(p)
                by = "; ".join(dict.fromkeys(
                    f"{KIND_LABEL.get(ch.kind, ch.kind)}" + (f" by {n}" if (n := challenger_name(ch)) != "a challenge" else "")
                    for ch in chs
                ))
                claims = c.step_claims(step)
                if p.proposition_id:
                    claims |= c.prop_claims.get(p.proposition_id, set())
                out.append(_row(
                    "contested_premise", f"premise:{p.id}:contested_premise",
                    f"{label} (premise of {step.local_id}, group {g.label}) is challenged ({by}). Review the premise "
                    "and what it rests on — a challenge is a prompt, not a finding.",
                    _premise_target(c, p, step), claims,
                    title=f"Review the challenged premise {label} of {step.local_id}",
                    sort=(natural(step.local_id), p.id),
                ))
    return out


def _element_gaps(c: _Ctx) -> list[dict]:
    from caseorg_legal.authorities.models import PinpointUse

    elements = list(
        LegalElement.objects.filter(claim__proceeding=c.p).exclude(review_status=ReviewStatus.REJECTED)
        .select_related("claim").order_by("claim_id", "order", "id")
    )
    established = set(
        ElementProposition.objects.filter(
            claim__proceeding=c.p, proposition__proceeding=c.p, element__isnull=False,
            role__in=(ElementProposition.Role.SUPPORTS, ElementProposition.Role.NECESSARY),
        ).exclude(review_status=ReviewStatus.REJECTED).values_list("element_id", flat=True)
    )
    governed = set(
        PinpointUse.objects.filter(proceeding=c.p, element__isnull=False, argument__isnull=True, inference__isnull=True)
        .values_list("element_id", flat=True)
    )
    out = []
    for e in elements:
        claim = e.claim.local_id
        target = {"kind": "element", "id": e.id, "label": _clip(f"{claim}: {e.label}"),
                  "href": f"/c/{c.code}/analysis/matrix?claim={quote(claim, safe='')}&element={e.id}"}
        sort = (natural(claim), e.order, e.id)
        if e.id not in established:
            out.append(_row(
                "unsupported_element", f"element:{e.id}:unsupported_element",
                f"No proposition recorded that establishes '{_clip(e.label, 60)}' ({claim}) — a coverage gap, "
                "not a finding about the element.",
                target, [claim], title=f"Record a proposition for element '{_clip(e.label, 60)}' of {claim}", sort=sort,
            ))
        if e.id not in governed:
            out.append(_row(
                "missing_authority", f"element:{e.id}:missing_authority",
                f"No authority pinpoint recorded for '{_clip(e.label, 60)}' ({claim}).",
                {**target}, [claim], title=f"Add an authority pinpoint for element '{_clip(e.label, 60)}' of {claim}",
                sort=sort,
            ))
    return out


def _pin_gaps(c: _Ctx) -> list[dict]:
    from caseorg_legal.authorities.models import PinpointUse

    by_pin: dict[int, dict] = {}
    for pu in PinpointUse.objects.filter(proceeding=c.p, pinpoint__verified_on__isnull=True).select_related(
        "pinpoint__authority", "claim", "element__claim"
    ).order_by("id"):
        entry = by_pin.setdefault(pu.pinpoint_id, {"pin": pu.pinpoint, "claims": set()})
        if pu.claim_id and pu.claim_id in c.claim_local:
            entry["claims"].add(c.claim_local[pu.claim_id])
        if pu.element_id and pu.element.claim_id in c.claim_local:
            entry["claims"].add(c.claim_local[pu.element.claim_id])
    out = []
    for pid, e in by_pin.items():
        pin = e["pin"]
        name = _clip(f"{pin.authority.style_of_cause} {pin.label}")
        out.append(_row(
            "unverified_authority", f"pin:{pid}:unverified_authority",
            f"Pinpoint {name} has not been checked against the text yet.",
            {"kind": "pin", "id": pid, "label": name, "href": f"/c/{c.code}/authorities?id={pin.authority_id}"},
            e["claims"], title=f"Check the pinpoint {name} against the text", sort=(pid,),
        ))
    return out


def _date_gaps(c: _Ctx) -> list[dict]:
    from caseorg_core.chronology.models import ClaimEvent, Event, Precision

    events = list(Event.objects.filter(links__proceeding=c.p, precision=Precision.UNKNOWN).distinct().order_by("id"))
    claims: dict[int, set[str]] = defaultdict(set)
    for ce in ClaimEvent.objects.filter(event_id__in=[e.id for e in events], claim__proceeding=c.p):
        claims[ce.event_id].add(c.claim_local[ce.claim_id])
    out = []
    for e in events:
        desc = _clip(e.description, 80)
        out.append(_row(
            "unknown_date", f"event:{e.id}:unknown_date",
            f"No date recorded for '{desc}' — add a date or range if a source gives one.",
            {"kind": "event", "id": e.id, "label": desc, "href": f"/c/{c.code}/analysis/timeline?event={e.id}"},
            claims[e.id], title=f"Find a date for event #{e.id}", sort=(e.id,),
        ))
    return out


def _document_gaps(c: _Ctx) -> list[dict]:
    from .coverage import unprocessed_items

    claims: dict[int, set[str]] = defaultdict(set)
    for u in c.uses:
        claims[u.evidence_item_id] |= c.use_claims(u)
    out = []
    for item in unprocessed_items(c.p):
        out.append(_row(
            "unprocessed_document", f"item:{item.id}:unprocessed_document",
            f"{item.label} is not processed yet, so its text is not searchable or counted.",
            {"kind": "item", "id": item.id, "local_id": item.label, "label": _clip(f"{item.label} {item.title}"),
             "href": f"/c/{c.code}/read/{quote(item.label, safe='')}"},
            claims[item.id], title=f"Process {item.label} (text not available yet)", sort=(natural(item.label), item.id),
        ))
    return out


def _origin_gaps(c: _Ctx) -> list[dict]:
    try:
        from . import origins
        candidates = origins.candidates(c.p)
    except (ImportError, AttributeError):
        return []
    from ..models import SourceOriginGroup

    settled = set(
        SourceOriginGroup.objects.filter(proceeding=c.p).exclude(
            review_status=SourceOriginGroup.ReviewStatus.PROPOSED
        ).values_list("local_id", flat=True)
    )
    item_claims: dict[int, set[str]] = defaultdict(set)
    for u in c.uses:
        item_claims[u.evidence_item_id] |= c.use_claims(u)
    out = []
    for cand in candidates:
        if cand.get("counted_once") or (cand.get("group") and cand["group"] in settled):
            continue
        items = [i for i in cand.get("items") or [] if c.r.sc.item_visible(i.get("id"))]
        if len(items) < 2:
            continue  # callers pass visible rows only; never surface a candidate resting on a hidden item
        labels = ", ".join(i["label"] for i in items)
        first = items[0]
        claims = set().union(*(item_claims[i["id"]] for i in items))
        out.append(_row(
            "provenance", f"origin:{cand['key']}:provenance",
            f"{labels} may share one origin ({cand.get('message') or cand.get('reason')}). Review whether they are "
            "one source or independent; until then each is counted separately.",
            {"kind": "origin", "id": first["id"], "local_id": cand.get("group"), "label": labels,
             "href": f"/c/{c.code}/read/{quote(first['label'], safe='')}"},
            claims, title=f"Review the possible common origin of {labels}", sort=(cand["key"],),
        ))
    return out


def _binder_gaps(c: _Ctx) -> list[dict]:
    from .issue_matrix import _Paper

    paper = _Paper(c.p)
    if not paper.has_binders:
        return []
    by_anchor: dict[int, dict] = {}
    for u in c.uses:
        entry = by_anchor.setdefault(u.anchor_id, {"anchor": u.anchor, "claims": set()})
        entry["claims"] |= c.use_claims(u)
    out = []
    for aid, e in sorted(by_anchor.items()):
        a = e["anchor"]
        if paper(a.version, a.page_start):
            continue
        name = " ".join(x for x in (a.version.evidence_item.label, _pages(a)) if x)
        out.append(_row(
            "missing_binder", f"anchor:{aid}:missing_binder",
            f"{name} is cited but has no binder placement in this proceeding.",
            {"kind": "anchor", "id": aid, "label": name, "href": reader_href(c.code, a)},
            e["claims"], title=f"Place {name} in a binder", sort=(aid,),
        ))
    return out


DERIVERS = (_premise_gaps, _contested_gaps, _element_gaps, _pin_gaps, _date_gaps, _document_gaps, _origin_gaps,
            _binder_gaps)


def derive_all(proceeding: Proceeding, *, claim: str | None = None, reasoning=None) -> list[dict]:
    """Every current gap of this proceeding (internal rows; use ``public_row`` for the API), sorted."""
    c = _Ctx(proceeding, reasoning)
    rows = [row for fn in DERIVERS for row in fn(c)]
    if claim:
        rows = [r for r in rows if claim in r["_claims"]]
    rows.sort(key=lambda r: r["_sort"])
    return rows


def derive(proceeding: Proceeding, *, claim: str | None = None, limit: int = MAX_GAPS) -> list[dict]:
    """Current gaps, bounded and in a deterministic order, as public rows without task (``task`` None)."""
    return [public_row(r) for r in derive_all(proceeding, claim=claim)[:limit]]


def find(proceeding: Proceeding, key: str) -> dict | None:
    """Re-derive one gap by key (None when it is not a current gap visible here)."""
    if not key or not isinstance(key, str):
        return None
    return next((r for r in derive_all(proceeding) if r["key"] == key), None)
