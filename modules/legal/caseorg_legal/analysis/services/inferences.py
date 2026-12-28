"""Reasoning steps: an attributed step from grouped premises to one conclusion, and the passages it cites.

A step is someone's reasoning, never a
court determination; reviewing it records that it was checked, not that it is
right. Premises sit in named groups: every non-context group is needed, every
premise of a ``joint`` group is needed, any one premise of an ``alternative``
group is enough, ``context`` is background. A separate line of reasoning to the
same conclusion is another step. Cycles across steps are allowed here; the read
side flags them for review and never removes them.

Nothing here edits evidence, evidence uses, propositions, elements, claims or
another step's review state. Every change to a step's groups, premises or
sources bumps the step's revision.

Visibility (``Reasoning``): a step is shown in its proceeding only when every
evidence-use premise and every cited passage is still permitted there and every
step it relies on is shown. Anything else, and any record of another
proceeding, answers the same generic 404.
"""

from __future__ import annotations

from django.db import transaction
from django.http import Http404

from caseorg_legal.arguments.models import Argument, EvidenceUse
from caseorg_legal.arguments.sources import SourceScope
from caseorg_core.cases.models import ClaimIssue, Proceeding, ProceedingParty
from caseorg_core.cases.roles import show_kept

from ..models import (
    FactualProposition,
    InferenceChallenge,
    InferencePremise,
    InferenceStep,
    LegalElement,
    PremiseGroup,
    ReasoningSource,
    ReviewStatus,
)
from .propositions import visible_propositions
from .common import AnalysisError, bump, check_revision, next_local_id, party_payload, text_place

NOT_FOUND = "No such record in this proceeding."
GroupKind = PremiseGroup.Kind
NEEDED_KINDS = (GroupKind.JOINT, GroupKind.ALTERNATIVE)


def not_found() -> AnalysisError:
    return AnalysisError(NOT_FOUND, 404, "not_found")


def short(text: str, n: int = 80) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= n else text[: n - 1].rstrip() + "…"


# ------------------------------------------------------------------ visibility


class Reasoning:
    """Which reasoning steps and challenges of one proceeding may be shown (and relied on) there."""

    def __init__(self, proceeding: Proceeding, sc: SourceScope | None = None):
        self.proceeding = proceeding
        self.sc = sc or SourceScope(proceeding)
        self._steps: set[int] | None = None
        self._challenges: set[int] | None = None

    def use_ok(self, use: EvidenceUse | None) -> bool:
        return use is not None and use.proceeding_id == self.proceeding.id and use.id in self.sc.use_ids

    def source_ok(self, src: ReasoningSource) -> bool:
        if src.evidence_use_id:
            return self.sc.use_visible(src.evidence_use)
        return self.sc.anchor_visible(src.anchor)

    @property
    def step_ids(self) -> set[int]:
        if self._steps is None:
            p = self.proceeding
            all_ids = set(InferenceStep.objects.filter(proceeding=p).values_list("id", flat=True))
            ok = set(all_ids)
            deps: dict[int, set[int]] = {}
            for step_id, use_id, dep_id in InferencePremise.objects.filter(
                group__inference__proceeding=p
            ).values_list("group__inference_id", "evidence_use_id", "inference_id"):
                if use_id is not None and use_id not in self.sc.use_ids:
                    ok.discard(step_id)
                if dep_id is not None:
                    deps.setdefault(step_id, set()).add(dep_id)
            for src in ReasoningSource.objects.filter(inference__proceeding=p).select_related(
                "evidence_use__anchor__version", "anchor__version"
            ):
                if not self.source_ok(src):
                    ok.discard(src.inference_id)
            # Steps relying on a hidden step are hidden too (to a fixed point; loops of shown steps stay shown).
            changed = True
            while changed:
                changed = False
                for step_id in list(ok):
                    if any(d not in ok for d in deps.get(step_id, ())):
                        ok.discard(step_id)
                        changed = True
            self._steps = ok
        return self._steps

    @property
    def challenge_ids(self) -> set[int]:
        if self._challenges is None:
            p = self.proceeding
            hidden_by_source = {
                src.challenge_id
                for src in ReasoningSource.objects.filter(challenge__proceeding=p).select_related(
                    "evidence_use__anchor__version", "anchor__version"
                )
                if not self.source_ok(src)
            }
            out = set()
            for c in InferenceChallenge.objects.filter(proceeding=p).select_related("by_use"):
                if c.target_id not in self.step_ids or c.id in hidden_by_source:
                    continue
                if c.by_use_id and not self.use_ok(c.by_use):
                    continue
                if c.by_inference_id and c.by_inference_id not in self.step_ids:
                    continue
                out.add(c.id)
            self._challenges = out
        return self._challenges


