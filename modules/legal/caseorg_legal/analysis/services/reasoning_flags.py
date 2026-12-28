"""Read-time review prompts for reasoning steps.

``load(proceeding)`` reads every reasoning step, premise group, premise, challenge
and cited source of one proceeding in a bounded number of queries and decides
which of them may be shown there:

- an evidence use is usable only if ``SourceScope.use_visible``; a bare anchor
  only if ``anchor_visible``;
- a step is shown only when every evidence-use premise and every cited source
  of it is visible, every reference belongs to this proceeding, and every step
  it relies on as a premise is shown (transitively; a loop of otherwise
  visible steps stays shown);
- a challenge is shown only when its target (and target premise) is shown, its
  challenger is shown/visible and every source it cites is visible.

Flags are computed from shown rows only, so a hidden row never changes a
label, count, flag or cycle. A flag is a prompt to look again, never an
outcome: nothing here decides that a premise, step or claim fails.

Flag codes (see ``web/src/features/analysis/proof/types.ts``):

- ``required_premise_challenged``: a premise of a jointly required group is challenged;
- ``all_alternatives_challenged``: every premise of an alternatives group is challenged
  (one challenged alternative alone is not flagged);
- context premises never flag;
- ``undercut``: the step's reasoning is challenged (undercutting, competing cause);
- ``conclusion_rebutted``: its conclusion is challenged (rebuttal);
- ``relies_on_flagged_step``: a needed premise is another step with prompts of its own
  (propagated through chains);
- ``in_cycle``: the step is on a dependency loop (premise → step). Loops are listed,
  never broken.

A challenge whose review status is ``rejected`` is still shown but does not raise a prompt.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from django.db.models import Prefetch

from caseorg_legal.arguments.services import visible_uses
from caseorg_legal.arguments.sources import SourceScope
from caseorg_core.cases.models import Proceeding
from caseorg_core.cases.roles import show_kept
from caseorg_core.transcripts import places

from ..models import InferenceChallenge, InferencePremise, InferenceStep, PremiseGroup, ReasoningSource
from .common import text_place

MAX_CYCLES = 50

KIND_LABEL = {
    "contrary_premise": "contrary premise",
    "competing_cause": "competing cause",
    "credibility": "credibility concern",
    "rebuttal": "rebuttal",
    "undercutting": "undercutting",
}


def _clip(text: str, limit: int = 160) -> str:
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


def anchor_label(anchor) -> str:
    return " ".join(x for x in (anchor.version.evidence_item.label, _pages(anchor)) if x)


def party_name(pp) -> str | None:
    return pp.party.display_name if pp is not None else None


@dataclass
class Reasoning:
    """Shown reasoning rows of one proceeding, plus their prompts and loops."""

    proceeding: Proceeding
    sc: SourceScope
    uses: dict[int, Any]  # visible evidence uses of this proceeding, by id
    steps: dict[int, InferenceStep] = field(default_factory=dict)  # shown only
    challenges: dict[int, InferenceChallenge] = field(default_factory=dict)  # shown only
    flags: dict[int, list[dict]] = field(default_factory=dict)
    cycles: list[list[int]] = field(default_factory=list)  # step ids along each loop
    in_cycle: set[int] = field(default_factory=set)

    # ---- helpers for payloads
    def groups(self, step: InferenceStep) -> list[PremiseGroup]:
        return list(step.groups.all())

    def premises(self, step: InferenceStep) -> list[tuple[PremiseGroup, InferencePremise]]:
        return [(g, p) for g in step.groups.all() for p in g.premises.all()]

    def step_challenges(self, step_id: int) -> list[InferenceChallenge]:
        return [c for c in self.challenges.values() if c.target_id == step_id]

    def dependents(self, step_id: int) -> list[tuple[InferenceStep, PremiseGroup, InferencePremise]]:
        out = []
        for s in self.steps.values():
            for g, p in self.premises(s):
                if p.inference_id == step_id:
                    out.append((s, g, p))
        return out


def premise_label(p: InferencePremise) -> str:
    if p.proposition_id:
        return p.proposition.local_id
    if p.evidence_use_id:
        return anchor_label(p.evidence_use.anchor)
    return p.inference.local_id


def premise_node(p: InferencePremise) -> str:
    if p.proposition_id:
        return f"prop:{p.proposition_id}"
    if p.evidence_use_id:
        return f"use:{p.evidence_use_id}"
    return f"inference:{p.inference_id}"


def conclusion_of(step: InferenceStep) -> tuple[str, int, str]:
    """(kind, id, short label) of a step's conclusion."""
    if step.conclusion_proposition_id:
        return "prop", step.conclusion_proposition_id, step.conclusion_proposition.local_id
    if step.conclusion_element_id:
        el = step.conclusion_element
        return "element", el.id, _clip(f"{el.claim.local_id}: {el.label}", 80)
    return "claim", step.conclusion_claim_id, step.conclusion_claim.local_id


