"""The registry of proposal kinds: how a kind is checked, accepted and shown."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from caseorg_core.ai.models import Proposal


class ProposalError(Exception):
    """Validation, policy, or lifecycle error for an AI proposal."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


ValidateFn = Callable[..., dict[str, Any]]
AcceptFn = Callable[..., tuple[str, str, dict[str, Any]]]
AcceptReviewFn = Callable[..., tuple[
    dict[str, Any], tuple[str, str, dict[str, Any]], dict[str, Any],
] | None]
RenderReviewFn = Callable[..., tuple[dict[str, Any], list[dict[str, Any]], bool, str] | None]
PrepareReviewsFn = Callable[..., None]
ResolveReviewResultFn = Callable[[Proposal], str]


@dataclass(frozen=True)
class ProposalHandler:
    kind: str
    validate: ValidateFn
    accept: AcceptFn
    # The accept function also takes ``title=`` (the proposal's title as accepted, after any edit).
    wants_title: bool = False
    accept_review: AcceptReviewFn | None = None
    render_review: RenderReviewFn | None = None
    resolve_review_result: ResolveReviewResultFn | None = None
    prepare_reviews: PrepareReviewsFn | None = None


_HANDLERS: dict[str, ProposalHandler] = {}


def register_proposal_handler(
    kind: str, *, validate: ValidateFn, accept: AcceptFn, wants_title: bool = False,
    accept_review: AcceptReviewFn | None = None, render_review: RenderReviewFn | None = None,
    resolve_review_result: ResolveReviewResultFn | None = None, prepare_reviews: PrepareReviewsFn | None = None,
) -> None:
    """Register a proposal kind and optional review against relational provenance.

    Review acceptance returns the stored payload, the created record with its response, and a portable
    summary. Review rendering returns the live payload, citations, withholding flag and refusal reason.
    Return None from a review hook to use the legacy payload path for that row. ``prepare_reviews(user,
    proceeding, proposals, destination)`` may load a page of reviews in bulk into ``review_memo``.
    """
    _HANDLERS[kind] = ProposalHandler(
        kind, validate, accept, wants_title, accept_review, render_review, resolve_review_result, prepare_reviews,
    )


def get_proposal_handler(kind: str) -> ProposalHandler | None:
    return _HANDLERS.get(kind)


def registered_proposal_kinds() -> tuple[str, ...]:
    return tuple(_HANDLERS.keys())


def _prepare_reviews(user, proceeding, rows, destination) -> None:
    by_kind: dict[str, list[Proposal]] = {}
    for row in rows:
        by_kind.setdefault(row.kind, []).append(row)
    for kind, proposals in by_kind.items():
        handler = _HANDLERS.get(kind)
        if handler and handler.prepare_reviews:
            handler.prepare_reviews(user, proceeding, proposals, destination)
