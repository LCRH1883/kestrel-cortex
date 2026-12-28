"""The kinds core itself offers: claim, position, comment, tag, draft and snippet."""

from __future__ import annotations

from typing import Any

from django.db.models import Max

from caseorg_core.ai.models import Proposal, Snippet
from caseorg_core.ai.services import snippets as snippet_service
from caseorg_core.cases.models import ClaimIssue, Position, Proceeding, ProceedingParty
from caseorg_core.citations.models import SourceComment
from caseorg_core.drafts import ai_edits as draft_edits
from caseorg_core.drafts import services as draft_services
from caseorg_core.drafts.models import WorkingDocument
from caseorg_core.review import policy
from caseorg_core.review.models import ItemTag, Tag

from .proposal_registry import ProposalError, register_proposal_handler
from .proposal_checks import check_anchor_permitted, check_item_permitted


# ------------------------------------------------------------------ built-in core handlers


def _next_claim_local_id(proceeding: Proceeding) -> str:
    existing = set(ClaimIssue.objects.filter(proceeding=proceeding).values_list("local_id", flat=True))
    n = 1
    while f"P{n}" in existing:
        n += 1
    return f"P{n}"


def _validate_claim(user, proceeding: Proceeding, payload: dict[str, Any], **_) -> dict[str, Any]:
    title = str(payload.get("title") or "").strip()
    if not title:
        raise ProposalError("Claim title is required.", 400)
    if len(title) > 300:
        raise ProposalError("Claim title must be 300 characters or fewer.", 400)

    local_id = str(payload.get("local_id") or "").strip()
    if len(local_id) > 20:
        raise ProposalError("local_id must be 20 characters or fewer.", 400)
    if local_id and ClaimIssue.objects.filter(proceeding=proceeding, local_id=local_id).exists():
        raise ProposalError(f"Claim local_id {local_id!r} already exists in {proceeding.code}.", 409)

    status = str(payload.get("status") or ClaimIssue.Status.OPEN).strip()
    if status not in ClaimIssue.Status.values:
        raise ProposalError(f"Invalid claim status: {status!r}.", 400)

    summary = str(payload.get("summary") or "").strip()
    claim_type = str(payload.get("claim_type") or "claim").strip()[:40]
    return {
        "title": title,
        "local_id": local_id,
        "summary": summary,
        "claim_type": claim_type,
        "status": status,
    }


def _accept_claim(user, proceeding: Proceeding, payload: dict[str, Any]) -> tuple[str, str, dict[str, Any]]:
    local_id = payload.get("local_id") or _next_claim_local_id(proceeding)
    if ClaimIssue.objects.filter(proceeding=proceeding, local_id=local_id).exists():
        raise ProposalError(f"Claim local_id {local_id!r} already exists in {proceeding.code}.", 409)
    max_order = ClaimIssue.objects.filter(proceeding=proceeding).aggregate(m=Max("order")).get("m") or 0
    obj = ClaimIssue.objects.create(
        proceeding=proceeding,
        local_id=local_id,
        title=payload["title"],
        notes=payload.get("summary") or "",
        status=payload.get("status") or ClaimIssue.Status.OPEN,
        order=max_order + 1,
    )
    return (
        "cases.ClaimIssue",
        str(obj.id),
        {"id": obj.id, "local_id": obj.local_id, "title": obj.title, "status": obj.status},
    )


def _resolve_proceeding_party(proceeding: Proceeding, payload: dict[str, Any]) -> ProceedingParty:
    qs = ProceedingParty.objects.filter(proceeding=proceeding).select_related("party")
    party_id = payload.get("party_id")
    if party_id is not None and str(party_id).strip() != "":
        try:
            pid = int(party_id)
        except (TypeError, ValueError) as exc:
            raise ProposalError("party_id must be an integer.", 400) from exc
        pp = qs.filter(pk=pid).first() or qs.filter(party_id=pid).first()
        if pp is None:
            raise ProposalError(f"Party {pid} was not found in proceeding {proceeding.code}.", 404)
        return pp

    party_name = str(payload.get("party_name") or "").strip()
    if not party_name:
        raise ProposalError("party_name or party_id is required.", 400)
    matches = [pp for pp in qs if party_name.casefold() in {pp.party.display_name.casefold(), pp.party.name.casefold()}]
    if len(matches) == 1:
        return matches[0]
    if matches:
        raise ProposalError("More than one party matches that name. Specify the party id.", 400)
    raise ProposalError(f"Party {party_name!r} was not found in proceeding {proceeding.code}.", 404)


