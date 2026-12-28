"""Legal records behind core's search operators (contract: caseorg_core.search.record_filters).

Every key is checked the way the matching search provider checks it: ``visible_step_ids`` for reasoning steps,
rejected propositions excluded, ``v.events`` and ``v.sc.items`` for core's own records. Hidden records are neither
listed nor counted.
"""

from __future__ import annotations

from django.db.models import Q

from caseorg_core.cases.models import ClaimIssue
from caseorg_legal.arguments.models import Argument
from caseorg_legal.binders.search_provider import leaf_rows

from ..models import ElementProposition, Incident, InferenceStep, ReviewStatus
from . import gaps
from .inference_search import visible_step_ids
from .propositions import visible_propositions
from .search_operators import operator_keys  # noqa: F401 - part of the registered source


def _steps(v) -> set[int]:
    if "steps" not in v.cache:
        v.cache["steps"] = visible_step_ids(v.p)
    return v.cache["steps"]


def _props(v):
    return visible_propositions(v.p).exclude(review_status=ReviewStatus.REJECTED)


def claim_keys(v, claim) -> set[str]:
    arguments = Argument.objects.filter(proceeding=v.p, claim=claim).values_list("id", flat=True)
    keys = {f"argument:{aid}" for aid in arguments}
    prop_ids = set(ElementProposition.objects.filter(claim=claim).values_list("proposition_id", flat=True))
    keys |= {f"proposition:{pid}" for pid in _props(v).filter(id__in=prop_ids).values_list("id", flat=True)}
    steps = InferenceStep.objects.filter(proceeding=v.p).filter(
        Q(conclusion_claim=claim) | Q(conclusion_element__claim=claim) | Q(argument__claim=claim)
    ).values_list("id", flat=True)
    return keys | {f"inference:{sid}" for sid in steps if sid in _steps(v)}


def incident_keys(v, local_id: str) -> set[str] | None:
    inc = Incident.objects.filter(proceeding=v.p, local_id__iexact=local_id).first()
    if inc is None:
        return None
    events = {eid for eid in inc.memberships.values_list("event_id", flat=True) if eid in v.events}
    keys = {f"incident:{inc.id}"} | {f"event:{eid}" for eid in events}
    keys |= {f"proposition:{pid}" for pid in _props(v).filter(event_id__in=events).values_list("id", flat=True)}
    return keys


def gap_keys(v) -> set[str]:
    claim_ids = dict(ClaimIssue.objects.filter(proceeding=v.p).values_list("local_id", "id"))
    prefix = {"prop": "proposition", "inference": "inference", "event": "event", "item": "item"}
    keys: set[str] = set()
    for row in gaps.derive_all(v.p):
        target = row.get("target") or {}
        if target.get("kind") in prefix and target.get("id") is not None:
            keys.add(f"{prefix[target['kind']]}:{target['id']}")
        keys |= {f"claim:{claim_ids[c]}" for c in gaps.claims_of(row) if c in claim_ids}
    # Gaps are derived from visible rows only; check again so a key can never name a hidden record.
    return {k for k in keys if _key_visible(v, k)}


def _key_visible(v, key: str) -> bool:
    kind, _, raw = key.partition(":")
    ident = int(raw)
    if kind == "event":
        return ident in v.events
    if kind == "inference":
        return ident in _steps(v)
    if kind == "item":
        return ident in v.sc.items
    if kind == "proposition":
        if "props" not in v.cache:
            v.cache["props"] = set(_props(v).values_list("id", flat=True))
        return ident in v.cache["props"]
    return True  # claims are this proceeding's own rows (looked up by proceeding above)


def review_keys(v, status: str) -> set[str]:
    keys = {f"proposition:{pid}" for pid in _props(v).filter(review_status=status).values_list("id", flat=True)}
    steps = InferenceStep.objects.filter(proceeding=v.p, review_status=status).values_list("id", flat=True)
    return keys | {f"inference:{sid}" for sid in steps if sid in _steps(v)}


# ------------------------------------------------------------------ result rows


def _argument_rows(proceeding, ids) -> list[dict]:
    code = proceeding.code
    return [
        {"kind": "argument", "key": f"argument:{a.id}", "id": a.id,
         "title": f"{a.claim.local_id} · {a.title}", "excerpt": (a.text or a.title)[:240],
         "url": f"/c/{code}/claims/{a.claim.local_id}?tab=arguments"}
        for a in Argument.objects.filter(proceeding=proceeding, id__in=ids).select_related("claim")
    ]


def _incident_rows(proceeding, ids) -> list[dict]:
    return [
        {"kind": "incident", "key": f"incident:{inc.id}", "id": inc.id,
         "title": f"{inc.local_id} · {inc.label[:120]}", "excerpt": (inc.summary or inc.label)[:240],
         "url": f"/c/{proceeding.code}/analysis/map?root=incident:{inc.id}"}
        for inc in Incident.objects.filter(proceeding=proceeding, id__in=ids)
    ]


def _proposition_rows(proceeding, ids) -> list[dict]:
    props = visible_propositions(proceeding).filter(id__in=ids)
    return [
        {"kind": "proposition", "key": f"proposition:{prop.id}", "id": prop.id,
         "title": f"{prop.local_id} · {prop.text[:120]}", "excerpt": prop.text[:240],
         "review_status": prop.review_status,
         "url": f"/c/{proceeding.code}/analysis/matrix?proposition={prop.local_id}"}
        for prop in props.exclude(review_status=ReviewStatus.REJECTED)
    ]


def _inference_rows(proceeding, ids) -> list[dict]:
    out = []
    steps = InferenceStep.objects.filter(proceeding=proceeding, id__in=ids).select_related(
        "conclusion_claim", "conclusion_element__claim")
    for step in steps:
        claim = step.conclusion_claim or (step.conclusion_element.claim if step.conclusion_element_id else None)
        url = f"/c/{proceeding.code}/analysis/proof?inference={step.local_id}"
        if claim is not None:
            url = f"/c/{proceeding.code}/analysis/proof?claim={claim.local_id}&inference={step.local_id}"
        out.append({"kind": "inference", "key": f"inference:{step.id}", "id": step.id,
                    "title": f"{step.local_id} · reasoning step", "excerpt": step.reasoning[:240],
                    "review_status": step.review_status, "url": url})
    return out


_ROWS = {"argument": _argument_rows, "incident": _incident_rows, "proposition": _proposition_rows,
         "inference": _inference_rows, "binder_location": leaf_rows}


def rows(kind: str, proceeding, ids: list[int]) -> list[dict]:
    build = _ROWS.get(kind)
    return build(proceeding, ids) if build else []
