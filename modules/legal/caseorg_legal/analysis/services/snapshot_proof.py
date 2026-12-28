"""The proof and worksheet parts of a snapshot."""

from __future__ import annotations

from collections import defaultdict

from caseorg_core.chronology.models import Event

from ..models import ElementProposition, InferenceStep
from .snapshot_sources import (
    EXPORT_MAX, Ctx, Gate, _anchor_of, _clip, _event_accounts, _event_cleared, _natural, _record_event,
    not_found,
)


# ------------------------------------------------------------------ reasoning (proof, worksheet)


def _reasoning(ctx: Ctx):
    """Shown steps that pass the gate (fixpoint: a step relying on a left-out step is left out too).

    ``reasoning_flags`` shows only steps whose own sources this case may see, so a hidden reason can only come through
    a fact, or through another step; such steps go to ``ctx.unsaid_steps``. The caller counts those in its scope."""
    from . import reasoning_flags as rf

    r = rf.load(ctx.proceeding)
    ok: dict[int, bool] = {}
    said: set[int] = set()
    for sid, s in r.steps.items():
        sources_ok = all(ctx.gate.source_ok(use=rs.evidence_use, anchor=rs.anchor) for rs in s.sources.all())
        premises_ok = all(ctx.gate.source_ok(use=p.evidence_use) for g in s.groups.all() for p in g.premises.all()
                          if p.evidence_use_id)
        facts = [p.proposition for g in s.groups.all() for p in g.premises.all() if p.proposition_id]
        if s.conclusion_proposition_id is not None:
            facts.append(s.conclusion_proposition)
        propositions_ok = all(ctx.gate.proposition_ok(fact) for fact in facts)
        ok[sid] = sources_ok and premises_ok and propositions_ok
        if not (sources_ok and premises_ok) or any(ctx.gate.proposition_said(fact) for fact in facts):
            said.add(sid)
    changed = True
    while changed:
        changed = False
        for sid, s in r.steps.items():
            left_out = {p.inference_id for g in s.groups.all() for p in g.premises.all()
                        if p.inference_id and not ok.get(p.inference_id, False)}
            if left_out and (ok[sid] or (sid not in said and left_out & said)):
                ok[sid] = False
                said |= {sid} if left_out & said else set()
                changed = True
    ctx.unsaid_steps = {sid for sid, good in ok.items() if not good and sid not in said}
    return r, {sid for sid, good in ok.items() if good}


def _challenge_cleared(gate: Gate, challenge, good) -> bool:
    if challenge.by_inference_id and challenge.by_inference_id not in good:
        return False
    return (
        gate.source_ok(use=challenge.by_use)
        and (not challenge.by_proposition_id or gate.proposition_ok(challenge.by_proposition))
        and all(gate.source_ok(use=src.evidence_use, anchor=src.anchor) for src in challenge.sources.all())
    )


def _challenge_said(ctx: Ctx, challenge, good) -> bool:
    """May the app say that this challenge is left out? Its own sources are ones this case may see."""
    if challenge.by_inference_id and challenge.by_inference_id not in good:
        return challenge.by_inference_id not in ctx.unsaid_steps
    if not challenge.by_proposition_id or ctx.gate.proposition_ok(challenge.by_proposition):
        return True
    return ctx.gate.proposition_said(challenge.by_proposition)


def _conclusion_text(step: InferenceStep) -> str:
    if step.conclusion_proposition_id:
        p = step.conclusion_proposition
        return _clip(f"{p.local_id} {p.text}", 500)
    if step.conclusion_element_id:
        el = step.conclusion_element
        return _clip(f"{el.claim.local_id}: {el.label}", 500)
    c = step.conclusion_claim
    return _clip(f"{c.local_id} {c.title}", 500)


def _step_pins(ctx: Ctx, step_ids) -> dict[int, list]:
    from caseorg_legal.authorities.models import PinpointUse

    out: dict[int, list] = defaultdict(list)
    for pu in (PinpointUse.objects.filter(proceeding=ctx.proceeding, inference_id__in=list(step_ids))
               .select_related("pinpoint__authority").order_by("id")):
        out[pu.inference_id].append(pu)
    return out


