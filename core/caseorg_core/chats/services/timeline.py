"""Several chats merged into one time-ordered stream (the side-by-side timeline).

Every message has an effective time ``at`` = ``sent_at`` + the chat's clock offset. The global order is
``(at, col, seq)`` where ``col`` is the chat's position in the requested column list, so two messages
at the same instant always come out in the same order. Messages without a timestamp have no place in
the stream; they are only counted per column.

Pages are keyset queries per column on the ``(run, sent_at, seq)`` index, with the bound shifted by that
column's offset, merged here. Nothing in this module writes.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from django.db.models import Count, DateTimeField, DurationField, ExpressionWrapper, F, Max, Min, Q, QuerySet, Value
from django.db.models.functions import Trunc

from ..models import ChatMessage, ChatSource
from . import dedup, people

# (at, col, seq): one position in the merged stream.
Key = tuple[datetime, int, int]

CURSOR_RE = re.compile(r"^(\d{8}T\d{6}\.\d{6})Z~(\d{1,2})~(\d{1,9})$")
MSG_ID_RE = re.compile(r"^(\d{1,2}):(\d{1,9})$")


class BadCursor(ValueError):
    pass


@dataclass(frozen=True)
class Column:
    col: int
    source: ChatSource
    # Case scope (services/case_scope): its folds; ``opened`` holds the keys of folds shown message by message.
    scope: object = None
    opened: frozenset = frozenset()

    @property
    def run_id(self) -> int | None:
        return self.source.current_run_id

    @property
    def offset(self) -> timedelta:
        return timedelta(seconds=self.source.clock_offset_seconds)


# ------------------------------------------------------------------ cursors


def encode_cursor(key: Key) -> str:
    at, col, seq = key
    return f"{at.astimezone(UTC):%Y%m%dT%H%M%S.%f}Z~{col}~{seq}"


def decode_cursor(value: str, columns: int) -> Key:
    m = CURSOR_RE.match(value or "")
    if not m:
        raise BadCursor("Malformed cursor")
    try:
        at = datetime.strptime(m.group(1), "%Y%m%dT%H%M%S.%f").replace(tzinfo=UTC)
    except ValueError as exc:
        raise BadCursor("Malformed cursor") from exc
    col = int(m.group(2))
    if col >= columns:
        raise BadCursor("Cursor names a column that is not in this timeline")
    return at, col, int(m.group(3))


def message_id(col: int, seq: int) -> str:
    return f"{col}:{seq}"


# ------------------------------------------------------------------ keyset queries


def _timed(c: Column) -> QuerySet[ChatMessage]:
    if c.run_id is None:
        return ChatMessage.objects.none()
    return ChatMessage.objects.filter(run_id=c.run_id, sent_at__isnull=False)


def _private(c) -> bool:
    return getattr(c, "private", False)


def _closed(c) -> list:
    """Out-of-scope folds of the case that are folded (not opened) in this view."""
    return [f for f in c.scope.folds if f.key not in c.opened] if c.scope else []


def _paged(c: Column) -> QuerySet[ChatMessage]:
    """Timed messages shown in the stream: without those in a folded out-of-scope stretch."""
    hide = c.scope.out_q(offset=c.offset, folds=_closed(c)) if c.scope else None
    return _timed(c) if hide is None else _timed(c).exclude(hide)


def _in_scope(c: Column) -> QuerySet[ChatMessage]:
    """Timed messages in the case scope: what search and the day strip count, folded or opened alike."""
    out = c.scope.out_q(offset=c.offset) if c.scope else None
    return _timed(c) if out is None else _timed(c).exclude(out)


def fold_counts(columns: list, scope) -> list[dict]:
    """The case scope's folds that hold messages of these chats, each with its count per column."""
    folds = scope.folds if scope else []
    if not folds:
        return []
    per_column = []  # one query per filed column, counting every fold at once
    for c in columns:
        if _private(c):
            per_column.append([c.fold_count(f) for f in folds])
        else:
            got = _timed(c).aggregate(**{f"f{i}": Count("id", filter=f.q(offset=c.offset)) for i, f in enumerate(folds)})
            per_column.append([got[f"f{i}"] for i in range(len(folds))])
    out = []
    for i, f in enumerate(folds):
        counts = [col[i] for col in per_column]
        if any(counts):
            out.append({**f.payload(), "counts": counts, "open": f.key in columns[0].opened})
    return out