# ------------------------------------------------------------------ references (all generic 404 when not here)


def _lookup(qs, ref, *, local_field: str | None = "local_id"):
    if ref is None or isinstance(ref, bool):
        return None
    if isinstance(ref, int) or (isinstance(ref, str) and ref.isdigit()):
        return qs.filter(id=int(ref)).first()
    if isinstance(ref, str) and local_field:
        return qs.filter(**{local_field: ref}).first()
    return None


def proposition_in(proceeding: Proceeding, ref) -> FactualProposition:
    prop = _lookup(visible_propositions(proceeding), ref)
    if prop is None:
        raise not_found()
    return prop


def element_in(proceeding: Proceeding, ref) -> LegalElement:
    el = _lookup(LegalElement.objects.select_related("claim").filter(claim__proceeding=proceeding), ref,
                 local_field=None)
    if el is None:
        raise not_found()
    return el


def claim_in(proceeding: Proceeding, ref) -> ClaimIssue:
    claim = _lookup(ClaimIssue.objects.filter(proceeding=proceeding), ref)
    if claim is None:
        raise not_found()
    return claim


def argument_in(proceeding: Proceeding, ref) -> Argument | None:
    if ref is None:
        return None
    arg = _lookup(Argument.objects.select_related("claim", "party__party").filter(proceeding=proceeding), ref,
                  local_field=None)
    if arg is None:
        raise not_found()
    return arg


def proponent_in(proceeding: Proceeding, ref) -> ProceedingParty | None:
    if ref is None:
        return None
    pp = _lookup(ProceedingParty.objects.select_related("party").filter(proceeding=proceeding), ref, local_field=None)
    if pp is None:
        raise not_found()
    return pp


def use_in(rs: Reasoning, ref) -> EvidenceUse:
    """An evidence use of this proceeding that is still permitted here."""
    use = _lookup(EvidenceUse.objects.select_related("anchor__version__evidence_item", "evidence_item")
                  .filter(proceeding=rs.proceeding), ref, local_field=None)
    if not rs.use_ok(use):
        raise not_found()
    return use


def step_in(rs: Reasoning, ref) -> InferenceStep:
    step = _lookup(_steps_qs().filter(proceeding=rs.proceeding), ref)
    if step is None or step.id not in rs.step_ids:
        raise not_found()
    return step


def anchor_in(proceeding: Proceeding, anchor_id):
    from caseorg_core.citations.api import anchor_in_scope

    try:
        return anchor_in_scope(proceeding, int(anchor_id))
    except (Http404, TypeError, ValueError) as exc:
        raise not_found() from exc


def _steps_qs():
    return InferenceStep.objects.select_related(
        "argument", "proponent__party", "conclusion_proposition", "conclusion_element__claim", "conclusion_claim",
    )


def inference_or_404(proceeding: Proceeding, local_id: str, rs: Reasoning | None = None) -> InferenceStep:
    rs = rs or Reasoning(proceeding)
    step = _steps_qs().filter(proceeding=proceeding, local_id=local_id).first()
    if step is None or step.id not in rs.step_ids:
        raise not_found()
    return step


