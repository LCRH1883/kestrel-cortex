"""Which ways out a sync conflict has, and why the others are not possible (Settings → Sync).

``choices`` returns ``[{"key", "allowed", "reason", "choice"}]`` for every kind that ``conflicts.describe`` reports.
``key`` is ``keep_server``, ``apply_desktop``, ``merge`` or ``keep_both``; ``choice`` is what to send to ``resolve``
for it (null when it is not possible); ``reason`` is one plain sentence, empty when it is possible.
"""

from __future__ import annotations

import hashlib
import json

from . import rows

KEEP, APPLY, MERGE, BOTH = "keep_server", "apply_desktop", "merge", "keep_both"

HIDDEN = "You cannot see this record here, so only the server's copy can be kept."
FINISHED = "The server's copy is a finished review. Change it in its own workspace, with its linked records."
WAITS = "This finishes by itself. There is nothing to choose."

_ONE_GONE = "One of the two copies was deleted, so there is nothing to combine."
_NOT_TWO = "One of the two copies was deleted, so there are not two to keep."
_NO_PARENT = "The record it belongs to is not on the server, so there is nothing to attach it to."
_MIX = "A mix of two decisions would be nobody's decision. Choose one of them."
_ONE_DECISION = "One link has one decision. Choose one of them."
_SERVER_DELETED = "The server deleted this record. Keeping it only here would leave this computer out of step."

# kind: (why not merge, why not keep both)
_NEVER = {
    "deleted_on_server": (_ONE_GONE, _NOT_TWO),
    "deleted_on_desktop": (_ONE_GONE, _NOT_TWO),
    "missing_target": (_NO_PARENT, _NO_PARENT),
    "deferred_delete": (_ONE_GONE, _NOT_TWO),
    "linked_review": (_MIX, _ONE_DECISION),
}


def _choice(key: str, problem: str | None = None, send: str | None = None) -> dict:
    return {"key": key, "allowed": problem is None, "reason": problem or "",
            "choice": (send or key) if problem is None else None}


def choices(kind: str, *, withheld=False, protected=False, blocked=False, linked: dict | None = None,
            linked_required=False, apply_problem: str | None = None, merge_problem: str | None = None,
            both_problem: str | None = None) -> list[dict]:
    """The choices of one pending conflict. ``blocked``: work on this computer still uses the record;
    ``apply_problem``: why the desktop's version cannot be used (``conflict_apply``); ``merge_problem`` and
    ``both_problem``: why a record changed in two places cannot be merged or kept twice (``conflict_merge``)."""
    if kind in ("waiting_parent", "waiting_link"):
        return [_choice(key, WAITS) for key in (KEEP, APPLY, MERGE, BOTH)]
    if linked_required and linked is None:
        # The records of a linked review are only ever settled together, by someone who can see all of them.
        problem = "You cannot see every record of this review here, so it cannot be settled here."
        return [_choice(key, problem) for key in (KEEP, APPLY, MERGE, BOTH)]
    if kind == "duplicate_link":
        # Two records, not two versions of one: "these are the same link" merges them.
        return [_choice(MERGE, (linked or {}).get("merge_problem") or None, APPLY), _choice(BOTH, None, KEEP)]
    if linked_required:
        return [_choice(KEEP), _choice(APPLY), _choice(MERGE, _MIX), _choice(BOTH, _ONE_DECISION)]
    if kind == "deferred_delete":
        keep = "First remove or change the work on this computer that still uses it." if blocked else None
        return [_choice(KEEP, keep), _choice(APPLY, _SERVER_DELETED), *_never(kind)]
    if withheld or protected:
        return [_choice(KEEP), *(_choice(key, HIDDEN if withheld else FINISHED) for key in (APPLY, MERGE, BOTH))]
    if kind == "edited_both":
        # What keeps the desktop's version from being used at all also keeps it out of a merge or a second record.
        return [_choice(KEEP), _choice(APPLY, apply_problem), _choice(MERGE, apply_problem or merge_problem),
                _choice(BOTH, apply_problem or both_problem)]
    return [_choice(KEEP), _choice(APPLY, apply_problem), *_never(kind)]


def _never(kind: str) -> list[dict]:
    merge, both = _NEVER[kind]
    return [_choice(MERGE, merge), _choice(BOTH, both)]


def allowed(options: list[dict], choice: str) -> bool:
    return any(o["choice"] == choice for o in options)


# --------------------------------------------------------------------------- the server's row, as shown


def _meaningful(model, fields: dict) -> dict:
    """Without the timestamps every save sets: those alone are not a change a person has to look at again."""
    automatic = {f.name for f in rows.synced_fields(model) if getattr(f, "auto_now", False)}
    return {k: v for k, v in fields.items() if k not in automatic}


def live_fields(obj) -> dict:
    """The server's row now, in the form a conflict stores it. Empty when the row is gone."""
    return json.loads(json.dumps(rows.encode_row(obj, rows.UuidCache()))) if obj is not None else {}


def shown_token(model, server: dict, desktop: dict | None) -> str:
    """Identifies the two copies a person was shown, so a choice made on an older one is refused."""
    shown = [_meaningful(model, server), _meaningful(model, desktop or {})]
    return hashlib.sha256(json.dumps(shown, sort_keys=True).encode()).hexdigest()


def same_row(model, stored: dict, live: dict) -> bool:
    """Whether the stored copy still describes the row. A field only one side knows (an update since) is no change."""
    if bool(stored) != bool(live):
        return False
    a, b = _meaningful(model, stored), _meaningful(model, live)
    return all(a[k] == b[k] for k in a.keys() & b.keys())


def differing(model, server: dict, desktop: dict) -> list[str]:
    a, b = _meaningful(model, server), _meaningful(model, desktop)
    return sorted(k for k in a.keys() & b.keys() if a[k] != b[k])
