"""Time slices across chats, kept as excerpts.

A slice is chosen on the side-by-side timeline, so its bounds are effective times (``sent_at`` + the chat's
clock offset). For each chat, the part covers its whole messages from the first to the last timed message in
the slice, so a message without a readable time between them is kept too. Each part is an ordinary anchor
over those messages (services.anchors.message_anchor), so a part can carry notes and evidence like any run of
messages. The clock offset used is stored with the part: a later clock correction doesn't change what an
excerpt holds.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from django.db import transaction
from django.db.models import Max, Min
from django.http import Http404

from caseorg_core.cases.models import Proceeding
from caseorg_core.citations import services as citations
from caseorg_core.documents import scope

from ..models import ChatExcerpt, ChatExcerptPart, ChatMessage
from . import anchors as chat_anchors
from .timeline import Column

MAX_SPAN = timedelta(days=31)


class ExcerptError(ValueError):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def _span(column: Column, start: datetime, end: datetime) -> tuple[int, int] | None:
    run = column.source.current_run
    if run is None:
        return None
    off = column.offset
    agg = ChatMessage.objects.filter(run=run, sent_at__gte=start - off, sent_at__lte=end - off).aggregate(
        first=Min("seq"), last=Max("seq"))
    if agg["first"] is not None:
        span = ChatMessage.objects.filter(run=run, seq__range=(agg["first"], agg["last"]), sent_at__isnull=False)
        if span.exclude(sent_at__range=(start - off, end - off)).exists():
            raise ExcerptError("Messages are out of time order. Save shorter slices to exclude intervening messages.")
    return (agg["first"], agg["last"]) if agg["first"] is not None else None


@transaction.atomic
def create_excerpt(*, proceeding: Proceeding, columns: list[Column], start: datetime, end: datetime, user,
                   title: str = "", note: str = "", display_tz: str = "") -> ChatExcerpt:
    if end < start:
        raise ExcerptError("The end of the slice is before its start.")
    if end - start > MAX_SPAN:
        raise ExcerptError("Choose a slice of at most 31 days.")
    spans = [(c, _span(c, start, end)) for c in columns]
    spans = [(c, s) for c, s in spans if s is not None]
    if not spans:
        raise ExcerptError("No messages in that time slice.")
    excerpt = ChatExcerpt.objects.create(proceeding=proceeding, title=title.strip(), start_at=start, end_at=end,
                                         display_tz=display_tz, note=note.strip(), created_by=user)
    for c, (first, last) in spans:
        try:
            anchor, _ = chat_anchors.message_anchor(source=c.source, run=c.source.current_run, from_seq=first,
                                                    to_seq=last, user=user)
        except citations.AnchorError as exc:
            raise ExcerptError(f"{c.source.title or c.source.version.evidence_item.label}: {exc}", exc.status) from None
        ChatExcerptPart.objects.create(excerpt=excerpt, source=c.source, anchor=anchor, from_seq=first,
                                       to_seq=last, offset_seconds=c.source.clock_offset_seconds)
    return excerpt


def _visible(proceeding: Proceeding, part: ChatExcerptPart) -> bool:
    version = part.source.version
    try:
        scope.version_or_404(proceeding, version.evidence_item.label, version.number)
    except Http404:
        return False
    return True


def excerpt_payload(proceeding: Proceeding, excerpt: ChatExcerpt) -> dict:
    """The excerpt with the parts this proceeding can still see; parts it can't see are only counted."""
    parts = list(excerpt.parts.select_related("source__version__evidence_item", "anchor"))
    shown = [p for p in parts if _visible(proceeding, p)]
    return {
        "id": excerpt.id, "title": excerpt.title, "start_at": excerpt.start_at, "end_at": excerpt.end_at,
        "display_tz": excerpt.display_tz, "note": excerpt.note, "created_at": excerpt.created_at,
        "created_by": excerpt.created_by.get_username() if excerpt.created_by_id else None,
        "parts": [
            {"id": p.id, "label": p.source.version.evidence_item.label, "version": p.source.version.number,
             "title": p.source.title, "from_seq": p.from_seq, "to_seq": p.to_seq,
             "messages": p.to_seq - p.from_seq + 1, "anchor_id": p.anchor_id,
             "generation": p.anchor.run.generation if p.anchor.run_id else None,
             "offset_seconds": p.offset_seconds}
            for p in shown
        ],
        "hidden_parts": len(parts) - len(shown),
    }
