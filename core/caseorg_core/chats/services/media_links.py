"""Which message sent which file of a chat export.

Two ways only:

- **exact name**: the message names the file ("IMG-20241013-WA0001.jpg (file attached)") and exactly one file of the
  export has that name. Linked at once.
- **numbering**: the export says "<Media omitted>" yet holds files. WhatsApp numbers a day's files in order
  (``IMG-20241013-WA0001``), so when a day has as many unnamed media messages as unlinked files dated that day, and
  their kinds agree, they are paired in order. This is only a suggestion until the user confirms it.

Nothing else is guessed: a file no message names, and a name whose file the export lacks, are listed.
A link points at its message by number and by the sha256 of its original bytes, so it is found again after a re-read.
"""

from __future__ import annotations

import re
from collections import defaultdict

from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from ..models import ChatMediaFile, ChatMediaLink, ChatMessage, ChatSource
from . import visible

Match, Status, Kind = ChatMediaLink.Match, ChatMediaLink.Status, ChatMediaFile.Kind
LIVE = (Status.SUGGESTED, Status.CONFIRMED)

# Android: IMG-20241013-WA0001.jpg. iPhone: 00000012-PHOTO-2024-01-05-21-14-03.jpg.
ANDROID_RE = re.compile(r"^[A-Z]{3}-(\d{4})(\d{2})(\d{2})-WA(\d+)\.\w+$")
IOS_RE = re.compile(r"^(\d+)-[A-Z]+-(\d{4})-(\d{2})-(\d{2})-\d{2}-\d{2}-\d{2}\.\w+$")
OMITTED_RE = re.compile(r"^‎?(?:<Media omitted>|(image|video|audio|sticker|GIF|document|Contact card) omitted)$")
WANTED = {"image": {Kind.PHOTO}, "video": {Kind.VIDEO}, "audio": {Kind.AUDIO}, "sticker": {Kind.PHOTO},
          "GIF": {Kind.PHOTO, Kind.VIDEO}, "document": {Kind.OTHER, Kind.PHOTO, Kind.AUDIO, Kind.VIDEO}}

NOTES = {
    "export_without_media": "The export was made without media",
    "unavailable": "No longer available (view-once or expired)",
    "not_included": "Media not included in the export",
    "not_in_export": "Named but not in this export",
    "not_available": "File unavailable in this case",
    "left_out": "In the export but left out",
}


class LinkError(Exception):
    pass


def note_for(kind: str, body: str) -> dict | None:
    """What a media placeholder means, in words. None for a message that is not one."""
    if kind != ChatMessage.Kind.MEDIA_MISSING:
        return None
    first = body.split("\n", 1)[0].strip().lstrip("‎")
    code = "unavailable" if first == "null" else "export_without_media" if OMITTED_RE.match(first) else "not_included"
    return {"code": code, "text": NOTES[code]}


def numbering_key(name: str) -> tuple[str, int] | None:
    """(date in the name as YYYY-MM-DD, the app's running number), or None for a name without them."""
    m = ANDROID_RE.match(name)
    if m:
        return f"{m[1]}-{m[2]}-{m[3]}", int(m[4])
    m = IOS_RE.match(name)
    if m:
        return f"{m[2]}-{m[3]}-{m[4]}", int(m[1])
    return None


def _media_messages(run_id: int):
    return (ChatMessage.objects.filter(run_id=run_id)
            .filter(~Q(media_refs=[]) | Q(kind=ChatMessage.Kind.MEDIA_MISSING))
            .only("seq", "raw_sha256", "media_refs", "kind", "body_text", "sent_local").order_by("seq"))


def resolve(links: list[ChatMediaLink], run_id: int | None) -> dict[int, int]:
    """link id -> the message's number in this reading. A link whose message kept its number resolves to it; one
    whose number changed resolves only when those bytes are a single message in this reading."""
    if run_id is None or not links:
        return {}
    seqs: dict[str, list[int]] = defaultdict(list)
    rows = ChatMessage.objects.filter(run_id=run_id, raw_sha256__in={k.raw_sha256 for k in links})
    for seq, sha in rows.values_list("seq", "raw_sha256"):
        seqs[sha].append(seq)
    out = {}
    for link in links:
        found = seqs.get(link.raw_sha256) or []
        if link.seq in found:
            out[link.id] = link.seq
        elif len(found) == 1:
            out[link.id] = found[0]
    return out


