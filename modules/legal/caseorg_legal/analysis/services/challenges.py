"""Challenges to reasoning steps: to one premise, to the reasoning itself, or to its conclusion.

A challenge is someone's
counter-reasoning with its own sources; it never changes the target step's
review state, never edits evidence and never decides anything. The read side
flags the target (and steps relying on it) for review.

contrary_premise and credibility dispute one premise (``target_premise``);
rebuttal, undercutting and competing_cause address the step as a whole and
must not name a premise.
"""

from __future__ import annotations

from django.db import transaction

from caseorg_core.cases.models import Proceeding
from caseorg_core.cases.roles import show_kept

from ..models import InferenceChallenge, InferencePremise, InferenceStep, ReasoningSource, ReviewStatus
from .common import AnalysisError, bump, check_revision, party_payload
from .inferences import (
    Reasoning,
    _sources_qs,
    argument_in,
    inference_or_404,
    not_found,
    premise_payload,
    prop_label,
    proponent_in,
    proposition_in,
    short,
    source_payload,
    source_refs,
    step_in,
    step_label,
    use_in,
    use_label,
)

Kind = InferenceChallenge.Kind
PREMISE_KINDS = frozenset({Kind.CONTRARY_PREMISE, Kind.CREDIBILITY})


def _qs():
    return InferenceChallenge.objects.select_related(
        "target", "target_premise__proposition", "target_premise__evidence_use__anchor__version__evidence_item",
        "target_premise__inference", "by_argument", "by_proposition", "by_use__anchor__version__evidence_item",
        "by_inference", "proponent__party",
    )


def challenge_or_404(proceeding: Proceeding, challenge_id: int, rs: Reasoning) -> InferenceChallenge:
    c = _qs().filter(id=challenge_id, proceeding=proceeding).first()
    if c is None or c.id not in rs.challenge_ids:
        raise not_found()
    return c


def list_challenges(proceeding: Proceeding, *, target: str | None = None) -> list[dict]:
    rs = Reasoning(proceeding)
    qs = _qs().filter(proceeding=proceeding, id__in=rs.challenge_ids)
    if target:
        qs = qs.filter(target=inference_or_404(proceeding, target, rs))
    return payloads(qs.order_by("id"))


# ------------------------------------------------------------------ validation


def _kind(value) -> str:
    if value not in Kind.values:
        raise AnalysisError(
            "Choose the kind of challenge: contrary premise, competing cause, credibility, rebuttal or undercutting."
        )
    return value


def _target_premise(rs: Reasoning, step: InferenceStep, premise_id) -> InferencePremise | None:
    if premise_id is None:
        return None
    premise = InferencePremise.objects.select_related("group__inference").filter(id=premise_id).first()
    if premise is None or premise.group.inference.proceeding_id != rs.proceeding.id \
            or premise.group.inference_id not in rs.step_ids:
        raise not_found()
    if premise.group.inference_id != step.id:
        raise AnalysisError(f"That premise belongs to another reasoning step, not {step.local_id}.")
    return premise


def _check_kind(kind: str, premise: InferencePremise | None) -> None:
    if kind in PREMISE_KINDS and premise is None:
        raise AnalysisError("A contrary-premise or credibility challenge names the premise it disputes.")
    if kind not in PREMISE_KINDS and premise is not None:
        raise AnalysisError(
            "Rebuttal, undercutting and competing-cause challenges address the step as a whole; "
            "do not name a premise (use a contrary-premise or credibility challenge for that)."
        )


def _challenger(rs: Reasoning, step: InferenceStep, by) -> dict:
    out = {"by_argument": None, "by_proposition": None, "by_use": None, "by_inference": None}
    if by is None:
        return out
    if not isinstance(by, dict) or by.get("kind") not in ("argument", "prop", "use", "inference") or by.get("id") in (None, ""):
        raise AnalysisError("The challenger is an argument, a proposition, an evidence use or another reasoning step.")
    kind, ref = by["kind"], by["id"]
    if kind == "argument":
        out["by_argument"] = argument_in(rs.proceeding, ref)
    elif kind == "prop":
        out["by_proposition"] = proposition_in(rs.proceeding, ref)
    elif kind == "use":
        out["by_use"] = use_in(rs, ref)
    else:
        other = step_in(rs, ref)
        if other.id == step.id:
            raise AnalysisError("A reasoning step cannot challenge itself.")
        out["by_inference"] = other
    return out


def _reasoning_text(value) -> str:
    text = (value or "").strip() if isinstance(value, str) else ""
    if not text:
        raise AnalysisError("Explain the challenge in the challenger's terms.")
    return text


