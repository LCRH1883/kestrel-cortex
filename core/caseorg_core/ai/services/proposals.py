"""Agent proposal framework: plugin handler registry, policy-checked creation, and transactional accept/reject.

AI agents NEVER write directly to case records, court filings, binders, or the evidence vault.
Every write tool creates a ``Proposal(status='pending')`` which only mutates domain tables when an
authenticated human explicitly accepts it through ``accept_proposal`` (re-checking ``review.policy``
at accept time).

Product modules (such as ``caseorg_legal.arguments``) register their own kinds via
``register_proposal_handler(kind, validate=..., accept=...)`` so ``core/`` never imports ``modules/``.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from django.db import transaction
from django.db.models import Max
from django.utils import timezone

from caseorg_core import audit
from caseorg_core.ai.models import AgentEvent, AgentRun, Proposal, Snippet
from caseorg_core.ai.services import agent_runner, scope as ai_scope, snippets as snippet_service
from caseorg_core.audit import actions
from caseorg_core.cases.models import ClaimIssue, Position, Proceeding, ProceedingParty
from caseorg_core.citations.models import Anchor, SourceComment
from caseorg_core.documents.models import DocumentVersion, EvidenceItem
from caseorg_core.drafts import services as draft_services
from caseorg_core.drafts.models import WorkingDocument
from caseorg_core.review import policy
from caseorg_core.review.models import ItemTag, Tag


class ProposalError(Exception):
    """Validation, policy, or lifecycle error for an AI proposal."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


ValidateFn = Callable[..., dict[str, Any]]
AcceptFn = Callable[..., tuple[str, str, dict[str, Any]]]


@dataclass(frozen=True)
class ProposalHandler:
    kind: str
    validate: ValidateFn
    accept: AcceptFn


_HANDLERS: dict[str, ProposalHandler] = {}


def register_proposal_handler(kind: str, *, validate: ValidateFn, accept: AcceptFn) -> None:
    """Register a validate + accept handler for a proposal kind."""
    _HANDLERS[kind] = ProposalHandler(kind=kind, validate=validate, accept=accept)


def get_proposal_handler(kind: str) -> ProposalHandler | None:
    return _HANDLERS.get(kind)


def registered_proposal_kinds() -> tuple[str, ...]:
    return tuple(_HANDLERS.keys())


# ------------------------------------------------------------------ shared policy checks


def check_anchor_permitted(
    user,
    proceeding: Proceeding,
    anchor_id: Any,
    *,
    destination: str = policy.LOCAL_AI,
    privilege_override=None,
) -> Anchor:
    """Resolve ``anchor_id`` and enforce ``review.policy`` + message-mark guard."""
    try:
        aid = int(anchor_id)
    except (TypeError, ValueError) as exc:
        raise ProposalError("anchor_id must be an integer.", 400) from exc

    anchor = Anchor.objects.select_related("version__evidence_item").filter(pk=aid).first()
    if anchor is None:
        raise ProposalError(f"Anchor {aid} was not found.", 404)

    decision = ai_scope.decide_version(
        user, anchor.version, proceeding, destination=destination, privilege_override=privilege_override
    )
    if not decision.allowed:
        raise ProposalError(
            f"Anchor {aid} is not permitted for destination {destination!r} ({decision.reason_code}).",
            403,
        )
    if policy.anchor_blocked(anchor, destination):
        raise ProposalError(
            f"Anchor {aid} is not permitted for destination {destination!r} ({policy.MESSAGE_MARKED}).",
            403,
        )
    return anchor


def check_item_permitted(
    user,
    proceeding: Proceeding,
    label: str,
    *,
    destination: str = policy.LOCAL_AI,
    privilege_override=None,
) -> EvidenceItem:
    """Resolve an evidence label and enforce ``review.policy``."""
    clean_label = str(label or "").strip()
    if not clean_label:
        raise ProposalError("label is required.", 400)
    item = EvidenceItem.objects.filter(label=clean_label).first()
    if item is None:
        raise ProposalError(f"Evidence item {clean_label!r} was not found.", 404)
    decision = ai_scope.decide_item(
        user, item, proceeding, destination=destination, privilege_override=privilege_override
    )
    if not decision.allowed:
        raise ProposalError(
            f"Evidence item {clean_label!r} is not permitted for destination {destination!r} ({decision.reason_code}).",
            403,
        )
    return item