def challenger_name(c: InferenceChallenge) -> str:
    if c.proponent_id:
        return party_name(c.proponent)
    if c.by_argument_id:
        a = c.by_argument
        return party_name(a.party) if a.party_id else f"the argument '{_clip(a.title, 60)}'"
    if c.by_proposition_id:
        return c.by_proposition.local_id
    if c.by_use_id:
        return anchor_label(c.by_use.anchor)
    if c.by_inference_id:
        return c.by_inference.local_id
    return "a challenge"


def _by_text(chs: list[InferenceChallenge]) -> str:
    """ "by Northgate (contrary premise); by P5 (rebuttal)", or just "(contrary premise)" when no one is named."""
    parts = []
    for c in chs:
        kind = KIND_LABEL.get(c.kind, c.kind)
        name = challenger_name(c)
        part = f"({kind})" if name == "a challenge" else f"by {name} ({kind})"
        if part not in parts:
            parts.append(part)
    return "; ".join(parts)


# ------------------------------------------------------------------ load


def _source_ok(rs: ReasoningSource, sc: SourceScope) -> bool:
    if rs.evidence_use_id:
        return sc.use_visible(rs.evidence_use)
    return sc.anchor_visible(rs.anchor)


_USE_RELATED = ("evidence_use__anchor__version__evidence_item", "evidence_use__claim", "evidence_use__proposition")


def load(proceeding: Proceeding) -> Reasoning:
    sc = SourceScope(proceeding)
    vis = visible_uses(proceeding)
    sc._uses = {u.id for u in vis}  # same list SourceScope would compute; avoid running it twice
    r = Reasoning(proceeding=proceeding, sc=sc, uses={u.id: u for u in vis})
    pid = proceeding.id

    sources_qs = ReasoningSource.objects.select_related(*_USE_RELATED, "anchor__version__evidence_item")
    premises_qs = InferencePremise.objects.select_related("proposition", "inference", *_USE_RELATED)
    steps = {
        s.id: s
        for s in InferenceStep.objects.filter(proceeding=proceeding)
        .select_related(
            "argument__party__party", "argument__claim", "proponent__party", "conclusion_proposition",
            "conclusion_element__claim", "conclusion_claim",
        )
        .prefetch_related(
            Prefetch("groups", queryset=PremiseGroup.objects.prefetch_related(
                Prefetch("premises", queryset=premises_qs))),
            Prefetch("sources", queryset=sources_qs),
        )
    }

    def own_ok(s: InferenceStep) -> bool:
        if s.argument_id and s.argument.proceeding_id != pid:
            return False
        if s.proponent_id and s.proponent.proceeding_id != pid:
            return False
        if s.conclusion_proposition_id and s.conclusion_proposition.proceeding_id != pid:
            return False
        if s.conclusion_element_id and s.conclusion_element.claim.proceeding_id != pid:
            return False
        if s.conclusion_claim_id and s.conclusion_claim.proceeding_id != pid:
            return False
        for g in s.groups.all():
            for p in g.premises.all():
                if p.evidence_use_id and not sc.use_visible(p.evidence_use):
                    return False
                if p.proposition_id and p.proposition.proceeding_id != pid:
                    return False
                if p.inference_id and p.inference_id not in steps:
                    return False
        return all(_source_ok(rs, sc) for rs in s.sources.all())

    shown = {sid for sid, s in steps.items() if own_ok(s)}
    # Greatest fixpoint: drop steps relying on a step that is not shown, until stable.
    changed = True
    while changed:
        changed = False
        for sid in list(shown):
            s = steps[sid]
            if any(p.inference_id and p.inference_id not in shown for g in s.groups.all() for p in g.premises.all()):
                shown.discard(sid)
                changed = True
    r.steps = {sid: steps[sid] for sid in steps if sid in shown}

    challenges = (
        InferenceChallenge.objects.filter(proceeding=proceeding, target_id__in=shown)
        .select_related(
            "target_premise__group", "target_premise__proposition", "target_premise__inference",
            "target_premise__evidence_use__anchor__version__evidence_item",
            "by_argument__party__party", "by_argument__claim", "by_proposition", "by_inference",
            "by_use__anchor__version__evidence_item", "by_use__claim", "by_use__proposition", "proponent__party",
        )
        .prefetch_related(Prefetch("sources", queryset=sources_qs))
    )
    for c in challenges:
        if c.target_premise_id and c.target_premise.group.inference_id != c.target_id:
            continue
        if c.by_argument_id and c.by_argument.proceeding_id != pid:
            continue
        if c.by_proposition_id and c.by_proposition.proceeding_id != pid:
            continue
        if c.by_use_id and not sc.use_visible(c.by_use):
            continue
        if c.by_inference_id and c.by_inference_id not in shown:
            continue
        if c.proponent_id and c.proponent.proceeding_id != pid:
            continue
        if not all(_source_ok(rs, sc) for rs in c.sources.all()):
            continue
        r.challenges[c.id] = c

    cited = [p.evidence_use for s in r.steps.values() for g in s.groups.all() for p in g.premises.all()]
    cited += [c.by_use for c in r.challenges.values()]
    cited += [c.target_premise.evidence_use for c in r.challenges.values() if c.target_premise_id]
    sources = [rs for row in (*r.steps.values(), *r.challenges.values()) for rs in row.sources.all()]
    places.prime([rs.anchor for rs in sources] + [u.anchor for u in cited + [rs.evidence_use for rs in sources] if u])

    arguments = [s.argument for s in r.steps.values()] + [c.by_argument for c in r.challenges.values()]
    show_kept((r.steps.values(), "proponent"), (r.challenges.values(), "proponent"),
              ([a for a in arguments if a is not None], "party"))
    _cycles(r)
    _flags(r)
    return r