def relink(source: ChatSource) -> dict:
    """Bring the links to the current reading, then add what the two rules find. Safe to run again."""
    run_id = source.current_run_id
    counts = {"moved": 0, "exact": 0, "suggested": 0}
    if run_id is None:
        return counts
    links = list(ChatMediaLink.objects.filter(source=source))
    now_at = resolve(links, run_id)
    for link in links:
        seq = now_at.get(link.id)
        if seq is not None and seq != link.seq:
            try:
                with transaction.atomic():
                    ChatMediaLink.objects.filter(id=link.id).update(seq=seq)
                link.seq = seq
                counts["moved"] += 1
            except IntegrityError:  # the same file is already linked to that message
                pass

    files = list(ChatMediaFile.objects.filter(source=source).order_by("name", "id"))
    by_name: dict[str, list[ChatMediaFile]] = defaultdict(list)
    for f in files:
        by_name[f.name].append(f)
    messages = list(_media_messages(run_id))
    linked_files = {k.media_id for k in links if k.status in LIVE}
    linked_msgs = {(k.seq, k.raw_sha256) for k in links if k.status in LIVE}

    for m in messages:
        for ref in m.media_refs or []:
            found = by_name.get(ref.get("name") or "") or []
            if len(found) != 1:
                continue
            _, made = ChatMediaLink.objects.get_or_create(
                source=source, media=found[0], raw_sha256=m.raw_sha256, seq=m.seq,
                defaults={"match": Match.EXACT_NAME, "status": Status.CONFIRMED})
            counts["exact"] += made
            linked_files.add(found[0].id)
            linked_msgs.add((m.seq, m.raw_sha256))

    counts["suggested"] = _suggest(source, files, messages, linked_files, linked_msgs)
    return counts


def _suggest(source, files, messages, linked_files: set, linked_msgs: set) -> int:
    by_day_files: dict[str, list[tuple[int, ChatMediaFile]]] = defaultdict(list)
    for f in files:
        key = numbering_key(f.name) if f.id not in linked_files else None
        if key:
            by_day_files[key[0]].append((key[1], f))
    if not by_day_files:
        return 0
    by_day_msgs: dict[str, list[tuple[ChatMessage, set | None]]] = defaultdict(list)
    for m in messages:
        if m.kind != ChatMessage.Kind.MEDIA_MISSING or m.media_refs or (m.seq, m.raw_sha256) in linked_msgs:
            continue
        hit = OMITTED_RE.match(m.body_text.split("\n", 1)[0].strip())
        if hit and m.sent_local:
            by_day_msgs[m.sent_local[:10]].append((m, WANTED.get(hit[1]) if hit[1] else None))
    made = 0
    for day, numbered in by_day_files.items():
        waiting = by_day_msgs.get(day) or []
        numbered.sort(key=lambda p: (p[0], p[1].name))
        if len(waiting) != len(numbered):
            continue
        if any(wanted is not None and f.kind not in wanted for (_, f), (_, wanted) in zip(numbered, waiting)):
            continue
        for (_, f), (m, _) in zip(numbered, waiting):
            _, created = ChatMediaLink.objects.get_or_create(
                source=source, media=f, raw_sha256=m.raw_sha256, seq=m.seq,
                defaults={"match": Match.NUMBERING, "status": Status.SUGGESTED})
            made += created
    return made


def decide(proceeding, source: ChatSource, link_id: int, decision: str, user, *, run_id=None) -> ChatMediaLink:
    """Confirm or reject a numbering suggestion (or think again about one already decided)."""
    if decision not in (Status.CONFIRMED, Status.REJECTED):
        raise LinkError("Choose confirm or reject.")
    with transaction.atomic():
        link = (ChatMediaLink.objects.select_for_update()
                .filter(id=link_id, source=source, media__in=visible.media(proceeding)).first())
        if link is None:
            raise LinkError("No such link in this chat.")
        if link.pk not in resolve([link], run_id if run_id is not None else source.current_run_id):
            raise LinkError("This file link is not part of the selected reading.")
        if link.match != Match.NUMBERING:
            raise LinkError("This link comes from the file's name in the message; there is nothing to decide.")
        link.status, link.decided_by, link.decided_at = decision, user, timezone.now()
        link.save(update_fields=["status", "decided_by", "decided_at"])
    return link


def missing_names(run_id: int | None, names: set[str], left_out: dict[str, str] | None = None,
                  *, unavailable: set[str] | None = None) -> list[dict]:
    """Explain missing files using only names already in the visible message."""
    left_out = left_out or {}
    if run_id is None:
        return []
    out = []
    for m in ChatMessage.objects.filter(run_id=run_id).exclude(media_refs=[]).only("seq", "media_refs").order_by("seq"):
        for ref in m.media_refs:
            name = ref.get("name") or ""
            if name and name not in names:
                if unavailable and name in unavailable:
                    out.append({"seq": m.seq, "name": name, "code": "not_available", "text": NOTES["not_available"]})
                elif name in left_out:
                    text = f"{NOTES['left_out']}: {left_out[name].rstrip('.').lower()}"
                    out.append({"seq": m.seq, "name": name, "code": "left_out", "text": text})
                else:
                    out.append({"seq": m.seq, "name": name, "code": "not_in_export", "text": NOTES["not_in_export"]})
    return out