def inference_by_id(proceeding: Proceeding, inference_id) -> InferenceStep:
    """For other apps (authority pinpoints): a step shown in this proceeding, by numeric id or local id."""
    return step_in(Reasoning(proceeding), inference_id)


def group_or_404(proceeding: Proceeding, group_id: int, rs: Reasoning) -> PremiseGroup:
    group = PremiseGroup.objects.select_related("inference").filter(
        id=group_id, inference__proceeding=proceeding
    ).first()
    if group is None or group.inference_id not in rs.step_ids:
        raise not_found()
    return group


def premise_or_404(proceeding: Proceeding, premise_id: int, rs: Reasoning) -> InferencePremise:
    premise = InferencePremise.objects.select_related("group__inference").filter(
        id=premise_id, group__inference__proceeding=proceeding
    ).first()
    if premise is None or premise.group.inference_id not in rs.step_ids:
        raise not_found()
    return premise


# ------------------------------------------------------------------ shared validation


def _conclusion(proceeding: Proceeding, value) -> dict:
    if not isinstance(value, dict) or value.get("kind") not in ("prop", "element", "claim") or value.get("id") in (None, ""):
        raise AnalysisError("Choose the conclusion: a proposition, a legal element or an allegation.")
    kind, ref = value["kind"], value["id"]
    out = {"conclusion_proposition": None, "conclusion_element": None, "conclusion_claim": None}
    if kind == "prop":
        out["conclusion_proposition"] = proposition_in(proceeding, ref)
    elif kind == "element":
        out["conclusion_element"] = element_in(proceeding, ref)
    else:
        out["conclusion_claim"] = claim_in(proceeding, ref)
    return out


def _review(value) -> str:
    if value not in ReviewStatus.values:
        raise AnalysisError("Unknown review state.")
    return value


def _reasoning_text(value) -> str:
    text = (value or "").strip() if isinstance(value, str) else ""
    if not text:
        raise AnalysisError("Explain the reasoning: why the premises lead to the conclusion.")
    return text


def _group_kind(value) -> str:
    value = value or GroupKind.JOINT
    if value not in GroupKind.values:
        raise AnalysisError("Choose how the premises combine: jointly required, alternatives or context.")
    return value


def premise_refs(rs: Reasoning, value, *, step: InferenceStep | None, conclusion_prop_id: int | None) -> dict:
    """Model fields for one premise ({kind, id}), refusing the step itself and its own conclusion."""
    if not isinstance(value, dict) or value.get("kind") not in ("prop", "use", "inference") or value.get("id") in (None, ""):
        raise AnalysisError("A premise is a proposition, an evidence use or another reasoning step.")
    kind, ref = value["kind"], value["id"]
    out = {"proposition": None, "evidence_use": None, "inference": None}
    if kind == "prop":
        prop = proposition_in(rs.proceeding, ref)
        if conclusion_prop_id is not None and prop.id == conclusion_prop_id:
            raise AnalysisError(f"{prop.local_id} is this step's conclusion; it cannot also be its premise.")
        out["proposition"] = prop
    elif kind == "use":
        out["evidence_use"] = use_in(rs, ref)
    else:
        dep = step_in(rs, ref)
        if step is not None and dep.id == step.id:
            raise AnalysisError("A reasoning step cannot be its own premise.")
        out["inference"] = dep
    note = value.get("note") or ""
    if not isinstance(note, str) or len(note) > 500:
        raise AnalysisError("Keep the premise note under 500 characters.")
    out["note"] = note.strip()
    return out


def _fields_key(fields: dict) -> tuple:
    return tuple((k, fields[k].id if fields.get(k) is not None else None) for k in ("proposition", "evidence_use", "inference"))


def _premise_key(p: InferencePremise) -> tuple:
    return (("proposition", p.proposition_id), ("evidence_use", p.evidence_use_id), ("inference", p.inference_id))