# ------------------------------------------------------------------ loops


def _edges(r: Reasoning) -> dict[int, list[int]]:
    """step -> steps it relies on as premises (shown only, all groups)."""
    out: dict[int, list[int]] = {}
    for sid, s in r.steps.items():
        out[sid] = sorted({p.inference_id for g in s.groups.all() for p in g.premises.all() if p.inference_id})
    return out


def _sccs(adj: dict[int, list[int]]) -> list[list[int]]:
    """Tarjan's strongly connected components, iterative."""
    index: dict[int, int] = {}
    low: dict[int, int] = {}
    on: set[int] = set()
    stack: list[int] = []
    out: list[list[int]] = []
    counter = 0
    for root in sorted(adj):
        if root in index:
            continue
        work = [(root, 0)]
        while work:
            v, i = work[-1]
            if i == 0:
                index[v] = low[v] = counter
                counter += 1
                stack.append(v)
                on.add(v)
            succ = adj.get(v, [])
            if i < len(succ):
                work[-1] = (v, i + 1)
                w = succ[i]
                if w not in index:
                    work.append((w, 0))
                elif w in on:
                    low[v] = min(low[v], index[w])
                continue
            work.pop()
            if work:
                u = work[-1][0]
                low[u] = min(low[u], low[v])
            if low[v] == index[v]:
                comp = []
                while True:
                    w = stack.pop()
                    on.discard(w)
                    comp.append(w)
                    if w == v:
                        break
                out.append(sorted(comp))
    return out


def _cycles(r: Reasoning) -> None:
    adj = _edges(r)
    for comp in _sccs(adj):
        members = set(comp)
        if len(comp) == 1 and comp[0] not in adj.get(comp[0], []):
            continue
        r.in_cycle |= members
        # Simple cycles within the component, each reported once from its smallest step.
        for start in comp:
            path = [start]
            on_path = {start}
            stack = [iter([w for w in adj[start] if w in members and w >= start])]
            while stack and len(r.cycles) < MAX_CYCLES:
                nxt = next(stack[-1], None)
                if nxt is None:
                    stack.pop()
                    on_path.discard(path.pop())
                    continue
                if nxt == start:
                    r.cycles.append(list(path))
                    continue
                if nxt in on_path:
                    continue
                path.append(nxt)
                on_path.add(nxt)
                stack.append(iter([w for w in adj[nxt] if w in members and w >= start]))


# ------------------------------------------------------------------ prompts


