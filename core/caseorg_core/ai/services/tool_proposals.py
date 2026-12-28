"""The ``propose_*`` tools: each saves a pending proposal for a person to review. Import from ``tools.py``."""

from __future__ import annotations

from typing import Any

from caseorg_core.cases.models import Proceeding

from caseorg_core.ai.services import proposals as proposal_service


def _make_proposal_response(
    *,
    kind: str,
    title: str,
    payload: dict[str, Any],
    args: dict[str, Any],
    user,
    proceeding: Proceeding,
    destination: str,
    provider_name: str = "",
    model_id: str = "",
    privilege_override=None,
    agent_run=None,
    **_,
) -> dict[str, Any]:
    try:
        proposal = proposal_service.create_proposal(
            user,
            proceeding,
            kind=kind,
            title=title,
            payload=payload,
            rationale=str(args.get("rationale") or ""),
            citations=args.get("citations") if isinstance(args.get("citations"), list) else None,
            run=agent_run,
            provider_name=provider_name,
            model_id=model_id,
            destination=destination,
            privilege_override=privilege_override,
        )
    except proposal_service.ProposalError as exc:
        return {"error": str(exc), "status": exc.status}
    return {
        "proposal_id": proposal.id,
        "status": proposal.status,
        "kind": proposal.kind,
        "title": proposal.title,
        "note": "Saved as a pending proposal for human review; no case record was changed yet.",
    }


def _tool_propose_claim(args: dict, **ctx) -> dict[str, Any]:
    title = str(args.get("title") or "").strip()
    payload = {
        "title": title,
        "local_id": args.get("local_id") or "",
        "summary": args.get("summary") or "",
        "claim_type": args.get("claim_type") or "claim",
    }
    return _make_proposal_response(kind="claim", title=title, payload=payload, args=args, **ctx)


def _tool_propose_position(args: dict, **ctx) -> dict[str, Any]:
    claim_id = str(args.get("claim_local_id") or "").strip()
    party = str(args.get("party_name") or args.get("party_id") or "").strip()
    stance = str(args.get("stance") or "").strip()
    title = f"{party} {stance} {claim_id}".strip() or f"Position on {claim_id}"
    payload = {
        "claim_local_id": claim_id,
        "party_name": args.get("party_name") or "",
        "party_id": args.get("party_id"),
        "stance": stance,
        "text": args.get("text") or "",
    }
    return _make_proposal_response(kind="position", title=title, payload=payload, args=args, **ctx)


def _tool_propose_argument(args: dict, **ctx) -> dict[str, Any]:
    title = str(args.get("title") or "").strip()
    payload = {
        "claim_local_id": args.get("claim_local_id") or "",
        "title": title,
        "body": args.get("body") or "",
        "side": args.get("side") or "ours",
        "status": args.get("status") or "draft",
    }
    return _make_proposal_response(kind="argument", title=title, payload=payload, args=args, **ctx)


def _tool_propose_evidence_use(args: dict, **ctx) -> dict[str, Any]:
    claim_id = str(args.get("claim_local_id") or "").strip()
    role = str(args.get("role") or "supports").strip()
    anchor_id = args.get("anchor_id")
    title = f"Anchor #{anchor_id} {role} {claim_id}".strip()
    payload = {
        "claim_local_id": claim_id,
        "anchor_id": anchor_id,
        "role": role,
        "note": args.get("note") or "",
    }
    return _make_proposal_response(kind="evidence_use", title=title, payload=payload, args=args, **ctx)


def _tool_propose_comment(args: dict, **ctx) -> dict[str, Any]:
    body = str(args.get("body") or "").strip()
    title = str(args.get("title") or "").strip() or (body[:80] if body else f"Comment on anchor #{args.get('anchor_id')}")
    payload = {
        "anchor_id": args.get("anchor_id"),
        "body": body,
        "category": args.get("category") or "note",
    }
    return _make_proposal_response(kind="comment", title=title, payload=payload, args=args, **ctx)


def _tool_propose_tag(args: dict, **ctx) -> dict[str, Any]:
    label = str(args.get("label") or "").strip()
    tag_name = str(args.get("tag_name") or "").strip()
    title = f"Tag {label} with {tag_name}".strip()
    payload = {"label": label, "tag_name": tag_name}
    return _make_proposal_response(kind="tag", title=title, payload=payload, args=args, **ctx)


def _tool_propose_draft(args: dict, **ctx) -> dict[str, Any]:
    title = str(args.get("title") or "").strip()
    payload = {
        "title": title,
        "content": args.get("content") or "",
        "kind": args.get("kind") or "note",
    }
    return _make_proposal_response(kind="draft", title=title, payload=payload, args=args, **ctx)


def _tool_propose_snippet(args: dict, **ctx) -> dict[str, Any]:
    body = str(args.get("body") or args.get("explanation") or "").strip()
    title = str(args.get("title") or "").strip() or (body[:80] if body else "")
    payload = {
        "title": title,
        "body": body,
        "anchor_ids": args.get("anchor_ids") or [],
        "kind": args.get("kind") or "quote",
        "topic_tags": args.get("topic_tags") if isinstance(args.get("topic_tags"), list) else [],
        "claim_local_id": args.get("claim_local_id") or "",
    }
    return _make_proposal_response(kind="snippet", title=title, payload=payload, args=args, **ctx)


def _tool_propose_task(args: dict, **ctx) -> dict[str, Any]:
    payload = {key: args[key] for key in ("description", "due_date", "priority") if key in args}
    return _make_proposal_response(kind="task", title=args.get("title"), payload=payload, args=args, **ctx)


def _tool_propose_event(args: dict, **ctx) -> dict[str, Any]:
    payload = {key: args[key] for key in ("description", "date_start", "anchor_id") if key in args}
    return _make_proposal_response(kind="event", title=args.get("title"), payload=payload, args=args, **ctx)
