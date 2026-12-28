"""Runs of messages marked "not for court" inside a chat (plan C7d): setting, removing, finding them again.

``marked(source, run_id)`` answers, for any reading of the chat, which messages carry a mark in force. A mark is
found again in a reading two ways, and a message found either way is marked:

- by bytes: when the reading is of the same chat file, every message that overlaps the marked byte range. A later
  reading that splits or joins messages differently still marks what those bytes became;
- by message: the message with the same original bytes (sha256) at the same number; when the number moved, every
  message with those bytes. Two identical messages are then both marked rather than guessing which was meant.

What a mark means for each use of the chat is decided in ``review.policy`` (court papers and hosted AI leave the
messages out or refuse; the user's own views and a local AI are unaffected). Nothing here edits a message.
"""

from __future__ import annotations

from collections import defaultdict

from django.db import transaction
from django.utils import timezone

from caseorg_core import audit
from caseorg_core.audit import actions
from caseorg_core.citations import services as citations
from caseorg_core.extraction.models import ExtractionRun

from ..models import ChatMessage, ChatParseSettings, ChatPrivilegeMark, ChatPrivilegeMarkLog, ChatSource
from . import anchors as chat_anchors

MAX_MESSAGES = chat_anchors.MAX_MESSAGES
MAX_REASON = 2000
MAX_NAME = 200
BATCH = 1000
Action = ChatPrivilegeMarkLog.Action


class MarkError(ValueError):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def active(source: ChatSource | int):
    source_id = source if isinstance(source, int) else source.id
    return ChatPrivilegeMark.objects.filter(source_id=source_id, removed_at__isnull=True)


def _member_sha(run_id: int) -> str | None:
    """Which chat file a reading is of: the sha256 of the chat text inside a zip, "" when the stored file is the chat
    itself. None when the reading recorded no settings (its bytes are then not compared)."""
    return ChatParseSettings.objects.filter(run_id=run_id).values_list("member_sha256", flat=True).first()


def marked(source: ChatSource | int, run_id: int | None, marks=None) -> dict[int, list[int]]:
    """{message number in this reading: [ids of the marks in force on it]}."""
    marks = list(active(source)) if marks is None else list(marks)
    out: dict[int, list[int]] = defaultdict(list)
    if run_id is None or not marks:
        return {}
    member = _member_sha(run_id)
    for mark in marks:
        found: set[int] = set()
        if member is not None and mark.byte_end > mark.byte_start and mark.member_sha256 == member:
            found.update(ChatMessage.objects.filter(run_id=run_id, byte_start__lt=mark.byte_end,
                                                    byte_end__gt=mark.byte_start).values_list("seq", flat=True))
        pairs = [(int(seq), sha) for seq, sha in mark.messages or []]
        for i in range(0, len(pairs), BATCH):
            part = pairs[i:i + BATCH]
            here: dict[str, list[int]] = defaultdict(list)
            rows = ChatMessage.objects.filter(run_id=run_id, raw_sha256__in={sha for _, sha in part})
            for seq, sha in rows.values_list("seq", "raw_sha256"):
                here[sha].append(seq)
            for seq, sha in part:
                seqs = here.get(sha) or []
                found.update([seq] if seq in seqs else seqs)
        for seq in found:
            out[seq].append(mark.id)
    return {seq: sorted(ids) for seq, ids in sorted(out.items())}


def marked_seqs(source: ChatSource | int, run_id: int | None) -> set[int]:
    return set(marked(source, run_id))


def runs_of(seqs) -> list[tuple[int, int]]:
    """Consecutive numbers as (first, last) runs, for saying "messages 4–9" instead of six numbers."""
    out: list[list[int]] = []
    for seq in sorted(set(seqs)):
        if out and seq == out[-1][1] + 1:
            out[-1][1] = seq
        else:
            out.append([seq, seq])
    return [(a, b) for a, b in out]


def runs_text(seqs) -> str:
    parts = [f"{a}" if a == b else f"{a}–{b}" for a, b in runs_of(seqs)]
    return ("message " if len(parts) == 1 and "–" not in parts[0] else "messages ") + ", ".join(parts)