def _flags(r: Reasoning) -> None:
    by_target: dict[int, list[InferenceChallenge]] = {}
    for c in r.challenges.values():
        if c.review_status != "rejected":
            by_target.setdefault(c.target_id, []).append(c)

    own: dict[int, list[dict]] = {}
    for sid, s in r.steps.items():
        out: list[dict] = []
        chs = by_target.get(sid, [])
        on_premise: dict[int, list[InferenceChallenge]] = {}
        for c in chs:
            if c.target_premise_id:
                on_premise.setdefault(c.target_premise_id, []).append(c)
        for g in s.groups.all():
            prem = list(g.premises.all())
            if g.kind == PremiseGroup.Kind.JOINT:
                for p in prem:
                    if p.id in on_premise:
                        cs = on_premise[p.id]
                        out.append({
                            "code": "required_premise_challenged",
                            "text": (f"A jointly required premise ({premise_label(p)}, group {g.label}) is challenged "
                                     f"{_by_text(cs)}. Review {s.local_id}."),
                            "refs": [premise_node(p), f"premise:{p.id}", *(f"challenge:{c.id}" for c in cs)],
                        })
            elif g.kind == PremiseGroup.Kind.ALTERNATIVE:
                if prem and all(p.id in on_premise for p in prem):
                    cs = [c for p in prem for c in on_premise[p.id]]
                    names = ", ".join(premise_label(p) for p in prem)
                    out.append({
                        "code": "all_alternatives_challenged",
                        "text": (f"Every alternative premise in group {g.label} ({names}) is challenged "
                                 f"{_by_text(cs)}. Review {s.local_id}."),
                        "refs": [*(premise_node(p) for p in prem), *(f"challenge:{c.id}" for c in cs)],
                    })
            # context premises never raise a prompt
        under = [c for c in chs if not c.target_premise_id and c.kind != InferenceChallenge.Kind.REBUTTAL]
        if under:
            out.append({
                "code": "undercut",
                "text": f"The reasoning of {s.local_id} is challenged {_by_text(under)}. Review {s.local_id}.",
                "refs": [f"inference:{sid}", *(f"challenge:{c.id}" for c in under)],
            })
        rebut = [c for c in chs if not c.target_premise_id and c.kind == InferenceChallenge.Kind.REBUTTAL]
        if rebut:
            kind, cid, label = conclusion_of(s)
            out.append({
                "code": "conclusion_rebutted",
                "text": f"The conclusion of {s.local_id} ({label}) is challenged {_by_text(rebut)}. Review {s.local_id}.",
                "refs": [f"{kind}:{cid}", *(f"challenge:{c.id}" for c in rebut)],
            })
        own[sid] = out

    # relies_on_flagged_step: needed (non-context) premise steps with prompts of their own, transitively.
    # A loop alone does not propagate (each member already carries in_cycle).
    needs: dict[int, list[tuple[InferencePremise, int]]] = {
        sid: [(p, p.inference_id) for g in s.groups.all() if g.kind != PremiseGroup.Kind.CONTEXT
              for p in g.premises.all() if p.inference_id and p.inference_id in r.steps]
        for sid, s in r.steps.items()
    }
    flagged = {sid for sid, f in own.items() if f}
    changed = True
    while changed:
        changed = False
        for sid, deps in needs.items():
            if sid not in flagged and any(t in flagged for _, t in deps):
                flagged.add(sid)
                changed = True

    for sid, s in r.steps.items():
        out = list(own[sid])
        relied = [(p, t) for p, t in needs[sid] if t in flagged and t != sid]
        if relied:
            names = ", ".join(dict.fromkeys(r.steps[t].local_id for _, t in relied))
            out.append({
                "code": "relies_on_flagged_step",
                "text": (f"{s.local_id} relies on {names}, which has its own review prompts. "
                         f"Review {s.local_id} with it."),
                "refs": [*(f"inference:{t}" for _, t in relied), *(f"premise:{p.id}" for p, _ in relied)],
            })
        if sid in r.in_cycle:
            loop = next((c for c in r.cycles if sid in c), None)
            path = " → ".join(r.steps[x].local_id for x in loop + loop[:1]) if loop else s.local_id
            out.append({
                "code": "in_cycle",
                "text": f"{s.local_id} is part of a dependency loop ({path}). Review the chain.",
                "refs": [f"inference:{x}" for x in (loop or [sid])],
            })
        r.flags[sid] = out


def flags_for(proceeding: Proceeding) -> dict[int, list[dict]]:
    """Review prompts per shown reasoning step of this proceeding (keyed by InferenceStep id)."""
    return load(proceeding).flags