def _after(c: Column, key: Key | None, *, inclusive: bool = False) -> QuerySet[ChatMessage]:
    """This column's messages after ``key`` (at or after it when inclusive), oldest first."""
    if _private(c):
        return c.after(key, inclusive=inclusive)
    qs = _paged(c)
    if key is not None:
        at, kcol, kseq = key
        t = at - c.offset
        if c.col > kcol:
            qs = qs.filter(sent_at__gte=t)
        elif c.col < kcol:
            qs = qs.filter(sent_at__gt=t)
        else:
            same = Q(seq__gte=kseq) if inclusive else Q(seq__gt=kseq)
            qs = qs.filter(Q(sent_at__gt=t) | (Q(sent_at=t) & same))
    return qs.order_by("sent_at", "seq")


def _before(c: Column, key: Key) -> QuerySet[ChatMessage]:
    """This column's messages strictly before ``key``, newest first."""
    if _private(c):
        return c.before(key)
    at, kcol, kseq = key
    t = at - c.offset
    qs = _paged(c)
    if c.col < kcol:
        qs = qs.filter(sent_at__lte=t)
    elif c.col > kcol:
        qs = qs.filter(sent_at__lt=t)
    else:
        qs = qs.filter(Q(sent_at__lt=t) | Q(sent_at=t, seq__lt=kseq))
    return qs.order_by("-sent_at", "-seq")


def _rows(columns: list[Column], per_column, n: int, *, reverse: bool = False) -> list[tuple[Key, ChatMessage]]:
    rows = []
    for c in columns:
        rows += [((m.sent_at + c.offset, c.col, m.seq), m) for m in per_column(c)[:n]]
    rows.sort(key=lambda r: r[0], reverse=reverse)
    return rows


def _any_before(columns: list[Column], key: Key) -> bool:
    return any(_exists(_before(c, key)) for c in columns)


def _any_after(columns: list[Column], key: Key, *, inclusive: bool = False) -> bool:
    return any(_exists(_after(c, key, inclusive=inclusive)) for c in columns)


def _exists(found) -> bool:
    return bool(found) if isinstance(found, list) else found.exists()


@dataclass
class Page:
    rows: list[tuple[Key, ChatMessage]]
    has_before: bool
    has_after: bool
    anchor: str | None = None


def page_after(columns: list[Column], key: Key | None, limit: int) -> Page:
    rows = _rows(columns, lambda c: _after(c, key), limit + 1)
    has_after = len(rows) > limit
    rows = rows[:limit]
    if rows:
        has_before = _any_before(columns, rows[0][0])
    else:
        has_before = key is not None and _any_before(columns, key)
    return Page(rows, has_before, has_after)


def page_before(columns: list[Column], key: Key, limit: int) -> Page:
    rows = _rows(columns, lambda c: _before(c, key), limit + 1, reverse=True)
    has_before = len(rows) > limit
    rows = rows[:limit][::-1]
    if rows:
        has_after = _any_after(columns, rows[-1][0])
    else:
        has_after = _any_after(columns, key, inclusive=True)
    return Page(rows, has_before, has_after)


def page_around(columns: list[Column], key: Key, limit: int) -> Page:
    """⌊limit/2⌋ messages before ``key`` and the rest at or after it; the anchor is the first of those."""
    half = limit // 2
    older = _rows(columns, lambda c: _before(c, key), half + 1, reverse=True)
    has_before = len(older) > half
    older = older[:half][::-1]
    room = limit - len(older)
    newer = _rows(columns, lambda c: _after(c, key, inclusive=True), room + 1)
    has_after = len(newer) > room
    newer = newer[:room]
    anchor = message_id(newer[0][0][1], newer[0][0][2]) if newer else None
    return Page(older + newer, has_before, has_after, anchor)


def message_key(c: Column, seq: int) -> Key | None:
    """The stream position of one message, or None when it is missing or has no timestamp."""
    if _private(c):
        m = c.find(seq)
        if m is None:
            at = c.hidden.get(seq)  # folded out of scope: its place in the stream all the same
            return None if at is None else (at, c.col, seq)
        return (m.sent_at, c.col, m.seq)
    m = _timed(c).filter(seq=seq).only("sent_at", "seq").first()
    return None if m is None else (m.sent_at + c.offset, c.col, m.seq)


# ------------------------------------------------------------------ payloads


def _overlap(match: dict | None) -> dict:
    if match and match.get("conflict"):
        return {"duplicate_of": None, "conflict": True}
    return {"duplicate_of": match}


