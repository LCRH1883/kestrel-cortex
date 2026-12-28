"""Which order records a paired copy from before migrations 0005 and 0006 must not be sent.

One capability covers both migrations, because they ship in the same release. A row that uses nothing new still travels.
"""

from .models import OrderTerm

CAPABILITY = "order-requirements-v1"
FIELDS = ("summary", "due_basis", "due_basis_note", "due_counted_from", "done_on", "changed_by")
NEW_STATUSES = (OrderTerm.Status.REPLACED, OrderTerm.Status.SET_ASIDE)


def needs_update(change: dict) -> bool:
    """True for a term an older copy would accept, strip of its new columns and later send back empty, or go on
    counting as due; and for an order made without an application, which it cannot store at all."""
    fields = change.get("fields") or {}
    if change.get("model") == "applications.OrderTerm":
        return any(fields.get(name) for name in FIELDS) or fields.get("status") in NEW_STATUSES
    return (change.get("model") == "applications.CourtDetermination" and "application" in fields
            and fields["application"] is None)