PROOF_KEY = [
    {"term": "Jointly required", "meaning": "Every premise in the group is needed together."},
    {"term": "Alternatives (any one)", "meaning": "Any one premise in the group is enough."},
    {"term": "Context", "meaning": "Background only; not needed for the step."},
    {"term": "Contrary premise", "meaning": "A challenge disputing one premise."},
    {"term": "Competing cause", "meaning": "A challenge offering another explanation."},
    {"term": "Credibility concern", "meaning": "A challenge questioning a source."},
    {"term": "Rebuttal", "meaning": "A challenge saying the conclusion does not follow or is wrong."},
    {"term": "Undercutting", "meaning": "A challenge saying the premises do not lead to the conclusion."},
    {"term": "S1, S2 …", "meaning": "Sources, listed in the source index."},
    {"term": "L1, L2 …", "meaning": "Authorities, listed in the authority index."},
]


def _proof(ctx: Ctx) -> dict:
    from . import court_rows
    from . import proof as proof_services
    from . import reasoning_flags as rf

    built = None  # the whole case
    r, good = _reasoning(ctx)
    sc = ctx.scope
    if sc.kind == "case":
        roots = sorted(r.steps, key=lambda sid: _natural(r.steps[sid].local_id))
    else:
        if sc.kind == "view":
            cfg = (sc.obj.config or {}).get("scope") or {}
            kind, value = cfg.get("kind"), cfg.get("id")
            if kind not in proof_services.SCOPES:
                raise not_found()
        elif sc.kind == "claim":
            kind, value = "claim", sc.id
        else:
            kind, value = "argument", sc.id
        eps = list(ElementProposition.objects.filter(claim__proceeding=ctx.proceeding))
        _scope, roots, _nodes, _claim = proof_services._resolve(ctx.proceeding, r, kind, value, eps)
        built = proof_services.build(ctx.proceeding, kind, value, depth=proof_services.MAX_DEPTH,
                                     max_nodes=EXPORT_MAX, max_edges=EXPORT_MAX)
    # Roots, then the steps they rely on (premise chains), each once, in that order.
    order: list[int] = []
    queue = list(roots)
    while queue:
        sid = queue.pop(0)
        if sid in order or sid not in r.steps:
            continue
        order.append(sid)
        for g in r.steps[sid].groups.all():
            for p in g.premises.all():
                if p.inference_id:
                    queue.append(p.inference_id)
    ctx.omit_steps(sid for sid in order if sid not in good)
    order = [sid for sid in order if sid in good]
    pins = _step_pins(ctx, order)
    shown = set(order)
    # Compute prompts from the same challenges that the proof can actually display.
    if ctx.private:
        r.challenges = {
            cid: challenge for cid, challenge in r.challenges.items()
            if challenge.target_id in shown and _challenge_cleared(ctx.gate, challenge, shown)
        }
        rf._flags(r)
    steps = []
    for sid in order:
        s = r.steps[sid]
        ctx.record("inference_step", s)
        groups = []
        for g in s.groups.all():
            premises = []
            for p in g.premises.all():
                if p.proposition_id:
                    label, anchors = _clip(f"{p.proposition.local_id} {p.proposition.text}", 300), []
                    ctx.record("proposition", p.proposition)
                elif p.evidence_use_id:
                    label, anchors = rf.anchor_label(p.evidence_use.anchor), [p.evidence_use.anchor]
                    ctx.record("evidence_use", p.evidence_use)
                else:
                    label, anchors = f"{p.inference.local_id} (another step)", []
                premises.append({"label": label, "sources": ctx.refs(anchors)})
            groups.append({"label": g.label, "kind_label": g.get_kind_display(), "premises": premises})
        challenges = []
        for c in r.step_challenges(sid):
            if not _challenge_cleared(ctx.gate, c, shown):
                if _challenge_said(ctx, c, shown):
                    ctx.omit("inference_challenge", c.id)
                continue
            ctx.record("inference_challenge", c)
            anchors = [_anchor_of(rs) for rs in c.sources.all()]
            if c.by_use_id:
                anchors.insert(0, c.by_use.anchor)
            name = rf.challenger_name(c)
            challenges.append({
                "kind_label": c.get_kind_display(),
                "by": "" if name == "a challenge" else name,
                "reasoning": _clip(c.reasoning, 2000),
                "sources": ctx.refs(anchors),
            })
        step_sources = ctx.refs(_anchor_of(rs) for rs in s.sources.all())
        steps.append({
            "local_id": s.local_id,
            "conclusion": _conclusion_text(s),
            "reasoning": _clip(s.reasoning, 2000),
            "groups": groups,
            "challenges": challenges,
            "authorities": [ctx.authority_ref(pu) for pu in pins.get(sid, [])],
            "prompts": [f.get("text", "") for f in r.flags.get(sid, [])] if ctx.private else [],
            "sources": step_sources,  # additive: passages cited for the step itself
        })
    extra = court_rows.snapshot_rows(ctx, built, good)
    key = PROOF_KEY + (court_rows.SNAPSHOT_KEY if extra["relief"] or extra["rulings"] else [])
    return {"proof": {"steps": steps, **extra, "key": key}}