def _same_premise(fields: dict, premise: InferencePremise) -> bool:
    return _fields_key(fields) == _premise_key(premise)


def source_refs(rs: Reasoning, data) -> dict:
    """A cited passage: an evidence use of this proceeding, or a passage permitted here."""
    if not isinstance(data, dict):
        raise AnalysisError("Cite an evidence use or a passage.")
    use_id, anchor_id = data.get("evidence_use_id"), data.get("anchor_id")
    if bool(use_id) == bool(anchor_id):
        raise AnalysisError("Cite either an evidence use or a passage, not both.")
    direction = data.get("direction") or ReasoningSource.Direction.SUPPORTS
    if direction not in ReasoningSource.Direction.values:
        raise AnalysisError("Choose whether the passage supports, challenges or qualifies the reasoning.")
    refs = {"evidence_use": use_in(rs, use_id), "anchor": None} if use_id else {
        "evidence_use": None, "anchor": anchor_in(rs.proceeding, anchor_id)}
    return {**refs, "direction": direction, "explanation": (data.get("explanation") or "").strip()}


def _check_needed(step: InferenceStep) -> None:
    if not InferencePremise.objects.filter(group__inference=step, group__kind__in=NEEDED_KINDS).exists():
        raise AnalysisError(
            "A reasoning step needs at least one premise in a jointly required or alternatives group "
            "(context premises are background only)."
        )


def _lock(step: InferenceStep, revision=None, *, required: bool = False) -> InferenceStep:
    locked = InferenceStep.objects.select_for_update().get(id=step.id)
    if required or revision is not None:
        check_revision(locked, revision)
    return locked


def _save_bumped(step: InferenceStep) -> None:
    bump(step)
    step.save()


def _premise_challenges(premises) -> list[int]:
    return list(InferenceChallenge.objects.filter(target_premise__in=premises).values_list("id", flat=True))


def _next_label(used: set[str]) -> str:
    n = 0
    while True:
        n += 1
        label, k = "", n
        while k:
            k, r = divmod(k - 1, 26)
            label = chr(65 + r) + label
        if label not in used:
            return label


# ------------------------------------------------------------------ steps


def create_inference(*, proceeding: Proceeding, user, data: dict) -> InferenceStep:
    rs = Reasoning(proceeding)
    conclusion = _conclusion(proceeding, data.get("conclusion"))
    argument = argument_in(proceeding, data.get("argument_id"))
    proponent = proponent_in(proceeding, data.get("proponent_id"))
    reasoning = _reasoning_text(data.get("reasoning"))
    review = _review(data.get("review_status") or ReviewStatus.PROPOSED)
    concl_prop = conclusion["conclusion_proposition"]
    groups_in = data.get("groups") or []
    if not isinstance(groups_in, list) or not groups_in:
        raise AnalysisError("Add at least one premise group.")
    groups, used = [], set()
    for g in groups_in:
        if not isinstance(g, dict):
            raise AnalysisError("Each premise group needs a label, a kind and premises.")
        label = (g.get("label") or "").strip() or _next_label(used)
        if label in used:
            raise AnalysisError(f"Two premise groups are labelled {label}.")
        used.add(label)
        premises = []
        for p in g.get("premises") or []:
            fields = premise_refs(rs, p, step=None, conclusion_prop_id=concl_prop.id if concl_prop else None)
            if any(_fields_key(fields) == _fields_key(other) for other in premises):
                raise AnalysisError(f"Group {label} lists the same premise twice.")
            premises.append(fields)
        groups.append((label[:40], _group_kind(g.get("kind")), premises))
    if not any(kind in NEEDED_KINDS and premises for _, kind, premises in groups):
        raise AnalysisError(
            "A reasoning step needs at least one premise in a jointly required or alternatives group "
            "(context premises are background only)."
        )
    sources = [source_refs(rs, s) for s in data.get("sources") or []]
    with transaction.atomic():
        existing = list(
            InferenceStep.objects.select_for_update().filter(proceeding=proceeding).values_list("local_id", flat=True)
        )
        step = InferenceStep.objects.create(
            proceeding=proceeding, local_id=next_local_id(existing, "I", proceeding=proceeding), argument=argument, reasoning=reasoning,
            proponent=proponent, review_status=review, created_by=user, **conclusion,
        )
        for order, (label, kind, premises) in enumerate(groups):
            group = PremiseGroup.objects.create(inference=step, label=label, kind=kind, order=order)
            for p_order, fields in enumerate(premises):
                InferencePremise.objects.create(group=group, order=p_order, **fields)
        for s in sources:
            ReasoningSource.objects.create(inference=step, created_by=user, **s)
    return inference_or_404(proceeding, step.local_id)


