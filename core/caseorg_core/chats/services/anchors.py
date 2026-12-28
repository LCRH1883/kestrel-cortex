"""Chat messages as citable passages: whole-message anchors and the notes on them.

An anchor over messages ``from_seq..to_seq`` is an ordinary citations.Anchor with one segment per
message block (``m{seq}``), each covering the block's full stored text (trimmed of surrounding
whitespace, as every text anchor is). Messages with no text (an attachment without a caption) are
skipped. Asking for the same range of the same parse again returns the existing anchor, so the
reader can call this freely before attaching a note or an evidence use.
"""

from __future__ import annotations

import hashlib
from collections import defaultdict

from django.db import transaction
from django.db.models import Exists, OuterRef, Q

from caseorg_core.cases.models import Proceeding
from caseorg_core.chronology.models import EventAccount
from caseorg_core.chronology.services import View as ChronologyView
from caseorg_core.citations import services as citations
from caseorg_core.citations.models import Anchor, AnchorTag, SourceComment
from caseorg_core.extraction.models import ExtractionRun

from ..models import ChatMessage, ChatSource

MAX_MESSAGES = 500


def _trim(text: str) -> tuple[int, int]:
    start, end = 0, len(text)
    while start < end and text[start].isspace():
        start += 1
    while end > start and text[end - 1].isspace():
        end -= 1
    return start, end


def _same_segments(anchor: Anchor, wanted: list[tuple[str, int, int]]) -> bool:
    got = [(s.get("block_key"), s.get("start"), s.get("end")) for s in anchor.segments or []]
    return got == wanted


def message_anchor(*, source: ChatSource, run: ExtractionRun, from_seq: int, to_seq: int, user) -> tuple[Anchor, bool]:
    """(anchor, created) for whole messages from_seq..to_seq of ``run``. Raises citations.AnchorError."""
    if from_seq > to_seq:
        raise citations.AnchorError("from_seq must not be after to_seq.")
    if to_seq - from_seq + 1 > MAX_MESSAGES:
        raise citations.AnchorError(f"Select at most {MAX_MESSAGES} messages at a time.")
    with transaction.atomic():
        # One writer per chat at a time, so two identical requests cannot make two anchors.
        ChatSource.objects.select_for_update().filter(id=source.id).first()
        messages = list(
            ChatMessage.objects.filter(run=run, seq__gte=from_seq, seq__lte=to_seq)
            .select_related("block").order_by("seq")
        )
        if not messages or messages[0].seq != from_seq or messages[-1].seq != to_seq:
            raise citations.AnchorError("Those messages are not in this reading of the chat.", 404)
        cited = [(m, *_trim(m.block.text)) for m in messages]
        cited = [(m, s, e) for m, s, e in cited if s < e]
        if not cited:
            raise citations.AnchorError("These messages have no text to cite.")
        quote = "\n".join(m.block.text[s:e] for m, s, e in cited)
        wanted = [(m.block.block_key, s, e) for m, s, e in cited]
        sha = hashlib.sha256(quote.encode("utf-8")).hexdigest()
        for existing in Anchor.objects.filter(version=source.version, run=run, kind=Anchor.Kind.TEXT,
                                              quote_sha256=sha).order_by("id"):
            if _same_segments(existing, wanted):
                return existing, False
        anchor = citations.create_text_anchor(
            version=source.version, run=run, user=user, max_segments=MAX_MESSAGES,
            segments=[citations.Segment(block=m.block.block_key, start=s, end=e) for m, s, e in cited],
        )
        return anchor, True


def seq_range(anchor: Anchor, seq_by_block: dict[str, int]) -> tuple[int, int] | None:
    keys = [segment.get("block_key") for segment in anchor.segments or []]
    if not keys or any(key not in seq_by_block for key in keys):
        return None
    seqs = [seq_by_block[key] for key in keys]
    return min(seqs), max(seqs)


def annotations(*, proceeding: Proceeding, source: ChatSource, run: ExtractionRun,
                include: list[int] | None = None) -> list[dict]:
    """Anchors on ``run`` of this chat that touch message blocks and carry a note, a tag or a chronology event in
    ``proceeding`` (plus any anchors named in ``include``, e.g. ones this proceeding uses as evidence). Only this
    proceeding's notes, tags and events are listed; an anchor noted only in another proceeding never appears."""
    view = ChronologyView(proceeding)
    if run.version_id != source.version_id or not view.sc.version_visible(source.version):
        return []

    source_anchors = Anchor.objects.filter(version_id=source.version_id, run=run, kind=Anchor.Kind.TEXT)
    accounts = (
        EventAccount.objects.filter(event__links__proceeding=proceeding)
        .filter(Q(proceeding__isnull=True) | Q(proceeding=proceeding))
        .filter(Q(anchor__in=source_anchors) | Q(evidence_use__anchor__in=source_anchors))
        .select_related("event", "anchor__version", "evidence_use__anchor__version")
        .order_by("event_id", "id")
    )
    events: dict[int, dict[int, dict]] = defaultdict(dict)
    for acc in accounts:
        if not view.account_visible(acc):
            continue
        anchor_id = acc.evidence_use.anchor_id if acc.evidence_use_id else acc.anchor_id
        events[anchor_id][acc.event_id] = {
            "id": acc.event_id, "description": acc.event.description[:300], "date_label": acc.event.date_label,
        }

    noted_here = SourceComment.objects.filter(anchor=OuterRef("pk"), proceeding=proceeding)
    tagged_here = AnchorTag.objects.filter(anchor=OuterRef("pk"), proceeding=proceeding)
    wanted = Q(Exists(noted_here)) | Q(Exists(tagged_here)) | Q(id__in=set(events).union(include or ()))
    anchors = list(source_anchors.filter(wanted).order_by("id"))
    block_keys = {s.get("block_key") for a in anchors for s in a.segments or []} - {None}
    seq_by_block = dict(ChatMessage.objects.filter(
        run=run, block__run=run, block__block_key__in=block_keys,
    ).values_list("block__block_key", "seq"))
    comments: dict[int, list[dict]] = defaultdict(list)
    for c in (SourceComment.objects.filter(proceeding=proceeding, anchor__in=anchors)
              .select_related("created_by").order_by("created_at", "id")):
        comments[c.anchor_id].append({
            "id": c.id, "category": c.category, "body": c.body, "resolved": c.resolved,
            "created_by": c.created_by.get_username() if c.created_by_id else None, "created_at": c.created_at,
        })
    tags: dict[int, list[dict]] = defaultdict(list)
    for t in AnchorTag.objects.filter(proceeding=proceeding, anchor__in=anchors).select_related("tag"):
        tags[t.anchor_id].append({"id": t.id, "tag_id": t.tag_id, "name": t.tag.name, "color": t.tag.color})
    out = []
    for anchor in anchors:
        span = seq_range(anchor, seq_by_block)
        if span is None:
            continue
        out.append({"anchor_id": anchor.id, "from_seq": span[0], "to_seq": span[1], "quote": anchor.quote,
                    "comments": comments.get(anchor.id, []), "tags": tags.get(anchor.id, []),
                    "events": list(events.get(anchor.id, {}).values())})
    out.sort(key=lambda a: (a["from_seq"], a["to_seq"], a["anchor_id"]))
    return out
