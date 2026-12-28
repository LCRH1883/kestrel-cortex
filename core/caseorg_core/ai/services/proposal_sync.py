"""Compare independently recorded proposal reviews during sync."""

from caseorg_core.ai.models import Proposal

_HUMAN_DECISIONS = frozenset({Proposal.Status.ACCEPTED, Proposal.Status.REJECTED})
_REVIEW_METADATA = frozenset({"reviewed_by", "reviewed_at", "updated_at"})


def is_terminal_review(current: dict) -> bool:
    """A human decision can only be made once on the local proposal."""
    return current.get("status") in _HUMAN_DECISIONS


def push_review_changes(current: dict, values: dict, changed: list[str]) -> list[str]:
    """Equivalent decisions retain the hub's original reviewer and timestamp."""
    if is_terminal_review(current) and current["status"] == values.get("status"):
        return [name for name in changed if name not in _REVIEW_METADATA]
    return changed
