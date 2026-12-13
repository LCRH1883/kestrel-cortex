"""Stricter state wins (S3): how an incoming change to a safety row is merged with this copy's row.

Safety rows (``registry.SAFETY``) control who may use what. A pull may make them stricter, never looser:

- ``documents.UseGrant``: revoked > pending > approved. A revoked grant is never approved again by a pull.
- ``review.Restriction``: active beats lifted, and a sealed restriction is never changed to another kind.
- ``chats.ChatPrivilegeMark``: an active mark beats a removed one.
- ``review.InboxEntry``: a sorted entry is never put back to "not reviewed".

``merge(label, current, incoming)`` returns the incoming values with the looser parts dropped, so the
local values stay. ``current`` and ``incoming`` are ``{attname: value}``.
"""

from __future__ import annotations

_GRANT_RANK = {"approved": 0, "pending": 1, "revoked": 2}
_GRANT_FIELDS = ("status", "reviewed_at", "reviewed_by_id")
_LIFT_FIELDS = ("active", "lifted_at", "lifted_by_id", "lift_reason")
_UNMARK_FIELDS = ("removed_at", "removed_by_id")


def _drop(values: dict, names) -> dict:
    return {k: v for k, v in values.items() if k not in names}


def _grant(current: dict, incoming: dict) -> dict:
    if "status" in incoming and _GRANT_RANK.get(incoming["status"], 1) < _GRANT_RANK.get(current.get("status"), 1):
        return _drop(incoming, _GRANT_FIELDS)
    return incoming


def _restriction(current: dict, incoming: dict) -> dict:
    out = incoming
    if current.get("active") and not incoming.get("active", True):
        out = _drop(out, _LIFT_FIELDS)
    if current.get("category") == "sealed":
        out = _drop(out, ("category",))
    return out


def _privilege_mark(current: dict, incoming: dict) -> dict:
    if current.get("removed_at") is None and incoming.get("removed_at") is not None:
        return _drop(incoming, _UNMARK_FIELDS)
    return incoming


def _inbox(current: dict, incoming: dict) -> dict:
    if incoming.get("intake_status") == "unreviewed" and current.get("intake_status") not in (None, "unreviewed"):
        return _drop(incoming, ("intake_status",))
    return incoming


RULES = {
    "documents.UseGrant": _grant,
    "review.Restriction": _restriction,
    "chats.ChatPrivilegeMark": _privilege_mark,
    "review.InboxEntry": _inbox,
}


def merge(label: str, current: dict, incoming: dict) -> dict:
    """The incoming values that may be written over ``current`` (see the module docstring)."""
    rule = RULES.get(label)
    return rule(current, incoming) if rule else incoming
