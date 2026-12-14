"""Activity-log entries for work sent to an AI provider: which profile, hosted or local, for what. Never the text."""

from __future__ import annotations

from caseorg_core import audit
from caseorg_core.audit import actions


def record(user, profile, purpose: str, *, proceeding=None, target=None, run_id: str = "", question: bool = False,
           detail: dict | None = None) -> None:
    destination = getattr(profile, "destination", "") or ""
    audit.record(
        user, actions.AI_QUESTION if question else actions.AI_RUN, target=target, proceeding=proceeding,
        detail={
            "purpose": purpose,
            "run": run_id or None,
            "profile": getattr(profile, "name", None),
            "provider": getattr(profile, "kind", None),
            "model": getattr(profile, "model_id", None),
            "destination": destination,
            "hosted": destination == "hosted_ai",
            **(detail or {}),
        },
    )