def set_mark(*, source: ChatSource, run: ExtractionRun, from_seq: int, to_seq: int, user,
             reason: str = "", name: str = "") -> ChatPrivilegeMark:
    """Mark whole messages from_seq..to_seq of ``run`` as not for court. ``name`` shows in the chat timeline list."""
    if from_seq > to_seq:
        raise MarkError("The run ends before it starts.")
    if to_seq - from_seq + 1 > MAX_MESSAGES:
        raise MarkError(f"Mark at most {MAX_MESSAGES} messages at a time.")
    reason = (reason or "").strip()[:MAX_REASON]
    name = (name or "").strip()[:MAX_NAME]
    with transaction.atomic():
        ChatSource.objects.select_for_update().filter(id=source.id).first()
        rows = list(ChatMessage.objects.filter(run=run, seq__gte=from_seq, seq__lte=to_seq).order_by("seq")
                    .values_list("seq", "raw_sha256", "byte_start", "byte_end"))
        if not rows or rows[0][0] != from_seq or rows[-1][0] != to_seq:
            raise MarkError("Those messages are not in this reading of the chat.", 404)
        try:
            anchor, _ = chat_anchors.message_anchor(source=source, run=run, from_seq=from_seq, to_seq=to_seq,
                                                    user=user)
        except citations.AnchorError:
            anchor = None  # no message in the run has text to cite: the mark still holds by number and bytes
        member = _member_sha(run.id)
        mark = ChatPrivilegeMark.objects.create(
            source=source, anchor=anchor, generation=run.generation, from_seq=from_seq, to_seq=to_seq,
            messages=[[seq, sha] for seq, sha, _, _ in rows], member_sha256=member or "",
            # Without the reading's settings the bytes can't be told apart later: an empty range matches nothing.
            byte_start=min(r[2] for r in rows) if member is not None else 0,
            byte_end=max(r[3] for r in rows) if member is not None else 0, reason=reason, name=name,
            created_by=user)
        ChatPrivilegeMarkLog.objects.create(mark=mark, action=Action.SET, reason=reason, name=name, created_by=user)
        _audit(user, actions.CHAT_MARK_SET, source, mark)
    return mark


def rename(*, source: ChatSource, mark_id: int, user, name: str) -> ChatPrivilegeMark:
    """Give a mark in force a new name (blank: named by its messages). Logged; the messages it covers never change."""
    with transaction.atomic():
        mark = ChatPrivilegeMark.objects.select_for_update().filter(id=mark_id, source=source).first()
        if mark is None:
            raise MarkError("No such mark in this chat.", 404)
        if mark.removed_at is not None:
            raise MarkError("This mark was removed.", 409)
        mark.name = (name or "").strip()[:MAX_NAME]
        mark.save(update_fields=["name"])
        ChatPrivilegeMarkLog.objects.create(mark=mark, action=Action.RENAMED, name=mark.name, created_by=user)
        _audit(user, actions.CHAT_MARK_RENAMED, source, mark)
    return mark


def remove(*, source: ChatSource, mark_id: int, user, reason: str = "") -> ChatPrivilegeMark:
    """Take a mark off. The row stays, with who removed it and when, and the removal is logged."""
    with transaction.atomic():
        mark = ChatPrivilegeMark.objects.select_for_update().filter(id=mark_id, source=source).first()
        if mark is None:
            raise MarkError("No such mark in this chat.", 404)
        if mark.removed_at is not None:
            raise MarkError("This mark was already removed.", 409)
        mark.removed_at, mark.removed_by = timezone.now(), user
        mark.save(update_fields=["removed_at", "removed_by"])
        ChatPrivilegeMarkLog.objects.create(mark=mark, action=Action.REMOVED, name=mark.name,
                                            reason=(reason or "").strip()[:MAX_REASON], created_by=user)
        _audit(user, actions.CHAT_MARK_REMOVED, source, mark)
    return mark


def _audit(user, action: str, source: ChatSource, mark: ChatPrivilegeMark) -> None:
    # Message numbers only: never the messages' text or the reason.
    audit.record(user, action, target=source.version.evidence_item,
                 detail={"chat_source": source.id, "mark": mark.id, "from_message": mark.from_seq,
                         "to_message": mark.to_seq})


def _name(user) -> str | None:
    return user.get_username() if user is not None else None


def payload(source: ChatSource, run: ExtractionRun | None) -> dict:
    """The chat's marks in force with where each is in this reading, and the log of every setting and removal."""
    marks = list(active(source).select_related("created_by"))
    by_mark: dict[int, list[int]] = defaultdict(list)
    found = marked(source, run.id if run is not None else None, marks)
    for seq, ids in found.items():
        for mark_id in ids:
            by_mark[mark_id].append(seq)
    log = (ChatPrivilegeMarkLog.objects.filter(mark__source=source).select_related("created_by", "mark")
           .order_by("-created_at", "-id")[:200])
    return {
        "generation": run.generation if run is not None else None,
        "label": "Not for court",
        "marks": [{
            "id": m.id, "anchor_id": m.anchor_id, "name": m.name, "reason": m.reason, "created_by": _name(m.created_by),
            "created_at": m.created_at, "marked_in": {"generation": m.generation, "from_seq": m.from_seq,
                                                       "to_seq": m.to_seq, "messages": len(m.messages or [])},
            "runs": [list(r) for r in runs_of(by_mark.get(m.id, []))], "found": len(by_mark.get(m.id, [])),
        } for m in marks],
        "seqs": sorted(found),
        "log": [{"id": e.id, "mark": e.mark_id, "action": e.action, "action_label": e.get_action_display(),
                 "name": e.name, "reason": e.reason, "by": _name(e.created_by), "at": e.created_at,
                 "from_seq": e.mark.from_seq, "to_seq": e.mark.to_seq, "generation": e.mark.generation}
                for e in log],
    }
