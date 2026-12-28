"""Private imports as columns of the side-by-side timeline.

A private import (ChatReview) is never filed, so it has no parse run. Its rows keep the day and the clock as
the export wrote them, without a timezone. Here each row becomes a message read in memory, at its local time as
written (shown as UTC). Confidential and ignored messages stay out of the column's messages (so out of search and
density, as in Search across chats); each of their sections is one folded bar instead (kind "section"), at the time of
its first message, until it is opened (``reveal``). Only the owner of the import can open it; nothing here writes.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta

from django.http import Http404

from caseorg_core.cases.models import Party

from ..models import ChatReview
from ..parsers import dates
from . import people
from .marks import runs_of

PREFIX = "review:"


def is_private(label: str) -> bool:
    return label.startswith(PREFIX)


def review_id(label: str) -> int | None:
    raw = label[len(PREFIX):]
    return int(raw) if raw.isascii() and raw.isdecimal() and 0 < len(raw) <= 12 else None


@dataclass(frozen=True)
class PrivateMessage:
    seq: int
    sent_at: datetime | None
    sent_raw: str
    precision: str
    sender: str
    phone: str
    name: str
    direction: str
    kind: str
    body_text: str
    sender_seq: int | None = None
    sent_local: str = ""
    tz_status: str = "ok"
    edited: bool = False
    media_refs: list = field(default_factory=list)
    line_start: int | None = None
    line_end: int | None = None
    external_id: str = ""
    run_id: None = None
    raw_sha256: str = ""
    section: dict | None = None  # the Confidential / Ignored section it is in (or folds, for kind "section")


@dataclass(frozen=True, eq=False)
class PrivateColumn:
    col: int
    review: ChatReview
    label: str
    messages: list[PrivateMessage]  # timed only, in (sent_at, seq) order
    untimed: int
    private: bool = True
    source: None = None
    run_id: None = None
    offset: timedelta = timedelta(0)
    senders: tuple[tuple[int, int | None], ...] = ()  # (sender_seq, linked party) for the colours
    owner: int | None = None
    folded: dict[int, int] = field(default_factory=dict)  # seq in a folded section -> seq of its bar
    # Case scope (services/case_scope) and the keys of its folds opened in this view.
    scope: object = None
    opened: frozenset = frozenset()
    hidden: dict[int, datetime] = field(default_factory=dict)  # seq -> time, of messages in a folded stretch
    in_folds: dict[str, int] = field(default_factory=dict)  # fold key -> timed messages in it

    def searchable(self) -> list[PrivateMessage]:
        """Messages outside every section and in the case scope: what search and counts may see."""
        return [m for m in self.messages if m.section is None and not (self.scope and self.scope.fold_at(m.sent_at))]

    def fold_count(self, fold) -> int:
        return self.in_folds.get(fold.key, 0)

    @property
    def keys(self) -> list[tuple[datetime, int, int]]:
        cached = self.__dict__.get("_keys")
        if cached is None:
            cached = [(m.sent_at, self.col, m.seq) for m in self.messages]
            object.__setattr__(self, "_keys", cached)
        return cached

    def after(self, key, *, inclusive: bool = False) -> list[PrivateMessage]:
        if key is None:
            return self.messages
        i = (bisect_left if inclusive else bisect_right)(self.keys, key)
        return self.messages[i:]

    def before(self, key) -> list[PrivateMessage]:
        return self.messages[:bisect_left(self.keys, key)][::-1]

    def find(self, seq: int) -> PrivateMessage | None:
        """The message, or for one inside a folded section, that section's bar."""
        seq = self.folded.get(seq, seq)
        return next((m for m in self.messages if m.seq == seq), None)


def local_time(row: dict) -> tuple[datetime | None, str]:
    """The row's day and clock as written, or None when either is missing or unreadable."""
    day, clock = row.get("day"), row.get("clock")
    if not day or not clock:
        return None, "minute"
    try:
        d = date.fromisoformat(day)
        h, mi, s = dates.parse_time(clock)
        return datetime(d.year, d.month, d.day, h, mi, s or 0, tzinfo=UTC), "second" if s is not None else "minute"
    except (ValueError, dates.BadTimestamp):
        return None, "minute"


_local = local_time


def _sections(review: ChatReview, rows: list[dict], reveal) -> dict[int, dict]:
    """seq -> summary of its section for every marked message; ``open`` when the section is in ``reveal``.

    Each stretch of consecutive messages in a section folds into its own bar (``first_timed``, ``count``), at the time
    of its first message with a time, so a section with stretches far apart does not move messages in time."""
    from . import sections as svc

    by_seq = {r["seq"]: r for r in rows}
    out: dict[int, dict] = {}
    for s in review.sections.all():
        p = svc.payload(s, by_seq)
        for a, b in runs_of(s.seqs()):
            part = range(a, b + 1)
            timed = sorted((at, q) for q in part if q in by_seq and (at := local_time(by_seq[q])[0]) is not None)
            info = {"id": s.id, "status": s.status, "label": p["label"], "count": len(part), "total": p["count"],
                    "first_timed": timed[0][1] if timed else None, "open": s.id in reveal}
            for seq in part:
                out[seq] = info
    return out


