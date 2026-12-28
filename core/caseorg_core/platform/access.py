"""``can(actor, action, case)``: the one question to ask before letting someone do something.

Today there is one owner, so the answers are what the app always did: anyone signed in may work on every case, staff
may see the activity log, and the superuser may update the server and restore a backup. When there are several users, this
function (and only it) starts reading ``cases.Membership``. New code asks here instead of looking at ``is_authenticated`` or ``is_staff``.

This says who may act. What may be read, and where it may go, is still decided by ``documents/scope.py`` and
``review/policy.py``, which ask here first.
"""

from __future__ import annotations

VIEW_CASE = "case.view"
CHANGE_CASE = "case.change"
READ_EVIDENCE = "evidence.read"
SEE_ACTIVITY = "activity.see"
UPDATE_SERVER = "server.update"
RESTORE_BACKUP = "backup.restore"

CASE_ACTIONS = frozenset({VIEW_CASE, CHANGE_CASE, READ_EVIDENCE})
ACTIONS = CASE_ACTIONS | {SEE_ACTIVITY, UPDATE_SERVER, RESTORE_BACKUP}


def can(actor, action: str, case=None) -> bool:
    """May ``actor`` do ``action`` (on ``case``, for the case actions)? An unknown action is a mistake, not a "no"."""
    if action not in ACTIONS:
        raise ValueError(f"Unknown action {action!r}")
    if actor is None or not getattr(actor, "is_authenticated", False):
        return False
    if action == SEE_ACTIVITY:
        return bool(getattr(actor, "is_staff", False) or getattr(actor, "is_superuser", False))
    if action in (UPDATE_SERVER, RESTORE_BACKUP):
        return bool(getattr(actor, "is_active", False) and getattr(actor, "is_superuser", False))
    return True  # single owner: ``case`` is accepted now so that callers already pass it
