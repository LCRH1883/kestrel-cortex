"""Agent proposal framework: plugin handler registry, policy-checked creation, and transactional accept/reject.

AI agents NEVER write directly to case records, court filings, binders, or the evidence vault.
Every write tool creates a ``Proposal(status='pending')`` which only mutates domain tables when an
authenticated human explicitly accepts it through ``accept_proposal`` (re-checking ``review.policy``
at accept time).

Product modules (such as ``caseorg_legal.arguments``) register their own kinds via
``register_proposal_handler(kind, validate=..., accept=...)`` so ``core/`` never imports ``modules/``.
"""

from __future__ import annotations

import json
from contextlib import nullcontext
from itertools import batched
from collections.abc import Iterable
from typing import Any
from uuid import UUID

from django.db import transaction
from django.utils import timezone

from caseorg_core import audit
from caseorg_core.ai.models import AgentEvent, AgentRun, Proposal
from caseorg_core.ai.services import agent_runner, left_out, scope as ai_scope
from caseorg_core.audit import actions
from caseorg_core.cases.models import Proceeding
from caseorg_core.drafts import ai_edits as draft_edits
from caseorg_core.review import policy
from caseorg_core.sync.identity import insert_with_uuid

from .proposal_registry import (  # noqa: F401
    _HANDLERS, AcceptFn, AcceptReviewFn, PrepareReviewsFn, ProposalError, ProposalHandler, RenderReviewFn,
    ResolveReviewResultFn, ValidateFn, _prepare_reviews, get_proposal_handler, register_proposal_handler,
    registered_proposal_kinds,
)
from .proposal_checks import (  # noqa: F401
    LABEL_WINDOW_CHARS, NOT_FOUND_MESSAGE, SOURCE_GONE, _REVIEW_BATCH, _label_window, _set_quote,
    _validate_citations, check_anchor_permitted, check_item_permitted, prime_review_memo, quote_not_found,
    review_batch, review_memo,
)
from .proposal_kinds import (  # noqa: F401
    _accept_claim, _accept_comment, _accept_draft, _accept_position, _accept_snippet, _accept_tag,
    _next_claim_local_id, _register_builtin_handlers, _resolve_proceeding_party, _validate_claim,
    _validate_comment, _validate_draft, _validate_position, _validate_snippet, _validate_tag,
)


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
    row_uuid: UUID | None = None,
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
    if kind == Proposal.Kind.EVENT:
        from .planning_proposals import event_anchor_id

        anchor_id = event_anchor_id(validated_payload)
        if anchor_id is None:
            raise ProposalError("The source passage is no longer available.", 409)
        citations = [{"anchor_id": anchor_id}]
    cleaned_citations = _validate_citations(
        user,
        proceeding,
        citations,
        destination=destination,
        privilege_override=privilege_override,
    )

    if kind == Proposal.Kind.COMMENT:
        anchor_id = validated_payload["anchor_id"]
        if not any(c.get("anchor_id") == anchor_id for c in cleaned_citations):
            cleaned_citations.extend(_validate_citations(
                user, proceeding, [{"anchor_id": anchor_id}], destination=destination,
                privilege_override=privilege_override,
            ))

    identity = insert_with_uuid(row_uuid) if row_uuid is not None else nullcontext()
    with transaction.atomic():
        with identity:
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


def _proposal_citations(proposal: Proposal) -> list[dict]:
    citations = proposal.citations or []
    if proposal.kind != Proposal.Kind.EVENT:
        return citations
    from .planning_proposals import event_anchor_id

    anchor_id = event_anchor_id(proposal.payload)
    if anchor_id is None or len(citations) != 1 or not isinstance(citations[0], dict):
        return []
    return [{**citations[0], "anchor_id": anchor_id}]


