"""Checks inside one export (plan §9.2): things in a chat's own order and times that are worth a look.

Computed on request from one reading of the chat; nothing is stored. Three checks, each a plain rule that the
answer states in words:

- ``backwards``: a message whose time is earlier than the time of the message before it in the export.
- ``duplicate``: a message with the same sender, time and text as one shortly before it.
- ``silence``: a gap between two messages that is much longer than this chat's usual gaps.

A flag is a place to look at, not a finding. Each has ordinary causes (a clock change, a phone that was offline,
the same words sent twice, a holiday), and the wording says so.
"""

from __future__ import annotations

from datetime import timedelta

from ..models import ChatMessage
from . import compare as engine

BACKWARDS, DUPLICATE, SILENCE = "backwards", "duplicate", "silence"
LABELS = {BACKWARDS: "Time goes backwards", DUPLICATE: "Possible duplicate", SILENCE: "Unusually long silence"}
NEAR = 5  # how many messages back a duplicate is looked for
MIN_GAPS = 20  # fewer gaps than this say too little about what is usual
PERCENTILE = 0.9
TIMES = 10
FLOOR = timedelta(hours=24)
NOT_TEXT = (ChatMessage.Kind.MEDIA, ChatMessage.Kind.MEDIA_MISSING, ChatMessage.Kind.SYSTEM)
NOTE = ("These are places to look at, not conclusions. Each can have an ordinary cause: a clock or time zone "
        "change, a phone that was offline, the same words sent twice, or a quiet period.")


def span(seconds: float) -> str:
    """"3 days 4 hours", "2 hours 5 minutes", "40 seconds"."""
    s = int(abs(seconds))
    parts = []
    for size, word in ((86400, "day"), (3600, "hour"), (60, "minute"), (1, "second")):
        n, s = divmod(s, size)
        if n:
            parts.append(f"{n} {word}{'' if n == 1 else 's'}")
    return " ".join(parts[:2]) or "0 seconds"


def _flag(kind: str, m, earlier, detail: str) -> dict:
    return {"kind": kind, "label": LABELS[kind], "seq": m.seq, "earlier_seq": earlier.seq, "at": m.sent_at,
            "local": m.sent_local, "sender": m.sender, "detail": detail}


def backwards(messages) -> list[dict]:
    out, prev = [], None
    for m in messages:
        if m.sent_at is None:
            continue
        if prev is not None and m.sent_at < prev.sent_at:
            detail = (f"Message {m.seq} is timed {span((prev.sent_at - m.sent_at).total_seconds())} before message "
                      f"{prev.seq}, which comes before it in the export.")
            if m.tz_status != "ok" or prev.tz_status != "ok":
                detail += " One of the two times falls on a clock change."
            out.append(_flag(BACKWARDS, m, prev, detail))
        prev = m
    return out


def duplicates(messages) -> list[dict]:
    out, recent = [], []
    for m in messages:
        key = None
        if m.kind not in NOT_TEXT and m.sent_at is not None:
            text = engine.normalise(m.body_text or "").key
            if text and not text.startswith("["):
                key = (m.sender, m.phone, m.sent_at, text)
        twin = next((p for k, p in reversed(recent) if key is not None and k == key), None)
        if twin is not None:
            where = "right before it" if twin.seq == m.seq - 1 else f"{m.seq - twin.seq} messages before it"
            exact = "to the second" if m.precision == "second" else "to the minute"
            out.append(_flag(DUPLICATE, m, twin, f"Message {m.seq} has the same sender, time ({exact}) and text as "
                                                 f"message {twin.seq}, {where}."))
        recent = [*recent, (key, m)][-NEAR:]
    return out


def usual_gap(gaps: list[float]) -> float | None:
    """The gap that 90% of the chat's gaps are not longer than; None when there are too few to say. With 20 gaps
    or more, one or two very long silences do not move it, so they can still stand out against it."""
    if len(gaps) < MIN_GAPS:
        return None
    ordered = sorted(gaps)
    return ordered[min(len(ordered) - 1, int(PERCENTILE * len(ordered)))]


def silences(messages) -> tuple[list[dict], dict]:
    timed = [m for m in messages if m.sent_at is not None]
    pairs = [(a, b, (b.sent_at - a.sent_at).total_seconds()) for a, b in zip(timed, timed[1:])]
    usual = usual_gap([g for _, _, g in pairs if g >= 0])
    if usual is None:
        return [], {"checked": False, "text": f"Silences are not checked: the chat has fewer than {MIN_GAPS + 1} "
                                              "timed messages, too few to say what is usual for it."}
    limit = max(TIMES * usual, FLOOR.total_seconds())
    rule = {"checked": True, "usual_seconds": int(usual), "limit_seconds": int(limit),
            "text": f"A silence is flagged when it is longer than {TIMES} times the gap that "
                    f"{int(PERCENTILE * 100)}% of this chat's gaps do not exceed ({span(usual)}), and longer than "
                    f"{span(FLOOR.total_seconds())}. For this chat that is {span(limit)}."}
    out = [_flag(SILENCE, b, a, f"{span(g)} pass between message {a.seq} and message {b.seq}. Longer than "
                                f"{span(limit)} is unusual for this chat.")
           for a, b, g in pairs if g > limit]
    return out, rule


def check(run_id: int | None) -> dict:
    """Every flag of one reading, in export order."""
    messages = list(ChatMessage.objects.filter(run_id=run_id).order_by("seq").only(
        "seq", "sender", "phone", "sent_at", "sent_local", "precision", "tz_status", "kind", "body_text"))
    quiet, silence_rule = silences(messages)
    flags = sorted([*backwards(messages), *duplicates(messages), *quiet], key=lambda f: (f["seq"], f["kind"]))
    rules = [
        {"kind": BACKWARDS, "label": LABELS[BACKWARDS], "checked": True,
         "text": "A message is flagged when its time is earlier than the time of the message before it in the "
                 "export."},
        {"kind": DUPLICATE, "label": LABELS[DUPLICATE], "checked": True,
         "text": f"A message is flagged when one of the {NEAR} messages before it has the same sender, time and "
                 "text. Attachments without text and system notices are left out."},
        {"kind": SILENCE, "label": LABELS[SILENCE], **silence_rule},
    ]
    return {"messages": len(messages), "flags": flags, "rules": rules, "note": NOTE,
            "counts": {k: sum(f["kind"] == k for f in flags) for k in LABELS}}