def message_payload(key: Key, m: ChatMessage, name: str = "", duplicate_of: dict | None = None) -> dict:
    """``duplicate_of``: {col, seq} of the same message in an earlier column (dedup.mark), else None."""
    at, col, seq = key
    return {
        **_overlap(duplicate_of),
        "id": message_id(col, seq), "col": col, "seq": seq, "at": at, "sent_at": m.sent_at,
        "sent_local": m.sent_local or None, "sent_raw": m.sent_raw, "precision": m.precision,
        "tz_status": m.tz_status, "sender": m.sender, "name": name or m.sender, "direction": m.direction,
        "kind": m.kind, "body": m.body_text, "edited": m.edited, "media": m.media_refs, "lines": [m.line_start, m.line_end],
        **({"sender_key": str(m.sender_seq)} if getattr(m, "sender_seq", None) is not None else {}),
        **({"section": _section(m.section)} if getattr(m, "section", None) else {}),
    }


def _section(s: dict) -> dict:
    return {k: s[k] for k in ("id", "status", "label", "count", "total", "open")}


def column_stats(c: Column) -> dict:
    """Counts and coverage of the column's current parse, with its clock offset applied."""
    if c.run_id is None:
        return {"message_count": 0, "untimed_count": 0, "coverage_start": None, "coverage_end": None,
                "precision": None}
    qs = ChatMessage.objects.filter(run_id=c.run_id).order_by()
    agg = qs.aggregate(total=Count("id"), untimed=Count("id", filter=Q(sent_at__isnull=True)),
                       first=Min("sent_at"), last=Max("sent_at"))
    precisions = set(qs.filter(sent_at__isnull=False).values_list("precision", flat=True).distinct())
    return {
        "message_count": agg["total"], "untimed_count": agg["untimed"],
        "coverage_start": agg["first"] + c.offset if agg["first"] else None,
        "coverage_end": agg["last"] + c.offset if agg["last"] else None,
        "precision": "mixed" if len(precisions) > 1 else (next(iter(precisions)) if precisions else None),
    }


# ------------------------------------------------------------------ density and search


def density(columns: list[Column], tz: ZoneInfo, bucket: str) -> list[dict]:
    """Non-empty buckets of ``at`` in ``tz`` with one count per column, oldest first (aggregated in the DB)."""
    fmt = "%Y-%m-%d" if bucket == "day" else "%Y-%m-%dT%H:00"
    counts: dict[str, list[int]] = {}
    for c in columns:
        if _private(c):
            for m in c.searchable():
                counts.setdefault(m.sent_at.astimezone(tz).strftime(fmt), [0] * len(columns))[c.col] += 1
            continue
        at = ExpressionWrapper(F("sent_at") + Value(c.offset, output_field=DurationField()),
                               output_field=DateTimeField())
        grouped = (_in_scope(c).order_by().annotate(b=Trunc(at, bucket, output_field=DateTimeField(), tzinfo=tz))
                   .values("b").annotate(n=Count("id")).order_by())
        for row in grouped:
            label = row["b"].astimezone(tz).strftime(fmt)
            counts.setdefault(label, [0] * len(columns))[c.col] += row["n"]
    return [{"start": label, "counts": counts[label]} for label in sorted(counts)]


def search(columns: list[Column], q: str, limit: int, shared=(), proceeding=None) -> tuple[list[dict], int]:
    """Timed messages whose text or sender contains ``q``, in stream order; total counts every match.

    A hit that is the same message as one in an earlier column carries ``duplicate_of`` and is still counted.
    ``shared``: chats whose sender names may apply here, ``proceeding`` its people (people.names_for)."""
    total = 0
    rows: list[tuple[Key, ChatMessage]] = []
    needle = q.casefold()
    for c in columns:
        if _private(c):
            found = [m for m in c.searchable() if needle in m.body_text.casefold() or needle in m.sender.casefold()]
            total += len(found)
            rows += [((m.sent_at, c.col, m.seq), m) for m in found[:limit]]
            continue
        qs = _in_scope(c).filter(Q(body_text__icontains=q) | Q(sender__icontains=q))
        total += qs.count()
        rows += [((m.sent_at + c.offset, c.col, m.seq), m) for m in qs.order_by("sent_at", "seq")[:limit]]
    rows.sort(key=lambda r: r[0])
    rows = rows[:limit]
    filed = [c for c in columns if not _private(c)]
    names = people.names_for((c.source.id for c in filed), shared, proceeding=proceeding)
    by_col = {c.col: names[c.source.id] for c in filed}
    copies = dedup.mark(columns, rows)

    def shown(col, m):
        return m.name if col not in by_col else people.shown(by_col[col], m.sender, m.phone)

    hits = [{"id": message_id(k[1], k[2]), "col": k[1], "seq": k[2], "at": k[0], "sender": m.sender,
             "name": shown(k[1], m), "body": m.body_text,
             **_overlap(copies.get((k[1], k[2])))} for k, m in rows]
    return hits, total
