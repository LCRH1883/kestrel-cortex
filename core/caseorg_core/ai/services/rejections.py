"""Why the person rejected earlier AI suggestions, fed back into the next request that makes suggestions (CF7).

Core reads its own ``Proposal.review_notes``. Product modules add their own kinds of suggestion through
``register_source`` (e.g. the legal module's graph suggestions with their ``reject_reason``), so core never imports
them. Only the reason and a short title go to the AI. The reason is the person's own words; the title was written by
an AI from the documents, so one that gives orders to an AI is not repeated.
"""

from __future__ import annotations

from typing import Callable

from caseorg_core.cases.models import Proceeding

LIMIT = 8
TITLE_CHARS = 120
REASON_CHARS = 300

# fn(proceeding, limit) -> [(rejected_at, title, reason)]
Source = Callable[[Proceeding, int], list[tuple]]
_SOURCES: list[Source] = []


def register_source(fn: Source) -> None:
    if fn not in _SOURCES:
        _SOURCES.append(fn)


def _proposals(proceeding: Proceeding, limit: int) -> list[tuple]:
    from caseorg_core.ai.models import Proposal

    rows = (Proposal.objects.filter(proceeding=proceeding, status=Proposal.Status.REJECTED)
            .exclude(review_notes="").order_by("-reviewed_at", "-id")
            .values_list("reviewed_at", "title", "review_notes")[:limit])
    return list(rows)


def recent_reasons(proceeding: Proceeding | None, *, limit: int = LIMIT) -> list[dict]:
    """The newest rejections that have a reason, newest first: ``[{"title", "reason"}]``."""
    if proceeding is None:
        return []
    rows = _proposals(proceeding, limit)
    for source in _SOURCES:
        rows.extend(source(proceeding, limit))
    rows.sort(key=lambda r: (r[0] is not None, r[0]), reverse=True)
    from . import left_out

    out = []
    for _, title, reason in rows[:limit]:
        title = "" if left_out.spans(str(title or "")) else title
        reason = " ".join(str(reason or "").split())[:REASON_CHARS]
        if reason:
            out.append({"title": " ".join(str(title or "").split())[:TITLE_CHARS], "reason": reason})
    return out


def prompt_block(proceeding: Proceeding | None, *, limit: int = LIMIT) -> str:
    """Lines to add to a prompt, or "" when nothing was rejected with a reason."""
    reasons = recent_reasons(proceeding, limit=limit)
    if not reasons:
        return ""
    lines = "\n".join(f"- {r['title'] or 'A suggestion'}: {r['reason']}" for r in reasons)
    return ("\nThe person rejected these earlier suggestions, with their reasons. Do not suggest the same thing "
            "again unless the sources now say otherwise, and take the reasons into account:\n" + lines + "\n")


def with_reasons(prompt: str, proceeding: Proceeding | None) -> str:
    block = prompt_block(proceeding)
    return f"{prompt}\n{block}" if block else prompt