def _review(value) -> str:
    if value not in ReviewStatus.values:
        raise AnalysisError("Unknown review state.")
    return value


# ------------------------------------------------------------------ writes


def create_challenge(*, proceeding: Proceeding, user, data: dict) -> InferenceChallenge:
    rs = Reasoning(proceeding)
    if not data.get("target"):
        raise AnalysisError("Choose the reasoning step to challenge.")
    step = inference_or_404(proceeding, str(data["target"]), rs)
    kind = _kind(data.get("kind"))
    premise = _target_premise(rs, step, data.get("target_premise_id"))
    _check_kind(kind, premise)
    challenger = _challenger(rs, step, data.get("by"))
    proponent = proponent_in(proceeding, data.get("proponent_id"))
    reasoning = _reasoning_text(data.get("reasoning"))
    review = _review(data.get("review_status") or ReviewStatus.PROPOSED)
    sources = [source_refs(rs, s) for s in data.get("sources") or []]
    with transaction.atomic():
        c = InferenceChallenge.objects.create(
            proceeding=proceeding, target=step, target_premise=premise, kind=kind, reasoning=reasoning,
            proponent=proponent, review_status=review, created_by=user, **challenger,
        )
        for s in sources:
            ReasoningSource.objects.create(challenge=c, created_by=user, **s)
    return challenge_or_404(proceeding, c.id, Reasoning(proceeding))


def update_challenge(*, proceeding: Proceeding, challenge: InferenceChallenge, data: dict, rs: Reasoning) -> InferenceChallenge:
    with transaction.atomic():
        c = InferenceChallenge.objects.select_for_update().select_related("target").get(id=challenge.id)
        check_revision(c, data.get("revision"))
        if "kind" in data:
            c.kind = _kind(data["kind"])
        if "target_premise_id" in data:
            c.target_premise = _target_premise(rs, c.target, data["target_premise_id"])
        _check_kind(c.kind, c.target_premise)
        if "by" in data:
            for k, v in _challenger(rs, c.target, data["by"]).items():
                setattr(c, k, v)
        if "reasoning" in data:
            c.reasoning = _reasoning_text(data["reasoning"])
        if "proponent_id" in data:
            c.proponent = proponent_in(proceeding, data["proponent_id"])
        if "review_status" in data:
            c.review_status = _review(data["review_status"])
        bump(c)
        c.save()
    return challenge_or_404(proceeding, c.id, Reasoning(proceeding))


def delete_challenge(challenge: InferenceChallenge) -> None:
    with transaction.atomic():
        challenge.delete()  # its sources cascade


def add_source(*, proceeding: Proceeding, challenge: InferenceChallenge, user, data: dict, rs: Reasoning) -> InferenceChallenge:
    with transaction.atomic():
        c = InferenceChallenge.objects.select_for_update().get(id=challenge.id)
        if data.get("revision") is not None:
            check_revision(c, data["revision"])
        ReasoningSource.objects.create(challenge=c, created_by=user, **source_refs(rs, data))
        bump(c)
        c.save()
    return challenge_or_404(proceeding, c.id, Reasoning(proceeding))


# ------------------------------------------------------------------ payload


def challenger_payload(c: InferenceChallenge) -> dict | None:
    if c.by_argument_id:
        a = c.by_argument
        return {"kind": "argument", "id": a.id, "label": short(a.title, 160), "side": a.side}
    if c.by_proposition_id:
        return {"kind": "prop", "id": c.by_proposition_id, "label": prop_label(c.by_proposition)}
    if c.by_use_id:
        return {"kind": "use", "id": c.by_use_id, "label": use_label(c.by_use)}
    if c.by_inference_id:
        return {"kind": "inference", "id": c.by_inference_id, "local_id": c.by_inference.local_id,
                "label": step_label(c.by_inference)}
    return None


def payloads(challenges) -> list[dict]:
    rows = list(challenges)
    show_kept((rows, "proponent"))
    return [_payload(c) for c in rows]


def challenge_payload(c: InferenceChallenge) -> dict:
    return payloads([c])[0]


def _payload(c: InferenceChallenge) -> dict:
    return {
        "id": c.id,
        "revision": c.revision,
        "target": {"id": c.target_id, "local_id": c.target.local_id, "label": step_label(c.target),
                   "review_status": c.target.review_status},
        "target_premise": premise_payload(c.target_premise) if c.target_premise_id else None,
        "kind": c.kind,
        "kind_label": c.get_kind_display(),
        "by": challenger_payload(c),
        "reasoning": c.reasoning,
        "proponent": party_payload(c.proponent),
        "review_status": c.review_status,
        "sources": [source_payload(s) for s in _sources_qs(c.sources.all())],
    }