# ------------------------------------------------------------------ worksheet (private)


def _worksheet(ctx: Ctx) -> dict:
    from caseorg_legal.arguments.models import Argument

    from . import gaps as gap_services

    r, good = _reasoning(ctx)
    qs = Argument.objects.filter(proceeding=ctx.proceeding).select_related("claim").order_by("claim_id", "order", "id")
    sc = ctx.scope
    if sc.kind == "claim":
        qs = qs.filter(claim=sc.obj)
    elif sc.kind == "argument":
        qs = qs.filter(id=sc.obj.id)
    asked = {arg.id for arg in qs}
    ctx.omit_steps(sid for sid, step in r.steps.items() if step.argument_id in asked and sid not in good)
    r.steps = {sid: step for sid, step in r.steps.items() if sid in good}
    r.challenges = {
        cid: challenge for cid, challenge in r.challenges.items()
        if challenge.target_id in good and _challenge_cleared(ctx.gate, challenge, good)
    }
    r.uses = {uid: use for uid, use in r.uses.items() if ctx.gate.source_ok(use=use)}
    gap_rows = gap_services.derive_all(ctx.proceeding, reasoning=r)
    date_ids = {g["target"]["id"] for g in gap_rows if g["type"] == "unknown_date"}
    events = Event.objects.in_bulk(date_ids)
    accounts = _event_accounts(ctx, date_ids)
    arg_claims = {arg.claim.local_id for arg in qs}
    by_claim: dict[str, list[str]] = defaultdict(list)
    for g in gap_rows:
        claims = arg_claims.intersection(g["_claims"])
        if not claims:
            continue
        if g["type"] == "unknown_date":
            event = events[g["target"]["id"]]
            accs = accounts.get(event.id, [])
            if not _event_cleared(ctx, event, accs):
                continue
            _record_event(ctx, event, accs)
        for c in claims:
            by_claim[c].append(f"{g['type_label']}: {g['message']}")
    for use in r.uses.values():
        # Worksheet gap text can cite source labels even when its steps do not.
        ctx.record("evidence_use", use)
    for challenge in r.challenges.values():
        ctx.record("inference_challenge", challenge)
    out = []
    for arg in qs:
        ctx.records.add(("argument", arg.id, None))
        steps = []
        for sid in sorted((sid for sid, s in r.steps.items() if s.argument_id == arg.id and sid in good),
                          key=lambda sid: _natural(r.steps[sid].local_id)):
            s = r.steps[sid]
            ctx.record("inference_step", s)
            steps.append(_clip(f"{s.local_id}: {_conclusion_text(s)} — {s.reasoning}", 1000))
        gaps = [line.strip() for line in (arg.open_questions or "").splitlines() if line.strip()]
        gaps += by_claim.get(arg.claim.local_id, [])[:30]
        out.append({"title": f"{arg.claim.local_id}: {arg.title}", "side": arg.get_side_display(), "steps": steps,
                    "gaps": gaps})
    return {"worksheet": {"arguments": out}}
