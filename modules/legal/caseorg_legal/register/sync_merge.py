"""The same version comparison made on two copies while they were apart is one comparison after they sync.

``registry.NATURAL_KEYS`` finds the server's row for the desktop's twin. These rules say which differences are only
bookkeeping (who, and which comparison added it) and which are a real disagreement for a person to settle.
"""

from __future__ import annotations

from caseorg_core.sync import hooks

from .models import ParagraphClaimLink, ParagraphFactLink, ParagraphMapping, ResponseMatch, ReviewQueueItem

BOOKKEEPING = frozenset({"created_by", "carried_by", "reviewed_by", "reviewed_at", "resolved_by", "resolved_at"})
CONFIRMED, PROPOSED = ParagraphMapping.Status.CONFIRMED, ParagraphMapping.Status.PROPOSED


def _links(current: dict, values: dict, changed: list, *, matched: bool = False):
    return ([f for f in changed if f not in BOOKKEEPING] if matched else changed), False


def _checks(current: dict, values: dict, changed: list, *, matched: bool = False):
    # Title and detail were written from the same comparison; only a decision can differ.
    return ([f for f in changed if f not in BOOKKEEPING | {"title", "detail"}] if matched else changed), False


def _mappings(current: dict, values: dict, changed: list, *, matched: bool = False):
    if not matched:
        return changed, False
    ours, theirs = current.get("status"), values.get("status")
    if theirs == PROPOSED:
        return [], False  # merely opened there: a suggestion never replaces what is here
    if ours == PROPOSED and theirs == CONFIRMED:
        return changed, True  # merely opened here: take the decision
    return [f for f in changed if f not in BOOKKEEPING], False


def register() -> None:
    for model in (ParagraphClaimLink, ParagraphFactLink, ResponseMatch):
        hooks.register_reconciler(model, _links)
    hooks.register_reconciler(ReviewQueueItem, _checks)
    hooks.register_reconciler(ParagraphMapping, _mappings)
