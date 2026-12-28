"""The ``proof_concern`` AI proposal: where the recorded proof of an allegation looks weak (``services.proof_check``).

Registered from ``AnalysisConfig.ready()`` so ``core/`` never imports ``caseorg_legal.*``. Accepting one adds a
follow-up task on the allegation, with the concern and what would help in its description. It changes nothing in
the analysis itself, and a concern is never a finding.
"""

from __future__ import annotations

import re
from typing import Any

from caseorg_core.ai.models import Proposal
from caseorg_core.ai.services import left_out
from caseorg_core.ai.services.proposals import ProposalError, register_proposal_handler
from caseorg_core.cases.models import ClaimIssue, Proceeding
from caseorg_core.review import policy
from caseorg_core.tasks import services as task_services
from caseorg_core.tasks.models import Task

from .models import ElementProposition, LegalElement
from .services.proof_check import STRENGTHS
from .services.proof_left_out import NOT_READ


def _clean(value, limit: int) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()[:limit]


def _validate(user, proceeding: Proceeding, payload: dict[str, Any], *, destination=policy.LOCAL_AI,
              privilege_override=None) -> dict[str, Any]:
    claim = _clean(payload.get("claim"), 40)
    if not claim or not ClaimIssue.objects.filter(proceeding=proceeding, local_id=claim).exists():
        raise ProposalError(f"Allegation {claim!r} is not in this case.", 404)
    target = _clean(payload.get("target"), 60)
    if not re.fullmatch(r"(prop|element|claim):[\w.\-]+", target):
        raise ProposalError("Say which element, proposition or allegation the concern is about.", 400)
    kind, identifier = target.split(":", 1)
    if kind == "claim":
        linked = identifier == claim
    elif kind == "element":
        linked = bool(re.fullmatch(r"[1-9][0-9]{0,17}", identifier)) and LegalElement.objects.filter(
            pk=int(identifier), claim__proceeding=proceeding, claim__local_id=claim,
        ).exists()
    else:
        linked = ElementProposition.objects.filter(
            claim__proceeding=proceeding, claim__local_id=claim,
            proposition__proceeding=proceeding, proposition__local_id=identifier,
        ).exists()
    if not linked:
        raise ProposalError("The proof target is no longer part of this allegation. Check the proof again.", 409)
    strength = _clean(payload.get("strength"), 20) or "weak"
    if strength not in STRENGTHS:
        raise ProposalError(f"Unknown strength {strength!r}; use one of {', '.join(STRENGTHS)}.", 400)
    concern = _clean(payload.get("concern"), 800)
    if not concern:
        raise ProposalError("Say what the concern is.", 400)
    return {"claim": claim, "target": target, "strength": strength, "concern": concern,
            "what_would_help": _clean(payload.get("what_would_help"), 600),
            **({"left_out": left_out.listed(payload.get("left_out")), "not_read": True} if payload.get("not_read") else {})}


def _accept(user, proceeding: Proceeding, payload: dict[str, Any], *, title: str = "") -> tuple[str, str, dict]:
    description = f"{STRENGTHS[payload['strength']]} ({payload['target']}). {payload['concern']}"
    if payload["what_would_help"]:
        description += f"\n\nWhat would help: {payload['what_would_help']}"
    if payload.get("not_read"):
        description += f"\n\n{NOT_READ}"
    description += "\n\nRaised by an AI check of the proof; a prompt to look again, not a finding."
    data = task_services.infer_source_fields(proceeding, {
        "title": (title or "Look at the proof")[:300], "description": description, "status": Task.Status.TODO,
        "priority": Task.Priority.NORMAL, "claim_local_id": payload["claim"],
    }, user=user)
    task = Task.objects.create(proceeding=proceeding, created_by=user, **data)
    return "task", str(task.id), {"id": task.id, "claim": payload["claim"], "target": payload["target"]}


def register_proof_concern_handler() -> None:
    register_proposal_handler(Proposal.Kind.PROOF_CONCERN, validate=_validate, accept=_accept, wants_title=True)
