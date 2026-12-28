"""Finding words in the transcripts of a chat's voice notes, for "Find in this chat" and the side-by-side search.

A hit is a transcript and says so ("in the transcript of <file>"): it is never returned as, or mixed into, the
text of a message, and the message searches are unchanged. Only the transcript shown for a file is searched (the
newest that was not rejected), so a rejected transcript, or one replaced by a newer one, is never found. The chat
(or each column) was resolved through documents.scope by the caller.
"""

from __future__ import annotations

from ..models import ChatMessage, ChatSource
from . import transcripts
from .timeline import Column, message_id

MAX_HITS = 200


def in_chat(proceeding, source: ChatSource, q: str, run_id, limit: int = MAX_HITS) -> list[dict]:
    """The files of the chat whose shown transcript contains ``q``. ``seq`` is the message that sent the file in
    the selected reading, or None when no message is linked to it."""
    q = (q or "").strip()
    if not q:
        return []
    shown = list(transcripts.searchable(proceeding).filter(media__source=source, text__icontains=q)
                 .select_related("media"))
    at = transcripts.message_numbers(source, [t.media_id for t in shown], run_id)
    hits = [{"transcript": t.id, "media": t.media_id, "name": t.media.name,
             "seq": at.get(t.media_id), "snippet": transcripts._snippet(t.text, q), "status": t.status,
             "status_label": t.get_status_display(), "model": t.model_name, "language": t.language}
            for t in shown]
    hits.sort(key=lambda h: (h["seq"] is None, h["seq"] or 0, h["media"]))
    return hits[:limit]


def in_columns(proceeding, columns: list[Column], q: str, limit: int = MAX_HITS) -> list[dict]:
    """Transcript hits across the columns of a side-by-side timeline, in time order. Only those whose message has
    a time are returned: the others have no place in the timeline to jump to."""
    out: list[dict] = []
    for c in columns:
        if c.run_id is None:
            continue
        hits = [h for h in in_chat(proceeding, c.source, q, c.run_id, limit) if h["seq"] is not None]
        times = dict(ChatMessage.objects.filter(run_id=c.run_id, seq__in=[h["seq"] for h in hits],
                                                sent_at__isnull=False).values_list("seq", "sent_at"))
        scope = getattr(c, "scope", None)
        out += [{**h, "id": message_id(c.col, h["seq"]), "col": c.col, "at": times[h["seq"]] + c.offset}
                for h in hits if h["seq"] in times and not (scope and scope.fold_at(times[h["seq"]] + c.offset))]
    out.sort(key=lambda h: (h["at"], h["col"], h["seq"]))
    return out[:limit]
