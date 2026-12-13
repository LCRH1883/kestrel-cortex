"""Compare two exports of one conversation: yours (side A) and the copy the other side produced (side B).
Plan §9.1. Deterministic and versioned (``VERSION``): the same inputs and settings give the same rows.

The engine works on plain rows (``Row``) so it can be checked without a database; loading rows from two chats and
storing a run are separate. Steps:

1. ``normalise``: NFC, invisible marks removed, spaces collapsed, quotes and ellipses unified, media placeholders of
   any app read as ``[media]``, deletion notices as ``[deleted]``, "edited" markers taken off (kept as a flag).
2. ``estimate_offset``: messages whose text is long enough and unique on both sides vote with their time difference;
   a clear peak is proposed as the clock offset of B against A. It is only a proposal: the caller passes the offset
   it accepted.
3. ``compare``: unique exact matches in time order are anchors (longest increasing subsequence, as patience diff
   does); unique matches outside that order are "order differs". Between anchors the rest are aligned by a
   similarity score (sequence alignment). Every row gets one status; unmatched rows inside the other side's coverage
   are "only in A/B", outside it "outside coverage".
4. ``summarise``: runs of missing messages, telling gaps in the middle of matched context from gaps at the edges.
"""

from __future__ import annotations

import bisect
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from difflib import SequenceMatcher

VERSION = "compare-1"

IDENTICAL = "identical"
TEXT = "text_differs"
TIME = "time_differs"
SENDER = "sender_differs"
ORDER = "order_differs"
ONLY_A = "only_a"
ONLY_B = "only_b"
OUTSIDE = "outside_coverage"
UNCERTAIN = "uncertain"
MEDIA_DIFFERS = "media_differs"
MEDIA_UNAVAILABLE = "media_unavailable"
LABELS = {MEDIA_DIFFERS: "Attachment differs", MEDIA_UNAVAILABLE: "Attachment not checked",
          IDENTICAL: "Identical", TEXT: "Text differs", TIME: "Time differs", SENDER: "Sender differs",
          ORDER: "Order differs", ONLY_A: "Only in A", ONLY_B: "Only in B", OUTSIDE: "Outside coverage",
          UNCERTAIN: "Uncertain"}

INVISIBLE = dict.fromkeys(map(ord, "‎‏﻿​‌‍⁠‪‫‬‭‮"))
QUOTES = str.maketrans({"‘": "'", "’": "'", "‚": "'", "‛": "'", "“": '"', "”": '"',
                        "„": '"', "«": '"', "»": '"', "…": "...", " ": " ", " ": " "})
MEDIA = re.compile(
    r"^(?:<media omitted>|<attached: [^>]*>|(?:image|video|audio|sticker|gif|document|contact card) omitted|"
    r"\S+\.(?:jpe?g|png|gif|webp|heic|mp4|mov|3gp|opus|m4a|mp3|pdf|docx?|xlsx?|vcf) \(file attached\)|"
    r"사진|동영상|이모티콘|파일: .*)$", re.IGNORECASE)
DELETED = re.compile(r"^(?:this message was deleted|you deleted this message|message deleted|"
                     r"메시지가 삭제되었습니다\.?|삭제된 메시지입니다\.?)$", re.IGNORECASE)
EDITED = re.compile(r"\s*(?:<this message was edited>|\(edited\)|\[edited\]|\(수정됨\))\s*$", re.IGNORECASE)


@dataclass(frozen=True)
class Row:
    """One message of one side: its number in that export, sender (mapped to a person where known), time in UTC,
    whether the time has seconds, and its text."""

    seq: int
    sender: str
    at: datetime | None
    text: str
    seconds: bool = False


@dataclass
class Settings:
    offset_seconds: int = 0  # B's clock minus A's: B time - offset = A time
    tolerance_seconds: int = 120  # time difference still counted as the same time, after the offset
    window_seconds: int = 3600  # how far apart in time two messages may be and still be matched as edited
    similar: float = 0.8  # text similarity from which a match is certain enough to say "text differs"
    candidate: float = 0.6  # below this two texts are not matched at all; between the two: uncertain
    min_offset_chars: int = 12
    max_cells: int = 250_000  # largest gap aligned exactly; larger gaps are matched greedily by time


@dataclass
class Norm:
    key: str
    edited: bool = False
    media: bool = False
    deleted: bool = False


def normalise(text: str) -> Norm:
    t = unicodedata.normalize("NFC", text or "").translate(INVISIBLE).translate(QUOTES)
    t = " ".join(t.split())
    edited = bool(EDITED.search(t))
    t = EDITED.sub("", t).strip()
    if DELETED.match(t):
        return Norm("[deleted]", edited, deleted=True)
    if MEDIA.match(t):
        return Norm("[media]", edited, media=True)
    lines = [ln for ln in (text or "").splitlines() if ln.strip()]
    if len(lines) > 1 and MEDIA.match(" ".join(lines[0].split())):  # an attachment with a caption
        rest = normalise(" ".join(lines[1:])).key
        return Norm(f"[media] {rest}", edited, media=True)
    return Norm(t.casefold(), edited)


