"""Bulk changes for list screens: preview, apply, Undo. The same shape as evidence coding (``review.coding``).

A list narrows the request to the records the reader may see and change (scope and policy first), and says which of
them a court record locks. A change then:

1. previews: which records it would change, which already match, which are missing or locked; nothing is written;
2. applies: in one transaction, only to the records that need it; a retry changes nothing more;
3. returns Undo steps: ordinary changes of the same list that put back exactly what this one changed.

Undo steps are requests, never trusted data: the list re-checks scope and locks when they come back.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from django.db import transaction

MAX_TARGETS = 2000


class BulkError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def clean_ids(raw, limit: int = MAX_TARGETS) -> list[int]:
    """Distinct positive ids in the order given."""
    if not isinstance(raw, list) or not raw:
        raise BulkError("Choose at least one row.")
    if len(raw) > limit:
        raise BulkError(f"Choose at most {limit} rows at a time.")
    out: list[int] = []
    for value in raw:
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise BulkError("Rows are chosen by their numbers.")
        if value not in out:
            out.append(value)
    return out


@dataclass
class Change:
    """``pending(records)`` returns the records the change would alter (read only, in one pass).
    ``apply(records)`` alters them and returns the Undo steps."""

    pending: Callable[[list], list]
    apply: Callable[[list], list[dict]]


def run(*, requested: Sequence[int], found: Mapping[int, object], change: Change, preview: bool,
        locked: Mapping[int, str] | None = None) -> dict:
    """Preview or apply ``change`` over ``found`` (id -> record the reader may change), in ``requested`` order."""
    locked = locked or {}
    missing = [i for i in requested if i not in found]
    held = [{"id": i, "reason": locked[i]} for i in requested if i in found and i in locked]
    candidates = [found[i] for i in requested if i in found and i not in locked]
    targets = change.pending(candidates)
    changing = {t.pk for t in targets}
    result = {
        "preview": preview,
        "changed": [t.pk for t in targets],
        "unchanged": [c.pk for c in candidates if c.pk not in changing],
        "missing": missing,
        "locked": held,
        "undo": [],
    }
    if preview or not targets:
        return result
    with transaction.atomic():
        result["undo"] = change.apply(targets)
    return result