def update_inference(*, proceeding: Proceeding, step: InferenceStep, data: dict) -> InferenceStep:
    with transaction.atomic():
        locked = _lock(step, data.get("revision"), required=True)
        if "reasoning" in data:
            locked.reasoning = _reasoning_text(data["reasoning"])
        if "proponent_id" in data:
            locked.proponent = proponent_in(proceeding, data["proponent_id"])
        if "review_status" in data:
            locked.review_status = _review(data["review_status"])
        if "argument_id" in data:
            locked.argument = argument_in(proceeding, data["argument_id"])
        if "conclusion" in data:
            conclusion = _conclusion(proceeding, data["conclusion"])
            prop = conclusion["conclusion_proposition"]
            if prop is not None and InferencePremise.objects.filter(group__inference=locked, proposition=prop).exists():
                raise AnalysisError(f"{prop.local_id} is a premise of this step; it cannot also be its conclusion.")
            for k, v in conclusion.items():
                setattr(locked, k, v)
        _save_bumped(locked)
    return inference_or_404(proceeding, locked.local_id)


def delete_inference(*, proceeding: Proceeding, step: InferenceStep, rs: Reasoning) -> None:
    def names(steps) -> str:
        shown = sorted({s.local_id for s in steps if s.id in rs.step_ids})
        hidden = len({s.id for s in steps if s.id not in rs.step_ids})
        parts = shown + ([f"{hidden} step(s) not shown here"] if hidden else [])
        return ", ".join(parts)

    with transaction.atomic():
        locked = InferenceStep.objects.select_for_update().get(id=step.id)
        users = [p.group.inference for p in InferencePremise.objects.select_related("group__inference")
                 .filter(inference=locked).exclude(group__inference=locked)]
        if users:
            raise AnalysisError(
                f"{locked.local_id} is a premise of {names(users)}. Remove it from those steps first.",
                409, "has_dependents",
            )
        raised = list(InferenceChallenge.objects.select_related("target").filter(by_inference=locked))
        if raised:
            shown = sorted({f"#{c.id} (on {c.target.local_id})" for c in raised if c.id in rs.challenge_ids})
            hidden = len([c for c in raised if c.id not in rs.challenge_ids])
            what = ", ".join(shown + ([f"{hidden} challenge(s) not shown here"] if hidden else []))
            raise AnalysisError(
                f"{locked.local_id} is cited as the challenger in challenge {what}. Remove or change those first.",
                409, "has_dependents",
            )
        # A step listed as its own premise (not allowed by the API, but harmless) goes with its groups.
        locked.delete()  # groups, premises, sources, challenges to it and pinpoint links cascade


# ------------------------------------------------------------------ groups and premises


def add_group(*, proceeding: Proceeding, step: InferenceStep, data: dict) -> InferenceStep:
    with transaction.atomic():
        locked = _lock(step, data.get("revision"))
        used = set(locked.groups.values_list("label", flat=True))
        label = (data.get("label") or "").strip() or _next_label(used)
        if label in used:
            raise AnalysisError(f"{locked.local_id} already has a group {label}.", 409, "duplicate")
        order = (max(locked.groups.values_list("order", flat=True), default=-1)) + 1
        PremiseGroup.objects.create(inference=locked, label=label[:40], kind=_group_kind(data.get("kind")), order=order)
        _save_bumped(locked)
    return inference_or_404(proceeding, locked.local_id)