def _validate_position(user, proceeding: Proceeding, payload: dict[str, Any], **_) -> dict[str, Any]:
    claim_local_id = str(payload.get("claim_local_id") or "").strip()
    if not claim_local_id:
        raise ProposalError("claim_local_id is required.", 400)
    if not ClaimIssue.objects.filter(proceeding=proceeding, local_id=claim_local_id).exists():
        raise ProposalError(f"Claim {claim_local_id!r} not found in proceeding {proceeding.code}.", 404)

    proc_party = _resolve_proceeding_party(proceeding, payload)

    stance = str(payload.get("stance") or "").strip()
    if stance not in Position.Stance.values:
        raise ProposalError(f"Invalid stance {stance!r}; expected one of {', '.join(Position.Stance.values)}.", 400)

    text = str(payload.get("text") or "").strip()
    if not text:
        raise ProposalError("Position text is required.", 400)

    return {
        "claim_local_id": claim_local_id,
        "party_id": proc_party.id,
        "party_name": proc_party.party.display_name,
        "stance": stance,
        "text": text,
    }


def _accept_position(user, proceeding: Proceeding, payload: dict[str, Any]) -> tuple[str, str, dict[str, Any]]:
    claim = ClaimIssue.objects.filter(proceeding=proceeding, local_id=payload["claim_local_id"]).first()
    if claim is None:
        raise ProposalError(f"Claim {payload['claim_local_id']!r} not found in proceeding {proceeding.code}.", 404)
    proc_party = _resolve_proceeding_party(proceeding, payload)
    obj, _ = Position.objects.update_or_create(
        claim=claim,
        party=proc_party,
        defaults={"stance": payload["stance"], "summary": payload["text"]},
    )
    return (
        "cases.Position",
        str(obj.id),
        {
            "id": obj.id,
            "claim_local_id": claim.local_id,
            "party_name": proc_party.party.display_name,
            "stance": obj.stance,
        },
    )


def _validate_comment(
    user, proceeding: Proceeding, payload: dict[str, Any], *, destination=policy.LOCAL_AI, privilege_override=None
) -> dict[str, Any]:
    anchor = check_anchor_permitted(
        user, proceeding, payload.get("anchor_id"), destination=destination, privilege_override=privilege_override
    )
    body = str(payload.get("body") or "").strip()
    if not body:
        raise ProposalError("Comment body is required.", 400)
    category = str(payload.get("category") or SourceComment.Category.NOTE).strip()
    if category not in SourceComment.Category.values:
        raise ProposalError(f"Invalid comment category: {category!r}.", 400)
    return {"anchor_id": anchor.id, "body": body, "category": category}


def _accept_comment(user, proceeding: Proceeding, payload: dict[str, Any]) -> tuple[str, str, dict[str, Any]]:
    anchor = check_anchor_permitted(user, proceeding, payload["anchor_id"], destination=policy.UI)
    obj = SourceComment.objects.create(
        proceeding=proceeding,
        anchor=anchor,
        body=payload["body"],
        category=payload.get("category") or SourceComment.Category.NOTE,
        created_by=user,
    )
    return (
        "citations.SourceComment",
        str(obj.id),
        {"id": obj.id, "anchor_id": anchor.id, "category": obj.category,
         "label": anchor.version.evidence_item.label, "version": anchor.version.number, "page": anchor.page_start},
    )


def _validate_tag(
    user, proceeding: Proceeding, payload: dict[str, Any], *, destination=policy.LOCAL_AI, privilege_override=None
) -> dict[str, Any]:
    item = check_item_permitted(
        user, proceeding, payload.get("label") or "", destination=destination, privilege_override=privilege_override
    )
    tag_name = str(payload.get("tag_name") or "").strip()
    if not tag_name:
        raise ProposalError("tag_name is required.", 400)
    if len(tag_name) > 60:
        raise ProposalError("tag_name must be 60 characters or fewer.", 400)
    return {"label": item.label, "tag_name": tag_name}


def _accept_tag(user, proceeding: Proceeding, payload: dict[str, Any]) -> tuple[str, str, dict[str, Any]]:
    item = check_item_permitted(user, proceeding, payload["label"], destination=policy.UI)
    tag, _ = Tag.objects.get_or_create(name=payload["tag_name"])
    item_tag, _ = ItemTag.objects.get_or_create(
        item=item,
        tag=tag,
        proceeding=proceeding,
        defaults={"added_by": user},
    )
    return (
        "review.ItemTag",
        str(item_tag.id),
        {"id": item_tag.id, "label": item.label, "tag_name": tag.name},
    )


def _validate_draft(user, proceeding: Proceeding, payload: dict[str, Any], **_) -> dict[str, Any]:
    title = str(payload.get("title") or "").strip()
    if not title:
        raise ProposalError("Draft title is required.", 400)
    if len(title) > 300:
        raise ProposalError("Draft title must be 300 characters or fewer.", 400)
    content = str(payload.get("content") or "").strip()
    if not content:
        raise ProposalError("Draft content is required.", 400)
    kind = str(payload.get("kind") or WorkingDocument.Kind.NOTE).strip()
    if kind not in WorkingDocument.Kind.values:
        raise ProposalError(f"Invalid draft kind: {kind!r}.", 400)
    return {"title": title, "content": content, "kind": kind}


