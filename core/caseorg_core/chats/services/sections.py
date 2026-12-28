"""Named Confidential / Ignored sections of a private chat import (section_models).

``ChatReview.marks`` stays the per-message truth ({seq: status}); each marked message is in exactly one section. Every
change goes through here so the two never disagree, and every change is logged (append-only).
"""

from __future__ import annotations

from datetime import datetime

from django.db import transaction

from ..models import ChatReview, ChatReviewSection, ChatReviewSectionLog
from .marks import runs_of

STATUSES = ("confidential", "ignore")
WORDS = {"confidential": "Confidential", "ignore": "Ignored"}


def _log(section: ChatReviewSection, action: str, user, ranges=None, evidence_label: str = "") -> None:
    ChatReviewSectionLog.objects.create(
        review_id=section.review_id, section_id_at=section.id, action=action, name=section.name,
        status=section.status, ranges=section.ranges if ranges is None else ranges, evidence_label=evidence_label,
        created_by=user if getattr(user, "pk", None) else None)


class SectionChoice(Exception):
    """A selection to file holds marked messages that may not go in."""


def chosen(review: ChatReview, seqs: set[int], include: set[int]) -> dict[ChatReviewSection, set[int]]:
    """The Confidential messages in ``seqs``, by section, when each is in a section ticked in ``include``.

    Confidential is privileged: it goes into evidence only when its section is ticked. Ignored never does. Raises
    SectionChoice otherwise, or when a ticked id is not a Confidential section of this import.
    """
    marked = {s for s in seqs if str(s) in review.marks}
    sections = list(review.sections.all())
    if include - {x.id for x in sections if x.status == "confidential"}:
        raise SectionChoice("A ticked section is no longer a Confidential section of this chat. Refresh and try "
                            "again.")
    out: dict[ChatReviewSection, set[int]] = {}
    for x in sections:
        held = x.seqs() & marked
        if not held:
            continue
        if x.status != "confidential":
            raise SectionChoice("The selection contains Ignored messages. Ignored messages are never filed.")
        if x.id not in include:
            raise SectionChoice("The selection contains Confidential messages that were not ticked to include.")
        out[x] = held
        marked -= held
    if marked:
        raise SectionChoice("Selection contains blocked messages.")
    return out


def log_filed(picked: dict[ChatReviewSection, set[int]], evidence_label: str, user) -> None:
    """Record that the ticked Confidential messages went into ``evidence_label`` (append-only)."""
    for section, held in picked.items():
        _log(section, "filed", user, ranges=_ranges(held), evidence_label=evidence_label)


def _ranges(seqs) -> list[list[int]]:
    return [[a, b] for a, b in runs_of(seqs)]


@transaction.atomic
def mark(review: ChatReview, seqs: set[int], status: str, user, name: str = "") -> ChatReviewSection:
    """Mark ``seqs`` (none marked yet) with ``status`` as one new section. The caller saves ``review``."""
    for seq in seqs:
        review.marks[str(seq)] = status
    section = ChatReviewSection.objects.create(review=review, status=status, name=name.strip()[:200],
                                               ranges=_ranges(seqs), created_by=user if getattr(user, "pk", None) else None)
    _log(section, "set", user)
    return section


@transaction.atomic
def restore(review: ChatReview, seqs: set[int], user) -> None:
    """Take ``seqs`` out of their sections; a section left empty is removed. The caller saves ``review``."""
    for seq in seqs:
        review.marks.pop(str(seq), None)
    for section in review.sections.select_for_update():
        held = section.seqs()
        if not held & seqs:
            continue
        left = held - seqs
        if left:
            section.ranges = _ranges(left)
            section.save(update_fields=["ranges", "updated_at"])
            _log(section, "changed", user)
        else:
            _log(section, "removed", user)
            section.delete()


def rename(section: ChatReviewSection, name: str, user) -> None:
    section.name = name.strip()[:200]
    section.save(update_fields=["name", "updated_at"])
    _log(section, "renamed", user)


def _when(rows: dict[int, dict], seq: int) -> datetime | None:
    from .private_timeline import local_time

    row = rows.get(seq)
    return local_time(row)[0] if row else None


def times(section: ChatReviewSection, rows: dict[int, dict]) -> tuple[datetime | None, datetime | None, int | None]:
    """First and last readable times in the section, and the first message with a time."""
    timed = [(at, s) for s in sorted(section.seqs()) if (at := _when(rows, s)) is not None]
    if not timed:
        return None, None, None
    timed.sort()
    return timed[0][0], timed[-1][0], timed[0][1]


def label(section: ChatReviewSection, start: datetime | None, end: datetime | None) -> str:
    """The section's name, or its status and dates when it has none."""
    if section.name:
        return section.name
    word = WORDS.get(section.status, section.status)
    if start is None:
        return word
    first = f"{start.day} {start:%b %Y %H:%M}"
    if end is None or end == start:
        return f"{word} · {first}"
    last = f"{end:%H:%M}" if end.date() == start.date() else f"{end.day} {end:%b %Y %H:%M}"
    return f"{word} · {first} – {last}"


def payload(section: ChatReviewSection, rows: dict[int, dict]) -> dict:
    start, end, first = times(section, rows)
    return {"id": section.id, "review": section.review_id, "name": section.name, "status": section.status,
            "label": label(section, start, end), "ranges": section.ranges, "count": len(section.seqs()),
            "start": start, "end": end, "first_timed": first}


def log_payload(review: ChatReview) -> list[dict]:
    return [{"section": e.section_id_at, "action": e.action, "name": e.name, "status": e.status, "ranges": e.ranges,
             "evidence": e.evidence_label or None, "at": e.created_at,
             "by": e.created_by.get_username() if e.created_by_id else None}
            for e in review.section_log.select_related("created_by")]