def update_group(*, proceeding: Proceeding, group: PremiseGroup, data: dict) -> InferenceStep:
    with transaction.atomic():
        locked = _lock(group.inference, data.get("revision"))
        g = PremiseGroup.objects.select_for_update().get(id=group.id)
        if "label" in data:
            label = (data["label"] or "").strip()
            if not label:
                raise AnalysisError("Give the group a label, e.g. A.")
            if locked.groups.exclude(id=g.id).filter(label=label).exists():
                raise AnalysisError(f"{locked.local_id} already has a group {label}.", 409, "duplicate")
            g.label = label[:40]
        if "kind" in data:
            g.kind = _group_kind(data["kind"])
        if "order" in data and data["order"] is not None:
            g.order = int(data["order"])
        g.save()
        _check_needed(locked)
        _save_bumped(locked)
    return inference_or_404(proceeding, locked.local_id)


def delete_group(*, proceeding: Proceeding, group: PremiseGroup, data: dict | None = None) -> InferenceStep:
    with transaction.atomic():
        locked = _lock(group.inference, (data or {}).get("revision"))
        challenged = _premise_challenges(group.premises.all())
        if challenged:
            raise AnalysisError(
                f"A premise in group {group.label} is the subject of challenge "
                f"{', '.join(f'#{c}' for c in challenged)}. Remove or retarget the challenge first.",
                409, "has_dependents",
            )
        group.delete()
        _check_needed(locked)
        _save_bumped(locked)
    return inference_or_404(proceeding, locked.local_id)


def add_premise(*, proceeding: Proceeding, group: PremiseGroup, data: dict, rs: Reasoning) -> InferenceStep:
    with transaction.atomic():
        locked = _lock(group.inference, data.get("revision"))
        fields = premise_refs(rs, data, step=locked, conclusion_prop_id=locked.conclusion_proposition_id)
        if any(_same_premise(fields, p) for p in group.premises.all()):
            raise AnalysisError(f"Group {group.label} already lists that premise.", 409, "duplicate")
        order = (max(group.premises.values_list("order", flat=True), default=-1)) + 1
        InferencePremise.objects.create(group=group, order=order, **fields)
        _save_bumped(locked)
    return inference_or_404(proceeding, locked.local_id)


def update_premise(*, proceeding: Proceeding, premise: InferencePremise, data: dict, rs: Reasoning) -> InferenceStep:
    with transaction.atomic():
        locked = _lock(premise.group.inference, data.get("revision"))
        p = InferencePremise.objects.select_for_update().get(id=premise.id)
        if "note" in data:
            p.note = (data["note"] or "").strip()[:500]
        if "order" in data and data["order"] is not None:
            p.order = int(data["order"])
        if data.get("group_id") is not None and data["group_id"] != p.group_id:
            target = PremiseGroup.objects.filter(id=data["group_id"], inference=locked).first()
            if target is None:
                if PremiseGroup.objects.filter(id=data["group_id"], inference__proceeding=proceeding,
                                               inference_id__in=rs.step_ids).exists():
                    raise AnalysisError("A premise can only move to another group of the same step.")
                raise not_found()
            if any(_premise_key(p) == _premise_key(other) for other in target.premises.all()):
                raise AnalysisError(f"Group {target.label} already lists that premise.", 409, "duplicate")
            p.group = target
        p.save()
        _check_needed(locked)
        _save_bumped(locked)
    return inference_or_404(proceeding, locked.local_id)