def _validate_citations(
    user,
    proceeding: Proceeding,
    citations: list[dict[str, Any]] | None,
    *,
    destination: str,
    privilege_override=None,
) -> list[dict[str, Any]]:
    if not citations:
        return []
    if not isinstance(citations, list):
        raise ProposalError("citations must be a list of source reference objects.", 400)

    cleaned: list[dict[str, Any]] = []
    for raw in citations[:25]:
        if not isinstance(raw, dict):
            raise ProposalError("Each citation must be an object.", 400)
        entry: dict[str, Any] = {}
        anchor_id = raw.get("anchor_id")
        if anchor_id is not None:
            anchor = check_anchor_permitted(
                user, proceeding, anchor_id, destination=destination, privilege_override=privilege_override
            )
            entry["anchor_id"] = anchor.id
            entry["label"] = anchor.version.evidence_item.label
            entry["version"] = anchor.version.number
            entry["page"] = raw.get("page") or anchor.page_start
            entry["quote"] = str(raw.get("quote") or anchor.quote or "")[:500]
            cleaned.append(entry)
            continue

        label = str(raw.get("label") or "").strip()
        if label:
            ver_raw = raw.get("version")
            if ver_raw is not None:
                try:
                    ver_num = int(ver_raw)
                except (TypeError, ValueError) as exc:
                    raise ProposalError("Citation version must be an integer.", 400) from exc
                version = (
                    DocumentVersion.objects.select_related("evidence_item")
                    .filter(evidence_item__label=label, number=ver_num)
                    .first()
                )
                if version is None:
                    raise ProposalError(f"Citation source {label} v{ver_num} not found.", 404)
                decision = ai_scope.decide_version(
                    user, version, proceeding, destination=destination, privilege_override=privilege_override
                )
                if not decision.allowed:
                    raise ProposalError(
                        f"Citation source {label} v{ver_num} is not permitted ({decision.reason_code}).",
                        403,
                    )
                entry["label"] = label
                entry["version"] = ver_num
            else:
                check_item_permitted(
                    user, proceeding, label, destination=destination, privilege_override=privilege_override
                )
                entry["label"] = label
            if raw.get("page") is not None:
                entry["page"] = raw.get("page")
            if raw.get("quote"):
                entry["quote"] = str(raw.get("quote"))[:500]
            cleaned.append(entry)
    return cleaned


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
    for pp in qs:
        if pp.party.display_name.casefold() == party_name.casefold():
            return pp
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
        {"id": obj.id, "anchor_id": anchor.id, "category": obj.category},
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


_register_builtin_handlers()


# ------------------------------------------------------------------ lifecycle


def create_proposal(
    user,
    proceeding: Proceeding,
    *,
    kind: str,
    title: str,
    payload: dict[str, Any],
    rationale: str = "",
    citations: list[dict[str, Any]] | None = None,
    run: AgentRun | None = None,
    provider_name: str = "",
    model_id: str = "",
    destination: str = policy.LOCAL_AI,
    privilege_override=None,
) -> Proposal:
    """Validate and persist a pending Proposal; never mutates real case records."""
    handler = get_proposal_handler(kind)
    if handler is None:
        raise ProposalError(f"Unsupported proposal kind: {kind!r}.", 400)

    clean_title = str(title or "").strip()[:300]
    if not clean_title:
        raise ProposalError("Proposal title is required.", 400)

    if not isinstance(payload, dict):
        raise ProposalError("Proposal payload must be a JSON object.", 400)

    validated_payload = handler.validate(
        user,
        proceeding,
        payload,
        destination=destination,
        privilege_override=privilege_override,
    )
    cleaned_citations = _validate_citations(
        user,
        proceeding,
        citations,
        destination=destination,
        privilege_override=privilege_override,
    )

    with transaction.atomic():
        proposal = Proposal.objects.create(
            proceeding=proceeding,
            run=run,
            kind=kind,
            status=Proposal.Status.PENDING,
            title=clean_title,
            rationale=str(rationale or "").strip(),
            payload=validated_payload,
            citations=cleaned_citations,
            provider_name=str(provider_name or "").strip()[:120],
            model_id=str(model_id or "").strip()[:200],
            created_by=user,
        )
        if run is not None:
            agent_runner.append_event(
                run,
                AgentEvent.Kind.PROPOSAL,
                summary=f"Proposed {kind}: {clean_title}",
                payload={"proposal_id": proposal.id, "kind": kind, "title": clean_title},
            )

    audit.record(
        user,
        actions.AI_PROPOSAL_CREATED,
        proceeding=proceeding,
        target=("ai proposal", proposal.id, f"{kind}: {clean_title}"),
        detail={
            "kind": kind,
            "run_id": run.run_id if run is not None else "",
            "provider_name": proposal.provider_name,
            "model_id": proposal.model_id,
        },
    )
    return proposal