def accept_proposal(
    proposal: Proposal,
    user,
    *,
    edited_payload: dict[str, Any] | None = None,
    edited_title: str | None = None,
    review_notes: str = "",
    checks: Iterable[str] = (),
) -> tuple[Proposal, dict[str, Any]]:
    """Explicitly accept a pending Proposal, re-checking policy and invoking its domain service.

    ``checks``: codes of what the person was told to look at first (``suggestion_checks``), kept in the activity record."""
    with transaction.atomic():
        locked = (
            Proposal.objects.select_for_update(of=("self",))
            .select_related("proceeding", "run", "created_by", "reviewed_by")
            .get(pk=proposal.pk)
        )
        if locked.status != Proposal.Status.PENDING:
            raise ProposalError(f"Proposal #{locked.id} is already {locked.status}.", 409)

        # An edited payload cannot remove the original proposal's source requirements.
        citations = _proposal_citations(locked)
        if locked.kind == Proposal.Kind.EVENT and not citations:
            raise ProposalError("The source passage is no longer available.", 403)
        if quote_not_found(citations):
            raise ProposalError(NOT_FOUND_MESSAGE, 409)
        if len(ai_scope.filter_citations(user, locked.proceeding, citations)) != len(citations):
            raise ProposalError("A cited source is no longer available in this case.", 403)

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

        if locked.kind == Proposal.Kind.COMMENT and str(raw_payload.get("anchor_id")) != str(locked.payload.get("anchor_id")):
            raise ProposalError("The comment must stay with the original passage.", 409)
        if locked.kind == Proposal.Kind.EVENT and raw_payload.get("anchor_uuid") != locked.payload.get("anchor_uuid"):
            raise ProposalError("The event must stay with the original passage.", 409)
        if locked.kind == Proposal.Kind.REQUIREMENT and any(
            raw_payload.get(key) != locked.payload.get(key) for key in ("source_uuid", "words", "page")
        ):
            raise ProposalError("A requirement must stay with the document, page and words it was found in.", 409)
        if locked.kind == Proposal.Kind.PROOF_CONCERN and any(
            raw_payload.get(key) != locked.payload.get(key) for key in ("claim", "target")
        ):
            raise ProposalError("A proof concern must stay with the allegation and target that were checked.", 409)
        if locked.kind == Proposal.Kind.DRAFT_EDITS:
            if str(raw_payload.get("draft")) != str(locked.payload["draft"]):
                raise ProposalError("These edits belong to a different draft.", 409)
            if not locked.payload.get("revision"):
                raise ProposalError("The original draft revision is unknown. Ask for edits again.", 409)
            raw_payload = {**raw_payload, "revision": locked.payload["revision"]}

        review = handler.accept_review(user, locked, raw_payload) if handler.accept_review else None
        if review is not None:
            effective_payload, (obj_type, obj_id, created_summary), stored_summary = review
        else:
            # Re-validate against UI policy at accept time (catches post-proposal revocations or sealings).
            effective_payload = handler.validate(
                user,
                locked.proceeding,
                raw_payload,
                destination=policy.UI,
                privilege_override=None,
            )

            if handler.wants_title:
                obj_type, obj_id, created_summary = handler.accept(
                    user, locked.proceeding, effective_payload, title=effective_title,
                )
            else:
                obj_type, obj_id, created_summary = handler.accept(user, locked.proceeding, effective_payload)
            stored_summary = created_summary
            if locked.kind in (Proposal.Kind.TASK, Proposal.Kind.EVENT):
                stored_summary = {k: v for k, v in created_summary.items() if k != "id"}

        locked.title = effective_title
        locked.payload = effective_payload
        locked.status = Proposal.Status.ACCEPTED
        locked.reviewed_by = user
        locked.reviewed_at = timezone.now()
        locked.review_notes = str(review_notes or "").strip()
        locked.created_object_type = obj_type
        locked.created_object_id = str(obj_id)
        locked.created_summary = json.loads(json.dumps(stored_summary or {}, default=str))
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
                "created_summary",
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
            **({"checks": list(checks)} if checks else {}),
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

        handler = get_proposal_handler(locked.kind)
        if handler and handler.render_review:
            review = handler.render_review(user, locked, policy.UI)
            if review is not None and review[2]:
                raise ProposalError("The proposal is unavailable in this case.", 403)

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