def delete_premise(*, proceeding: Proceeding, premise: InferencePremise, data: dict | None = None) -> InferenceStep:
    with transaction.atomic():
        locked = _lock(premise.group.inference, (data or {}).get("revision"))
        challenged = _premise_challenges([premise])
        if challenged:
            raise AnalysisError(
                f"This premise is the subject of challenge {', '.join(f'#{c}' for c in challenged)}. "
                "Remove or retarget the challenge first.",
                409, "has_dependents",
            )
        premise.delete()
        _check_needed(locked)
        _save_bumped(locked)
    return inference_or_404(proceeding, locked.local_id)


# ------------------------------------------------------------------ sources


def add_source(*, proceeding: Proceeding, step: InferenceStep, user, data: dict, rs: Reasoning) -> InferenceStep:
    with transaction.atomic():
        locked = _lock(step, data.get("revision"))
        ReasoningSource.objects.create(inference=locked, created_by=user, **source_refs(rs, data))
        _save_bumped(locked)
    return inference_or_404(proceeding, locked.local_id)


def source_or_404(proceeding: Proceeding, source_id: int, rs: Reasoning) -> ReasoningSource:
    src = ReasoningSource.objects.select_related("inference", "challenge").filter(id=source_id).first()
    if src is None:
        raise not_found()
    if src.inference_id and (src.inference.proceeding_id != proceeding.id or src.inference_id not in rs.step_ids):
        raise not_found()
    if src.challenge_id and (src.challenge.proceeding_id != proceeding.id or src.challenge_id not in rs.challenge_ids):
        raise not_found()
    return src


def remove_source(*, proceeding: Proceeding, source: ReasoningSource, data: dict | None = None):
    """Removes a cited passage; bumps and returns its owner (a step, or a challenge)."""
    revision = (data or {}).get("revision")
    with transaction.atomic():
        if source.inference_id:
            owner = _lock(source.inference, revision)
        else:
            owner = InferenceChallenge.objects.select_for_update().get(id=source.challenge_id)
            if revision is not None:
                check_revision(owner, revision)
        source.delete()
        _save_bumped(owner)
    return owner


# ------------------------------------------------------------------ lists and payloads


def list_inferences(proceeding: Proceeding, *, argument=None, claim=None, element=None, proposition=None) -> list[dict]:
    from django.db.models import Q

    rs = Reasoning(proceeding)
    qs = _steps_qs().filter(proceeding=proceeding, id__in=rs.step_ids)
    if argument:
        qs = qs.filter(argument_id=int(argument)) if str(argument).isdigit() else qs.none()
    if claim:
        qs = qs.filter(Q(conclusion_claim__local_id=claim) | Q(conclusion_element__claim__local_id=claim)
                       | Q(argument__claim__local_id=claim))
    if element:
        qs = qs.filter(conclusion_element_id=int(element)) if str(element).isdigit() else qs.none()
    if proposition:
        key = "id" if str(proposition).isdigit() else "local_id"
        qs = qs.filter(Q(**{f"conclusion_proposition__{key}": proposition})
                       | Q(**{f"groups__premises__proposition__{key}": proposition}))
    flags = load_flags(proceeding)
    steps = list(qs.distinct().order_by("id"))
    show_kept((steps, "proponent"))
    return [inference_payload(s, rs, flags) for s in steps]


def load_flags(proceeding: Proceeding) -> dict:
    try:
        from .reasoning_flags import flags_for
    except ImportError:
        return {}
    return flags_for(proceeding) or {}


def prop_label(p: FactualProposition) -> str:
    return f"{p.local_id} · {short(p.text)}"


def _page(anchor) -> str:
    place = text_place(anchor) or (f"p. {anchor.page_start}" if anchor.page_start else "")
    return f" {place}" if place else ""


def use_label(u: EvidenceUse) -> str:
    anchor = u.anchor
    page = _page(anchor)
    return f"{anchor.version.evidence_item.label}{page} · {u.direction}"


def step_label(s: InferenceStep) -> str:
    return f"{s.local_id} · {short(s.reasoning)}"