def accept_proposal(
    proposal: Proposal,
    user,
    *,
    edited_payload: dict[str, Any] | None = None,
    edited_title: str | None = None,
    review_notes: str = "",
) -> tuple[Proposal, dict[str, Any]]:
    """Explicitly accept a pending Proposal, re-checking policy and invoking its domain service."""
    with transaction.atomic():
        locked = (
            Proposal.objects.select_for_update(of=("self",))
            .select_related("proceeding", "run", "created_by", "reviewed_by")
            .get(pk=proposal.pk)
        )
        if locked.status != Proposal.Status.PENDING:
            raise ProposalError(f"Proposal #{locked.id} is already {locked.status}.", 409)

        handler = get_proposal_handler(locked.kind)
        if handler is None:
            raise ProposalError(f"No handler registered for proposal kind {locked.kind!r}.", 400)

        effective_title = (
            str(edited_title).strip()[:300] if edited_title is not None else locked.title
        )
        if not effective_title:
            raise ProposalError("Proposal title cannot be empty.", 400)

        raw_payload = edited_payload if edited_payload is not None else (locked.payload or {})
        if not isinstance(raw_payload, dict):
            raise ProposalError("Proposal payload must be a JSON object.", 400)

        # Re-validate against UI policy at accept time (catches post-proposal revocations or sealings).
        effective_payload = handler.validate(
            user,
            locked.proceeding,
            raw_payload,
            destination=policy.UI,
            privilege_override=None,
        )

        obj_type, obj_id, created_summary = handler.accept(user, locked.proceeding, effective_payload)

        locked.title = effective_title
        locked.payload = effective_payload
        locked.status = Proposal.Status.ACCEPTED
        locked.reviewed_by = user
        locked.reviewed_at = timezone.now()
        locked.review_notes = str(review_notes or "").strip()
        locked.created_object_type = obj_type
        locked.created_object_id = str(obj_id)
        locked.save(
            update_fields=[
                "title",
                "payload",
                "status",
                "reviewed_by",
                "reviewed_at",
                "review_notes",
                "created_object_type",
                "created_object_id",
                "updated_at",
            ]
        )

    audit.record(
        user,
        actions.AI_PROPOSAL_ACCEPTED,
        proceeding=locked.proceeding,
        target=("ai proposal", locked.id, f"{locked.kind}: {locked.title}"),
        detail={
            "kind": locked.kind,
            "created_object_type": locked.created_object_type,
            "created_object_id": locked.created_object_id,
            "review_notes": locked.review_notes[:300],
        },
    )
    return locked, created_summary


def reject_proposal(proposal: Proposal, user, *, review_notes: str = "") -> Proposal:
    """Explicitly reject a pending Proposal without touching any domain record."""
    with transaction.atomic():
        locked = (
            Proposal.objects.select_for_update(of=("self",))
            .select_related("proceeding", "run", "created_by", "reviewed_by")
            .get(pk=proposal.pk)
        )
        if locked.status != Proposal.Status.PENDING:
            raise ProposalError(f"Proposal #{locked.id} is already {locked.status}.", 409)

        locked.status = Proposal.Status.REJECTED
        locked.reviewed_by = user
        locked.reviewed_at = timezone.now()
        locked.review_notes = str(review_notes or "").strip()
        locked.save(update_fields=["status", "reviewed_by", "reviewed_at", "review_notes", "updated_at"])

    audit.record(
        user,
        actions.AI_PROPOSAL_REJECTED,
        proceeding=locked.proceeding,
        target=("ai proposal", locked.id, f"{locked.kind}: {locked.title}"),
        detail={"kind": locked.kind, "review_notes": locked.review_notes[:300]},
    )
    return locked


def serialize_proposal(user, proposal: Proposal, *, destination: str = policy.UI) -> dict[str, Any]:
    filtered_citations = ai_scope.filter_citations(
        user, proposal.proceeding, list(proposal.citations or []), destination=destination
    )
    return {
        "id": proposal.id,
        "proceeding": proposal.proceeding.code,
        "run_id": proposal.run.run_id if proposal.run_id else None,
        "kind": proposal.kind,
        "kind_label": proposal.get_kind_display(),
        "status": proposal.status,
        "title": proposal.title,
        "rationale": proposal.rationale,
        "payload": proposal.payload or {},
        "citations": filtered_citations,
        "provider_name": proposal.provider_name,
        "model_id": proposal.model_id,
        "created_by": proposal.created_by.username,
        "reviewed_by": proposal.reviewed_by.username if proposal.reviewed_by_id else None,
        "review_notes": proposal.review_notes,
        "created_object_type": proposal.created_object_type,
        "created_object_id": proposal.created_object_id,
        "reviewed_at": proposal.reviewed_at.isoformat() if proposal.reviewed_at else None,
        "created_at": proposal.created_at.isoformat(),
        "updated_at": proposal.updated_at.isoformat(),
    }


def list_proposals(
    user,
    proceeding: Proceeding,
    *,
    status: str | None = None,
    kind: str | None = None,
    run_id: str | None = None,
) -> list[dict[str, Any]]:
    qs = Proposal.objects.filter(proceeding=proceeding).select_related(
        "proceeding", "run", "created_by", "reviewed_by"
    )
    if status and status != "all":
        qs = qs.filter(status=status)
    if kind and kind != "all":
        qs = qs.filter(kind=kind)
    if run_id:
        qs = qs.filter(run__run_id=run_id)
    return [serialize_proposal(user, p, destination=policy.UI) for p in qs[:200]]


def pending_proposal_count(proceeding: Proceeding) -> int:
    return Proposal.objects.filter(proceeding=proceeding, status=Proposal.Status.PENDING).count()