def _accept_draft(user, proceeding: Proceeding, payload: dict[str, Any]) -> tuple[str, str, dict[str, Any]]:
    doc = draft_services.create_document(
        proceeding=proceeding,
        user=user,
        title=payload["title"],
        content=payload["content"],
        origin=WorkingDocument.Origin.BUILT,
        kind=payload.get("kind") or WorkingDocument.Kind.NOTE,
        derivation={"source": "ai_proposal"},
    )
    return (
        "drafts.WorkingDocument",
        str(doc.id),
        {"id": doc.id, "title": doc.title, "kind": doc.kind},
    )


def _validate_snippet(
    user, proceeding: Proceeding, payload: dict[str, Any], *, destination=policy.LOCAL_AI, privilege_override=None
) -> dict[str, Any]:
    title = str(payload.get("title") or "").strip()
    body = str(payload.get("body") or payload.get("explanation") or "").strip()
    if not title:
        raise ProposalError("Snippet title is required.", 400)
    if not body:
        raise ProposalError("Snippet body is required.", 400)

    raw_ids = payload.get("anchor_ids")
    if not isinstance(raw_ids, list) or not raw_ids:
        raise ProposalError("anchor_ids must be a non-empty list of anchor IDs.", 400)

    anchor_ids: list[int] = []
    for raw_id in raw_ids:
        anchor = check_anchor_permitted(
            user, proceeding, raw_id, destination=destination, privilege_override=privilege_override
        )
        if anchor.id not in anchor_ids:
            anchor_ids.append(anchor.id)

    kind = str(payload.get("kind") or Snippet.Kind.QUOTE).strip()
    if kind not in Snippet.Kind.values:
        raise ProposalError(f"Invalid snippet kind: {kind!r}.", 400)

    claim_local_id = str(payload.get("claim_local_id") or "").strip()
    if claim_local_id and not ClaimIssue.objects.filter(proceeding=proceeding, local_id=claim_local_id).exists():
        raise ProposalError(f"Claim {claim_local_id!r} not found in proceeding {proceeding.code}.", 404)

    raw_tags = payload.get("topic_tags") or []
    topic_tags = [str(t).strip()[:64] for t in raw_tags if str(t).strip()] if isinstance(raw_tags, list) else []

    return {
        "title": title[:300],
        "body": body,
        "anchor_ids": anchor_ids,
        "kind": kind,
        "topic_tags": topic_tags[:25],
        "claim_local_id": claim_local_id or None,
    }


def _accept_snippet(user, proceeding: Proceeding, payload: dict[str, Any]) -> tuple[str, str, dict[str, Any]]:
    for aid in payload["anchor_ids"]:
        check_anchor_permitted(user, proceeding, aid, destination=policy.UI)

    explanation = payload["body"]
    if payload["title"] and payload["title"] not in explanation:
        explanation = f"{payload['title']}\n\n{explanation}"

    try:
        snippet, _ = snippet_service.propose_snippet(
            user,
            proceeding,
            anchor_ids=payload["anchor_ids"],
            kind=payload.get("kind") or Snippet.Kind.QUOTE,
            explanation=explanation,
            topic_tags=payload.get("topic_tags") or [],
            claim_local_id=payload.get("claim_local_id"),
            destination=policy.UI,
        )
        snippet = snippet_service.review_snippet(
            user,
            proceeding,
            snippet.id,
            status=Snippet.Status.APPROVED,
            note="Accepted from AI proposal",
        )
    except snippet_service.SnippetError as exc:
        raise ProposalError(str(exc), exc.status) from exc

    return (
        "ai.Snippet",
        str(snippet.id),
        {"id": snippet.id, "status": snippet.status, "title": payload["title"]},
    )


def _register_builtin_handlers() -> None:
    register_proposal_handler(Proposal.Kind.CLAIM, validate=_validate_claim, accept=_accept_claim)
    register_proposal_handler(Proposal.Kind.POSITION, validate=_validate_position, accept=_accept_position)
    register_proposal_handler(Proposal.Kind.COMMENT, validate=_validate_comment, accept=_accept_comment)
    register_proposal_handler(Proposal.Kind.TAG, validate=_validate_tag, accept=_accept_tag)
    register_proposal_handler(Proposal.Kind.DRAFT, validate=_validate_draft, accept=_accept_draft)
    register_proposal_handler(Proposal.Kind.SNIPPET, validate=_validate_snippet, accept=_accept_snippet)
    register_proposal_handler(Proposal.Kind.DRAFT_EDITS, validate=draft_edits.validate, accept=draft_edits.accept)