def argument_ref(a: Argument | None) -> dict | None:
    return {"id": a.id, "title": a.title, "side": a.side} if a is not None else None


def conclusion_payload(step: InferenceStep) -> dict:
    if step.conclusion_proposition_id:
        p = step.conclusion_proposition
        return {"kind": "prop", "id": p.id, "local_id": p.local_id, "label": prop_label(p)}
    if step.conclusion_element_id:
        e = step.conclusion_element
        return {"kind": "element", "id": e.id, "local_id": None, "label": short(e.label, 160),
                "claim": e.claim.local_id}
    c = step.conclusion_claim
    return {"kind": "claim", "id": c.id, "local_id": c.local_id, "label": f"{c.local_id} · {short(c.title)}"}


def premise_payload(p: InferencePremise) -> dict:
    if p.proposition_id:
        kind, ref, label = "prop", p.proposition_id, prop_label(p.proposition)
    elif p.evidence_use_id:
        kind, ref, label = "use", p.evidence_use_id, use_label(p.evidence_use)
    else:
        kind, ref, label = "inference", p.inference_id, step_label(p.inference)
    return {"id": p.id, "kind": kind, "ref_id": ref, "label": label, "note": p.note, "order": p.order}


def source_payload(src: ReasoningSource) -> dict:
    anchor = src.evidence_use.anchor if src.evidence_use_id else src.anchor
    item = anchor.version.evidence_item.label
    page = _page(anchor)
    return {
        "id": src.id,
        "direction": src.direction,
        "explanation": src.explanation,
        "evidence_use_id": src.evidence_use_id,
        "anchor_id": src.anchor_id,
        "label": f"{item}{page}" + (f" · {src.evidence_use.direction}" if src.evidence_use_id else ""),
        "page_start": anchor.page_start,
        # Reader deep link pieces (same shape as ProofNode.source).
        "source": {"label": item, "version": anchor.version.number, "page": anchor.page_start, "anchor": anchor.id},
    }


def _sources_qs(qs):
    return qs.select_related("evidence_use__anchor__version__evidence_item", "anchor__version__evidence_item")


def inference_payload(step: InferenceStep, rs: Reasoning | None = None, flags: dict | None = None) -> dict:
    rs = rs or Reasoning(step.proceeding)
    if flags is None:
        flags = load_flags(step.proceeding)
    groups = []
    for g in step.groups.all().order_by("order", "id"):
        premises = g.premises.select_related(
            "proposition", "evidence_use__anchor__version__evidence_item", "inference",
        ).order_by("order", "id")
        groups.append({
            "id": g.id, "label": g.label, "kind": g.kind, "kind_label": g.get_kind_display(), "order": g.order,
            "premises": [premise_payload(p) for p in premises],
        })
    from caseorg_legal.authorities.models import PinpointUse

    pins = PinpointUse.objects.filter(inference=step, proceeding=step.proceeding).select_related("pinpoint__authority")
    challenges = [c for c in step.challenges.all().order_by("id") if c.id in rs.challenge_ids]
    return {
        "id": step.id,
        "local_id": step.local_id,
        "revision": step.revision,
        "argument": argument_ref(step.argument),
        "conclusion": conclusion_payload(step),
        "reasoning": step.reasoning,
        "proponent": party_payload(step.proponent),
        "review_status": step.review_status,
        "groups": groups,
        "sources": [source_payload(s) for s in _sources_qs(step.sources.all())],
        "pinpoints": [
            {"id": u.id, "role": u.role, "label": f"{u.pinpoint.authority.style_of_cause}, {u.pinpoint.label}"}
            for u in pins
        ],
        "challenges": [
            {"id": c.id, "kind": c.kind, "kind_label": c.get_kind_display(), "target_premise": c.target_premise_id,
             "reasoning": c.reasoning, "review_status": c.review_status}
            for c in challenges
        ],
        "flags": list(flags.get(step.id, [])),
    }
