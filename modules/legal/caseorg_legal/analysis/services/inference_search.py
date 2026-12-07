"""Search provider for reasoning steps: this proceeding's own steps, only when every source behind them is visible."""

from __future__ import annotations

from caseorg_core.cases.models import Proceeding

from ..models import InferencePremise, InferenceStep, ReasoningSource


def visible_step_ids(proceeding: Proceeding) -> set[int]:
    """Steps whose evidence-use premises and cited sources are all visible here, and whose chained steps are too."""
    from caseorg_legal.arguments.sources import SourceScope

    sc = SourceScope(proceeding)
    steps = {s.id for s in InferenceStep.objects.filter(proceeding=proceeding)}
    blocked: set[int] = set()
    chains: dict[int, set[int]] = {}
    for p in InferencePremise.objects.filter(group__inference__proceeding=proceeding).select_related(
        "group", "evidence_use__anchor__version"
    ):
        step = p.group.inference_id
        if p.evidence_use_id and not sc.use_visible(p.evidence_use):
            blocked.add(step)
        if p.inference_id:
            chains.setdefault(step, set()).add(p.inference_id)
    for src in ReasoningSource.objects.filter(inference__proceeding=proceeding).select_related(
        "evidence_use__anchor__version", "anchor__version"
    ):
        if not sc.sources_visible(use=src.evidence_use, anchor=src.anchor):
            blocked.add(src.inference_id)
    # Derived reasoning inherits restrictions: a step relying on a hidden step is hidden too.
    changed = True
    while changed:
        changed = False
        for step, deps in chains.items():
            if step not in blocked and (deps - steps or deps & blocked):
                blocked.add(step)
                changed = True
    return steps - blocked


def search_provider(*, user, proceeding: Proceeding, query: str, normalized: str, limit: int) -> list[dict]:
    from caseorg_core.extraction.pdf import normalize_for_search

    tokens = normalized.split()
    if not tokens:
        return []
    visible = visible_step_ids(proceeding)
    hits = []
    for step in InferenceStep.objects.filter(id__in=visible).select_related("conclusion_claim", "conclusion_element__claim"):
        text = normalize_for_search(f"{step.local_id} {step.reasoning}")
        if not all(t in text for t in tokens):
            continue
        claim = step.conclusion_claim or (step.conclusion_element.claim if step.conclusion_element_id else None)
        url = f"/c/{proceeding.code}/analysis/proof?inference={step.local_id}"
        if claim is not None:
            url = f"/c/{proceeding.code}/analysis/proof?claim={claim.local_id}&inference={step.local_id}"
        hits.append({
            "kind": "inference",
            "id": step.id,
            "title": f"{step.local_id} · reasoning step",
            "snippet": step.reasoning[:240],
            "url": url,
            "score": sum(text.count(t) for t in tokens),
        })
        if len(hits) >= limit:
            break
    return hits