def serialize_proposal(
    user, proposal: Proposal, *, destination: str = policy.UI, filtered_citations=None, draft_states=None,
    omit_unavailable_review: bool = False,
) -> dict[str, Any] | None:
    citations = _proposal_citations(proposal)
    if filtered_citations is None or proposal.kind == Proposal.Kind.EVENT:
        filtered_citations = ai_scope.filter_citations(
            user, proposal.proceeding, citations, destination=destination
        )
    hidden = len(filtered_citations) != len(citations) or (proposal.kind == Proposal.Kind.EVENT and not citations)
    blocked = ""
    payload = proposal.payload or {}
    handler = get_proposal_handler(proposal.kind)
    review = handler.render_review(user, proposal, destination) if handler and handler.render_review else None
    if review is not None:
        payload, filtered_citations, review_hidden, blocked = review
        if review_hidden and omit_unavailable_review:
            return None
        hidden = hidden or review_hidden
    if payload.get("left_out"):
        payload = {**payload, "left_out": left_out.shown(user, proposal.proceeding, payload["left_out"])}
    if proposal.kind == Proposal.Kind.DRAFT_EDITS:
        if draft_states is None:
            draft_states = draft_edits.review_states(user, proposal.proceeding, [proposal])
        withheld, blocked = draft_states[proposal.pk]
        hidden = hidden or withheld
    if hidden:
        blocked = SOURCE_GONE
    elif quote_not_found(proposal.citations):
        blocked = NOT_FOUND_MESSAGE
    object_id = proposal.created_object_id
    summary = proposal.created_summary or {}
    if not hidden and proposal.kind in (Proposal.Kind.TASK, Proposal.Kind.EVENT):
        from .planning_proposals import local_result

        object_id = local_result(proposal) if proposal.status == Proposal.Status.ACCEPTED else ""
        summary = {**summary, "id": int(object_id)} if object_id else {}
    if not hidden and review is not None and object_id and handler.resolve_review_result:
        object_id = handler.resolve_review_result(proposal)
    unread = {}
    if proposal.run_id and not hidden:  # an agent's suggestion: what its run was not given
        from .left_out_tools import of_run

        unread = review_memo(("run_left_out", proposal.run_id, user.pk), lambda: of_run(user, proposal.run))
    return {
        **unread,
        "id": proposal.id,
        "proceeding": proposal.proceeding.code,
        "run_id": proposal.run.run_id if proposal.run_id else None,
        "kind": proposal.kind,
        "kind_label": proposal.get_kind_display(),
        "status": proposal.status,
        "title": "Cited source no longer available" if hidden else proposal.title,
        "rationale": "" if hidden else proposal.rationale,
        "payload": {} if hidden else payload,
        "citations": [] if hidden else filtered_citations,
        "accept_blocked": blocked if proposal.status == Proposal.Status.PENDING else "",
        "provider_name": proposal.provider_name,
        "model_id": proposal.model_id,
        "created_by": proposal.created_by.username,
        "reviewed_by": proposal.reviewed_by.username if proposal.reviewed_by_id else None,
        "review_notes": "" if hidden else proposal.review_notes,
        "created_object_type": "" if hidden else proposal.created_object_type,
        "created_object_id": "" if hidden else object_id,
        "created_summary": {} if hidden else summary,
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
    exclude_status: str | None = None,
    limit: int | None = 200,
    proposal_ids=None,
) -> list[dict[str, Any]]:
    """Newest first, at most ``limit`` (None: all)."""
    qs = Proposal.objects.filter(proceeding=proceeding).select_related(
        "proceeding", "run", "created_by", "reviewed_by"
    )
    if status and status != "all":
        qs = qs.filter(status=status)
    if exclude_status:
        qs = qs.exclude(status=exclude_status)
    if kind and kind != "all":
        qs = qs.filter(kind=kind)
    if run_id:
        qs = qs.filter(run__run_id=run_id)
    if proposal_ids is not None:
        qs = qs.filter(pk__in=proposal_ids)
    if limit is not None and limit <= 0:
        return []
    # Apply the limit to visible decisions. Hidden copies must not displace older results.
    proposals = []
    size = min(limit or 200, 200)
    with review_batch():
        for batch in batched(qs.iterator(chunk_size=size), size):
            rows = list(batch)
            _prepare_reviews(user, proceeding, rows, policy.UI)
            citations = ai_scope.ui_citations(user, proceeding, rows)
            drafts = [p for p in rows if p.kind == Proposal.Kind.DRAFT_EDITS]
            states = draft_edits.review_states(user, proceeding, drafts) if drafts else {}
            for row in rows:
                result = serialize_proposal(
                    user, row, filtered_citations=citations[row.pk], draft_states=states,
                    omit_unavailable_review=True,
                )
                if result is not None:
                    proposals.append(result)
                    if len(proposals) == limit:
                        return proposals
    return proposals


def pending_proposal_count(proceeding: Proceeding, user) -> int:
    """The number of pending proposals ``list_proposals`` shows this user, without serializing them.

    Only a handler's review can withhold a row, so other kinds are counted in SQL. Reviewed kinds are
    checked a page at a time with the same per-row review the list uses."""
    pending = Proposal.objects.filter(proceeding=proceeding, status=Proposal.Status.PENDING)
    reviewed = [kind for kind, handler in _HANDLERS.items() if handler.render_review]
    count = pending.exclude(kind__in=reviewed).count()
    rows = pending.filter(kind__in=reviewed).select_related("proceeding")
    with review_batch():
        for batch in batched(rows.iterator(chunk_size=200), 200):
            batch = list(batch)
            _prepare_reviews(user, proceeding, batch, policy.UI)
            for row in batch:
                review = _HANDLERS[row.kind].render_review(user, row, policy.UI)
                count += review is None or not review[2]
    return count