def column(proceeding, user, col: int, label: str, reveal=frozenset(), scope=None, opened=frozenset()) -> PrivateColumn:
    """The import named by ``label`` (review:<id>), when ``user`` owns it in ``proceeding``; else 404.

    ``reveal``: ids of sections shown message by message; every other section is one folded bar. ``scope``: the case
    scope; messages in its folds are left out unless the fold's key is in ``opened``."""
    pk = review_id(label)
    review = (ChatReview.objects.defer("original").filter(owner=user, proceeding=proceeding, pk=pk).first()
              if pk else None)
    if review is None:
        raise Http404("One or more chats are not in this proceeding")
    rows = people.sender_rows(review.rows)
    links = dict(review.people.values_list("sender_seq", "party_id"))
    names = dict(Party.objects.filter(id__in=set(links.values())).values_list("id", "name"))
    owner = review.owner_seq or next((r.get("sender_seq") for r in rows if r.get("direction") == "sent"), None)
    held = _sections(review, rows, reveal)
    times = {r["seq"]: _local(r)[0] for r in rows}

    def closed(at) -> bool:
        f = scope.fold_at(at) if scope and at is not None else None
        return f is not None and f.key not in opened

    # Each folded stretch of a section is one bar, at its first timed message that is not itself folded away out of
    # the case scope: a stretch that crosses the edge of an out-of-scope fold keeps its bar on the side in scope.
    stretches: dict[int, list[int]] = {}
    for seq, info in held.items():
        if not info["open"]:
            stretches.setdefault(id(info), []).append(seq)
    bars = {}
    for key, seqs in stretches.items():
        shown = sorted((times[q], q) for q in seqs if times.get(q) is not None and not closed(times[q]))
        if shown:
            bars[key] = shown[0][1]
    folded = {seq: bars[id(info)] for seq, info in held.items() if id(info) in bars}
    timed, untimed = [], 0
    hidden, in_folds = {}, {}
    for r in rows:
        section = held.get(r["seq"])
        if section is None and str(r["seq"]) in review.marks:
            continue  # a mark outside every section (not expected): kept out, as before
        at, precision = _local(r)
        if at is None:
            untimed += section is None
            continue
        fold = scope.fold_at(at) if scope else None
        if fold is not None:
            in_folds[fold.key] = in_folds.get(fold.key, 0) + 1
            if fold.key not in opened:
                hidden[r["seq"]] = at
                continue
        if section is not None and not section["open"]:
            if bars.get(id(section)) != r["seq"]:
                continue
            timed.append(PrivateMessage(
                seq=r["seq"], sent_at=at, sent_raw=r.get("time", ""), precision=precision, sender="", phone="",
                name="", direction="", kind="section", body_text=section["label"], sent_local=at.replace(tzinfo=None).isoformat(),
                section=section))
            continue
        sender_seq = r.get("sender_seq")
        # No owner chosen yet: the direction stays unknown, as in the import itself.
        direction = r.get("direction") or ("" if owner is None else "sent" if sender_seq == owner else "received")
        timed.append(PrivateMessage(
            seq=r["seq"], sent_at=at, sent_raw=r.get("time", ""), precision=precision, sender=r["sender"],
            phone=r.get("phone", ""), name=names.get(links.get(sender_seq), "") or r["sender"],
            direction=direction, kind=r.get("kind") or "text", body_text=r["body"], sender_seq=sender_seq,
            sent_local=at.replace(tzinfo=None).isoformat(), section=section,
        ))
    timed.sort(key=lambda m: (m.sent_at, m.seq))
    seen = {m.sender_seq for m in timed if m.sender_seq is not None and m.kind not in ("system", "section")}
    senders = tuple((seq, links.get(seq)) for seq in sorted(seen))
    return PrivateColumn(col, review, label, timed, untimed, senders=senders, owner=owner, folded=folded,
                         scope=scope, opened=opened, hidden=hidden, in_folds=in_folds)


def column_payload(c: PrivateColumn) -> dict:
    shown = c.searchable()
    first = shown[0].sent_at if shown else None
    last = shown[-1].sent_at if shown else None
    precisions = {m.precision for m in shown}
    return {
        "col": c.col, "label": c.label, "version": None, "title": c.review.name, "platform": "other",
        "platform_label": "Private import", "status": "ready", "generation": None,
        "timezone": "UTC", "timezone_confirmed": True, "offset_seconds": 0,
        "message_count": len(shown) + c.untimed, "untimed_count": c.untimed,
        "coverage_start": first, "coverage_end": last,
        "precision": "mixed" if len(precisions) > 1 else (next(iter(precisions)) if precisions else None),
        "flags": [], "private": True, "review": c.review.pk,
        "translation": None, "translation_layers": [],
        # Same keys as the import's People & colours, so a person keeps their colour here.
        "senders": [{"key": str(seq), "party": party} for seq, party in c.senders],
        "owner": str(c.owner) if c.owner is not None else None,
    }