def _keys(rows: list[Row]) -> list[str]:
    return [normalise(r.text).key for r in rows]


def _unique(keys: list[str], min_chars: int = 0) -> dict[str, int]:
    counts = Counter(keys)
    return {k: i for i, k in enumerate(keys) if counts[k] == 1 and len(k) >= min_chars and not k.startswith("[")}


def estimate_offset(a: list[Row], b: list[Row], settings: Settings | None = None) -> dict:
    """Proposed clock offset of B against A from messages unique on both sides (B time - A time)."""
    s = settings or Settings()
    ua, ub = _unique(_keys(a), s.min_offset_chars), _unique(_keys(b), s.min_offset_chars)
    diffs = [int((b[ub[k]].at - a[i].at).total_seconds()) for k, i in ua.items()
             if k in ub and a[i].at and b[ub[k]].at]
    out = {"pairs": len(diffs), "offset_seconds": 0, "support": 0, "share": 0.0, "confident": False}
    if not diffs:
        return out
    peak, _ = Counter(round(d / 60) * 60 for d in diffs).most_common(1)[0]
    near = sorted(d for d in diffs if abs(d - peak) <= 90)
    offset = near[len(near) // 2]
    if all(d % 60 == 0 for d in near):
        offset = round(offset / 60) * 60
    share = len(near) / len(diffs)
    out.update(offset_seconds=offset, support=len(near), share=round(share, 3),
               confident=len(near) >= 3 and share >= 0.5)
    return out


def _lis(pairs: list[tuple[int, int]]) -> set[tuple[int, int]]:
    """Longest run of pairs increasing on both sides (pairs come sorted by their A index)."""
    tails, tail_idx, prev = [], [], [-1] * len(pairs)
    for n, (_, j) in enumerate(pairs):
        k = bisect.bisect_left(tails, j)
        if k == len(tails):
            tails.append(j)
            tail_idx.append(n)
        else:
            tails[k], tail_idx[k] = j, n
        prev[n] = tail_idx[k - 1] if k else -1
    out, n = set(), tail_idx[-1] if tail_idx else -1
    while n >= 0:
        out.add(pairs[n])
        n = prev[n]
    return out


@dataclass
class _Ctx:
    a: list[Row]
    b: list[Row]
    ka: list[str]
    kb: list[str]
    s: Settings
    matched: dict[int, tuple[int, float, bool]] = field(default_factory=dict)  # A index -> (B index, sim, moved)

    def shifted(self, j: int) -> datetime | None:
        at = self.b[j].at
        return at - timedelta(seconds=self.s.offset_seconds) if at else None

    def gap(self, i: int, j: int) -> float | None:
        x, y = self.a[i].at, self.shifted(j)
        return abs((x - y).total_seconds()) if x and y else None

    def score(self, i: int, j: int) -> float:
        g = self.gap(i, j)
        if g is not None and g > self.s.window_seconds:
            return 0.0
        if self.ka[i] == self.kb[j]:
            return 1.0
        if self.ka[i].startswith("[") != self.kb[j].startswith("["):
            return 0.0
        return SequenceMatcher(None, self.ka[i], self.kb[j], autojunk=False).ratio()


def _align_gap(c: _Ctx, ia: list[int], ib: list[int]) -> None:
    """Match the messages between two anchors: exact alignment for small gaps, greedy by time for large ones."""
    if not ia or not ib:
        return
    if len(ia) * len(ib) > c.s.max_cells:
        used = set()
        for i in ia:
            best = max(((c.score(i, j), j) for j in ib if j not in used), default=(0.0, None))
            if best[1] is not None and best[0] >= c.s.candidate:
                used.add(best[1])
                c.matched[i] = (best[1], best[0], False)
        return
    n, m = len(ia), len(ib)
    dp = [[0.0] * (m + 1) for _ in range(n + 1)]
    for x in range(n - 1, -1, -1):
        for y in range(m - 1, -1, -1):
            sc = c.score(ia[x], ib[y])
            take = dp[x + 1][y + 1] + sc if sc >= c.s.candidate else -1.0
            dp[x][y] = max(dp[x + 1][y], dp[x][y + 1], take)
    x = y = 0
    while x < n and y < m:
        sc = c.score(ia[x], ib[y])
        if sc >= c.s.candidate and dp[x][y] == dp[x + 1][y + 1] + sc:
            c.matched[ia[x]] = (ib[y], sc, False)
            x, y = x + 1, y + 1
        elif dp[x][y] == dp[x + 1][y]:
            x += 1
        else:
            y += 1


def word_diff(a: str, b: str) -> list[list[str]]:
    """[[op, text]] with op equal / delete (only in A) / insert (only in B)."""
    wa, wb = (a or "").split(), (b or "").split()
    out = []
    for op, i1, i2, j1, j2 in SequenceMatcher(None, wa, wb, autojunk=False).get_opcodes():
        if op == "equal":
            out.append(["equal", " ".join(wa[i1:i2])])
        else:
            if i2 > i1:
                out.append(["delete", " ".join(wa[i1:i2])])
            if j2 > j1:
                out.append(["insert", " ".join(wb[j1:j2])])
    return out


def _status(c: _Ctx, i: int, j: int, sim: float, moved: bool) -> str:
    if moved:
        return ORDER
    if c.ka[i] != c.kb[j]:
        return TEXT if sim >= c.s.similar else UNCERTAIN
    if c.a[i].sender != c.b[j].sender:
        return SENDER
    g = c.gap(i, j)
    precision = 1 if c.a[i].seconds and c.b[j].seconds else 60
    if g is not None and g > max(c.s.tolerance_seconds, precision):
        return TIME
    return IDENTICAL


def compare(a: list[Row], b: list[Row], settings: Settings | None = None) -> list[dict]:
    """One row per message of either side, in time order, each with a status."""
    s = settings or Settings()
    c = _Ctx(a, b, _keys(a), _keys(b), s)
    ua, ub = _unique(c.ka), _unique(c.kb)
    pairs = sorted((i, ub[k]) for k, i in ua.items() if k in ub)
    anchors = _lis(pairs)
    for i, j in pairs:
        c.matched[i] = (j, 1.0, (i, j) not in anchors)
    ordered = sorted(anchors)
    bounds = [(-1, -1), *ordered, (len(a), len(b))]
    taken_b = {j for j, _, _ in c.matched.values()}
    for (i0, j0), (i1, j1) in zip(bounds, bounds[1:]):
        ia = [i for i in range(i0 + 1, i1) if i not in c.matched]
        ib = [j for j in range(j0 + 1, j1) if j not in taken_b]
        _align_gap(c, ia, ib)
    rows = []
    b_done = set()
    for i, (j, sim, moved) in c.matched.items():
        b_done.add(j)
        st = _status(c, i, j, sim, moved)
        g = c.gap(i, j)
        row = {"status": st, "a": a[i].seq, "b": b[j].seq, "similarity": round(sim, 3),
               "time_delta": None if g is None else int(g), "_t": a[i].at}
        if st in (TEXT, UNCERTAIN):
            row["diff"] = word_diff(a[i].text, b[j].text)
        rows.append(row)
    cover_a = _coverage([r.at for r in a])
    cover_b = _coverage([c.shifted(j) for j in range(len(b))])
    for i in range(len(a)):
        if i not in c.matched:
            st = ONLY_A if _inside(a[i].at, cover_b) else OUTSIDE
            rows.append({"status": st, "a": a[i].seq, "b": None, "side": "a", "_t": a[i].at})
    for j in range(len(b)):
        if j not in b_done:
            st = ONLY_B if _inside(c.shifted(j), cover_a) else OUTSIDE
            rows.append({"status": st, "a": None, "b": b[j].seq, "side": "b", "_t": c.shifted(j)})
    rows.sort(key=lambda r: (r["_t"] is None, r["_t"] or datetime.min, r["a"] or 0, r["b"] or 0))
    for r in rows:
        r.pop("_t")
    return rows


def _coverage(times) -> tuple[datetime, datetime] | None:
    known = [t for t in times if t]
    return (min(known), max(known)) if known else None


def _inside(t: datetime | None, cover) -> bool:
    return bool(t and cover and cover[0] <= t <= cover[1])


def summarise(rows: list[dict]) -> dict:
    """Counts by status, and runs of messages missing from one side (in the middle of matched context or at an
    edge)."""
    counts = Counter(r["status"] for r in rows)
    runs = []
    for side, status in (("a", ONLY_A), ("b", ONLY_B)):
        current: list[int] = []
        for n, r in enumerate(rows + [{"status": None}]):
            if r["status"] == status:
                current.append(n)
                continue
            if current:
                before = any(rows[k]["a"] and rows[k]["b"] for k in range(current[0]))
                after = any(rows[k]["a"] and rows[k]["b"] for k in range(current[-1] + 1, len(rows)))
                seqs = [rows[k][side] for k in current]
                runs.append({"status": status, "count": len(current), "from": seqs[0], "to": seqs[-1],
                             "middle": before and after})
                current = []
    return {"version": VERSION, "counts": {k: counts.get(k, 0) for k in LABELS}, "runs": runs}
