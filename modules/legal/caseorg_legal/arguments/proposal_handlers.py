"""Legal-module proposal handlers registered into core's proposal framework.

Registered from ``ArgumentsConfig.ready()`` so ``core/`` never imports ``caseorg_legal.*``.
"""

from __future__ import annotations

from typing import Any

from caseorg_core.ai.models import Proposal
from caseorg_core.ai.services.proposals import (
    ProposalError,
    check_anchor_permitted,
    register_proposal_handler,
)
from caseorg_core.cases.models import ClaimIssue, Proceeding
from caseorg_core.citations.models import Anchor
from caseorg_core.review import policy
from caseorg_legal.arguments import services as argument_services
from caseorg_legal.arguments import evidence_link_proposals
from caseorg_legal.arguments.evidence_link_proposals import propose_evidence_use  # noqa: F401
from caseorg_legal.arguments.models import Argument, EvidenceUse


def _validate_argument(user, proceeding: Proceeding, payload: dict[str, Any], **_) -> dict[str, Any]:
    claim_local_id = str(payload.get("claim_local_id") or "").strip()
    if not claim_local_id:
        raise ProposalError("claim_local_id is required.", 400)
    if not ClaimIssue.objects.filter(proceeding=proceeding, local_id=claim_local_id).exists():
        raise ProposalError(f"Claim {claim_local_id!r} not found in proceeding {proceeding.code}.", 404)

    title = str(payload.get("title") or "").strip()
    if not title:
        raise ProposalError("Argument title is required.", 400)
    if len(title) > 300:
        raise ProposalError("Argument title must be 300 characters or fewer.", 400)

    body = str(payload.get("body") if payload.get("body") is not None else payload.get("text") or "").strip()

    side = str(payload.get("side") or Argument.Side.OURS).strip()
    if side not in Argument.Side.values:
        raise ProposalError(f"Invalid side {side!r}; expected one of {', '.join(Argument.Side.values)}.", 400)

    status = str(payload.get("status") or Argument.Status.DRAFT).strip()
    if status not in Argument.Status.values:
        raise ProposalError(f"Invalid status {status!r}; expected one of {', '.join(Argument.Status.values)}.", 400)

    return {
        "claim_local_id": claim_local_id,
        "title": title,
        "body": body,
        "side": side,
        "status": status,
    }


def _accept_argument(user, proceeding: Proceeding, payload: dict[str, Any]) -> tuple[str, str, dict[str, Any]]:
    claim = ClaimIssue.objects.filter(proceeding=proceeding, local_id=payload["claim_local_id"]).first()
    if claim is None:
        raise ProposalError(f"Claim {payload['claim_local_id']!r} not found in proceeding {proceeding.code}.", 404)
    try:
        arg = argument_services.create_argument(
            proceeding=proceeding,
            claim=claim,
            user=user,
            data={
                "title": payload["title"],
                "text": payload.get("body") or "",
                "side": payload.get("side") or Argument.Side.OURS,
                "status": payload.get("status") or Argument.Status.DRAFT,
            },
        )
    except argument_services.UseError as exc:
        raise ProposalError(str(exc), exc.status) from exc

    return (
        "arguments.Argument",
        str(arg.id),
        {"id": arg.id, "claim_local_id": claim.local_id, "title": arg.title, "side": arg.side},
    )


def _validate_evidence_use(
    user, proceeding: Proceeding, payload: dict[str, Any], *, destination=policy.LOCAL_AI, privilege_override=None
) -> dict[str, Any]:
    if isinstance(payload, evidence_link_proposals.BasisPayload):
        return dict(payload)
    if evidence_link_proposals.MARKER in payload or payload.get("proposition_id"):
        raise ProposalError("Create a proposition proposal through the exact-passage linking service.", 400)
    claim_local_id = str(payload.get("claim_local_id") or "").strip()
    if not claim_local_id:
        raise ProposalError("claim_local_id is required.", 400)
    if not ClaimIssue.objects.filter(proceeding=proceeding, local_id=claim_local_id).exists():
        raise ProposalError(f"Claim {claim_local_id!r} not found in proceeding {proceeding.code}.", 404)

    anchor = check_anchor_permitted(
        user, proceeding, payload.get("anchor_id"), destination=destination, privilege_override=privilege_override
    )

    # Same passage identity as create_use, including equivalent selections with different anchor ids.
    if anchor.segments and anchor.kind in (Anchor.Kind.TEXT, Anchor.Kind.REGION) and argument_services.visible_uses(
        proceeding, claim__local_id=claim_local_id, anchor__version_id=anchor.version_id,
        anchor__kind=anchor.kind, anchor__segments=anchor.segments, anchor__description=anchor.description,
    ):
        raise ProposalError("This passage is already linked to that target.", 409)

    role = str(payload.get("role") or payload.get("direction") or EvidenceUse.Direction.SUPPORTS).strip()
    if role not in EvidenceUse.Direction.values:
        raise ProposalError(
            f"Invalid role {role!r}; expected one of {', '.join(EvidenceUse.Direction.values)}.", 400
        )

    note = str(payload.get("note") if payload.get("note") is not None else payload.get("explanation") or "").strip()

    return {
        "claim_local_id": claim_local_id,
        "anchor_id": anchor.id,
        "role": role,
        "note": note,
    }


def _accept_evidence_use(user, proceeding: Proceeding, payload: dict[str, Any]) -> tuple[str, str, dict[str, Any]]:
    claim = ClaimIssue.objects.filter(proceeding=proceeding, local_id=payload["claim_local_id"]).first()
    if claim is None:
        raise ProposalError(f"Claim {payload['claim_local_id']!r} not found in proceeding {proceeding.code}.", 404)
    anchor = check_anchor_permitted(user, proceeding, payload["anchor_id"], destination=policy.UI)
    try:
        use = argument_services.create_use(
            proceeding=proceeding,
            claim=claim,
            anchor=anchor,
            direction=payload.get("role") or EvidenceUse.Direction.SUPPORTS,
            explanation=payload.get("note") or "",
            user=user,
        )
    except argument_services.UseError as exc:
        raise ProposalError(str(exc), exc.status) from exc

    return (
        "arguments.EvidenceUse",
        str(use.id),
        {"id": use.id, "claim_local_id": claim.local_id, "anchor_id": anchor.id, "direction": use.direction},
    )


def register_legal_proposal_handlers() -> None:
    register_proposal_handler(
        Proposal.Kind.ARGUMENT,
        validate=_validate_argument,
        accept=_accept_argument,
    )
    register_proposal_handler(
        Proposal.Kind.EVIDENCE_USE,
        validate=_validate_evidence_use,
        accept=_accept_evidence_use,
        accept_review=evidence_link_proposals.accept_review,
        render_review=evidence_link_proposals.render_review,
        resolve_review_result=evidence_link_proposals.resolve_review_result,
        prepare_reviews=evidence_link_proposals.prepare_reviews,
    )
