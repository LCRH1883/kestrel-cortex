"""Find the court's own paragraph numbers in the stored text of a decision.

Pure: no database. The input is the blocks of ONE reading, in order; the output is the paragraphs with
their printed number and exact text ranges. A number is `read` only when nothing else in the text could
be that paragraph. Everything else is `check`: it has no number, only a reason and what was read.
Nothing is counted: a number that is not printed does not exist here, and one printed in the middle of a
line (a heading run into its paragraph) is never more than `check`.

How it decides
1. Candidates are numbers at the start of a line in one style: "[15]", "¶ 15", "15." or a bare "15".
2. The best run through the candidates starts near 1 and goes up by one (small gaps cost points).
3. A number is ambiguous when two places fit the best run equally well (a quoted [24] and the court's [24]).
4. A place that looks quoted (after a colon, indented, in a quotation block, going on from quoted
   numbers) is unsure even when it is the only one: the court's own number may have been lost.
5. Notes at the end, lists that start again at 1, page numbers and numbered lists are kept apart.

`register/paragraph_detect.py` does the same job for pleadings, which follow other rules.
"""

from __future__ import annotations

import re
from bisect import bisect_right
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from statistics import median

from .paragraph_marks import INSERTED, RUN_IN_LINE, Mark, TextBlock, find_marks, inside_lines, without_notes

RULES_VERSION = 1  # raise when a rule changes: callers cache results by reading and version

READ, CHECK = "read", "check"
NUMBERED, PARTLY, NONE = "numbered", "partly", "none"

# Why a number is unsure. Codes, not wording: the screen words them.
TWICE = "twice"  # the same number fits in two places
QUOTED = "quoted"  # looks like a paragraph quoted from another decision
GAP = "gap"  # the next number is missing, so this may hold two paragraphs
AFTER_GAP = "after_gap"  # follows a gap and too little comes after it to be sure
RESTART = "restart"  # a list that starts again at 1
SCAN = "scan"  # read by OCR and the numbers around it do not confirm it
RUN_IN = "run_in"  # printed in the middle of a line, where a missing number would be
LAYOUT = "layout"  # the numbers cover too little of the text, or two styles compete

MAX_STEP = 6  # a run may skip at most five numbers
MIN_RUN = 3
MIN_LIST_RUN = 5  # "1." and bare numbers are also used for ordinary lists
TAIL = 10  # a doubtful start this close to the end makes everything after it doubtful


@dataclass(frozen=True)
class Span:
    block: int | str
    start: int
    end: int
    page: int | None = None


@dataclass(frozen=True)
class Paragraph:
    number: str  # empty when state is check
    state: str
    reason: str  # empty when state is read
    read_as: str  # the digits printed there; show only as "The app read ..."
    page: int | None
    mark: Span  # the printed number itself
    parts: tuple[Span, ...]  # the text after the number, up to the next paragraph
    quoted: tuple[Span, ...]  # numbers inside it that belong to quoted text


@dataclass(frozen=True)
class Reading:
    state: str
    style: str
    paragraphs: tuple[Paragraph, ...]


@dataclass
class _Run:
    style: str
    cands: list[Mark]
    chosen: dict[int, str] = field(default_factory=dict)  # candidate index → reason ("" = read)
    main: list[int] = field(default_factory=list)


def find_paragraphs(blocks: Iterable[TextBlock]) -> Reading:
    blocks = list(blocks)
    starts, total = [], 0
    for b in blocks:
        starts.append(total)
        total += len(b.text) + 1
    found = find_marks(blocks, starts)
    runs = {}
    for style, cands in found.items():
        if style == "bracket":
            cands = without_notes(blocks, starts, cands, total)
        run = _resolve(style, cands, blocks, starts)
        if style == "bracket" and len(run.main) >= MIN_RUN:
            run = _with_run_ins(run, blocks, starts)
        if len(run.main) >= (MIN_RUN if style in ("bracket", "pilcrow") else MIN_LIST_RUN) and not _is_pages(run):
            runs[style] = run
    run = _pick(runs, total)
    if run is None:
        return Reading(NONE, "", ())
    paragraphs = _build(run, blocks, starts)
    sure = all(p.state == READ for p in paragraphs)
    return Reading(NUMBERED if sure else PARTLY, run.style, paragraphs)


# ------------------------------------------------------------------ numbers inside a line


def _with_run_ins(run: _Run, blocks: list[TextBlock], starts: list[int]) -> _Run:
    """Look inside the lines for numbers the run is missing: "B. The test [2] The factors are ..."."""
    for _ in range(MAX_STEP):
        taken = {run.cands[i].n: run.cands[i].at for i in run.main}
        last = max(taken)
        missing = [n for n in range(1, last + 2) if n not in taken]
        extra = []
        for n in missing:
            low = max((at for k, at in taken.items() if k < n), default=-1)
            high = min((at for k, at in taken.items() if k > n), default=starts[-1] + len(blocks[-1].text) + 1)
            places = [c for c in inside_lines(blocks, starts, n) if low < c.at < high]
            if len(places) == 1:
                extra += places
        if not extra:
            break
        run = _resolve(run.style, sorted(run.cands + extra, key=lambda c: c.at), blocks, starts)
    return run


# ------------------------------------------------------------------ the run


def _restarted(cands: list[Mark], style: str) -> set[int]:
    """Candidates that can belong to a list beginning again at 1 after the first list began."""
    ones = [i for i, c in enumerate(cands) if c.n == 1]
    if style in ("dot", "bare"):  # a stray 1 (an amount, a broken line) begins no list
        ones = [i for i, nxt in zip(ones, [*ones[1:], len(cands)]) if any(c.n == 2 for c in cands[i + 1:nxt])]
    first = next((i for i in ones if {2, 3} <= {c.n for c in cands[i + 1:]}), None)
    again = [i for i in ones if first is not None and i > first and [c.n for c in cands[i + 1:i + 3]] == [2, 3]]
    if not again:
        return set()
    members, numbers = set(), set()
    for i in range(again[0], len(cands)):
        n = cands[i].n
        if i in again or n - 1 in numbers:
            members.add(i)
            numbers.add(n)
    return members


def _cost(step: int) -> float:
    return 0 if step == 1 else 2 + (step - 2) * 0.5


def _scores(cands: list[Mark], idx: list[int]) -> tuple[dict[int, float], dict[int, float]]:
    """For each candidate, the best run ending at it and the best run beginning at it."""
    fwd: dict[int, float] = {}
    best: dict[int, float] = {}
    for i in idx:
        n = cands[i].n
        options = [best[n - s] - _cost(s) for s in range(1, MAX_STEP + 1) if n - s in best]
        if n <= 3:
            options.append(-_cost(n))
        if options:
            fwd[i] = 1 + max(options)
            best[n] = max(best.get(n, fwd[i]), fwd[i])
    back: dict[int, float] = {}
    best = {}
    for i in reversed(idx):
        n = cands[i].n
        back[i] = 1 + max([0.0] + [best[n + s] - _cost(s) for s in range(1, MAX_STEP + 1) if n + s in best])
        best[n] = max(best.get(n, back[i]), back[i])
    return fwd, back


def _resolve(style: str, cands: list[Mark], blocks: list[TextBlock], starts: list[int]) -> _Run:
    run = _Run(style, cands)
    again = _restarted(cands, style)
    idx = [i for i in range(len(cands)) if i not in again]
    fwd, back = _scores(cands, idx)
    if not fwd:
        return run
    top = max(fwd[i] + back[i] - 1 for i in fwd)
    places: dict[int, list[int]] = defaultdict(list)
    for i in fwd:
        if fwd[i] + back[i] - 1 >= top - 1:
            places[cands[i].n].append(i)
    _mark_set_back(cands, places)
    for n, options in places.items():
        own = [i for i in options if not cands[i].quoted]
        if len(options) > 1 and len(own) == 1:  # the layout settles it
            places[n] = own
    why = {i: (TWICE if len(options) > 1 else "") for options in places.values() for i in options}
    order = sorted(why)
    _set(why, [i for i in why if cands[i].run_in], RUN_IN)
    _doubt_order(places, why)
    _doubt_quoted(cands, places, why)
    _doubt_gaps(cands, places, why, blocks, starts, style, again)
    _doubt_tail(cands, order, why)
    _doubt_scans(cands, places, why)
    run.main = order
    run.chosen = dict(why)
    end = order[-1]
    run.chosen.update({i: RESTART for i in again if i > end})
    return run


def _mark_set_back(cands: list[Mark], places: dict[int, list[int]]) -> None:
    """On pages, a number that does not stand where the other numbers stand may be inside a quotation."""
    seen = [cands[i].x for options in places.values() for i in options if cands[i].x is not None]
    if len(seen) < MIN_RUN:
        return
    usual = Counter(round(x, 2) for x in seen).most_common(1)[0][0]
    for options in places.values():
        for i in options:
            x = cands[i].x
            if x is not None and abs(x - usual) > 0.02:
                cands[i].quoted = True


def _doubt_quoted(cands: list[Mark], places: dict[int, list[int]], why: dict[int, str]) -> None:
    for i in sorted(why):
        c = cands[i]
        if why[i]:
            continue
        if c.quoted or (c.led_in and c.n > 1):
            why[i] = QUOTED
        elif i and cands[i - 1].n == c.n - 1:
            before = places.get(c.n - 1, [])
            if i - 1 not in before:  # goes straight on from a number already taken as quoted
                why[i] = QUOTED
            elif len(before) > 1 and not (cands[before[0]].led_in and not cands[i - 1].led_in):
                why[i] = QUOTED


def _doubt_order(places: dict[int, list[int]], why: dict[int, str]) -> None:
    """A 6 that stands after the 7: one of the two is not the court's, and the real 6 may be lost."""
    numbers = sorted(places)
    for a, b in zip(numbers, numbers[1:]):
        if max(places[a]) > min(places[b]):
            if len(places[a]) == 1:
                _set(why, places.get(a - 1, []), GAP)
            _set(why, places[a] + places[b], TWICE)


def _doubt_gaps(cands, places, why, blocks, starts, style, again) -> None:
    numbers = sorted(places)
    after_last = [c.n for i, c in enumerate(cands) if i > max(why) and i not in again and c.n > numbers[-1]]
    if len(after_last) > 1:  # numbers go on, but not in a way that could be followed
        _set(why, places[numbers[-1]], GAP)
    for a, b in zip(numbers, numbers[1:]):
        if [why[i] for i in places[b]] == [QUOTED] and not cands[places[b][0]].run_in:
            _set(why, places[a], GAP)  # if b is only a quotation, the court's own b is lost inside a
        if b - a > 1:
            _set(why, places[a], GAP)
            follow = 0
            while b + follow + 1 in places:
                follow += 1
            if follow < 2:
                for n in range(b, b + follow + 1):
                    _set(why, places[n], AFTER_GAP)
    if numbers[0] > 1:
        _set(why, places[numbers[0]], AFTER_GAP)
    if style != "bracket":
        return
    order = sorted(why)
    ats = [cands[i].at for i in order]
    for bi, b in enumerate(blocks):
        found = [(m.start(1), int(m.group(1))) for m in RUN_IN_LINE.finditer(b.text)]
        for pos, n in found:  # "[15]" run into the line of paragraph 14
            k = bisect_right(ats, starts[bi] + pos) - 1
            if k >= 0 and cands[order[k]].n == n - 1:
                _set(why, [order[k], *places.get(n, [])], GAP)
        for m in re.finditer(r"[^\n]+", b.text):
            extra = INSERTED.match(m.group())  # [15A] after [15]
            k = bisect_right(ats, starts[bi] + m.start()) - 1
            if extra and k >= 0 and cands[order[k]].n == int(extra.group(1)):
                _set(why, [order[k]], GAP)


def _doubt_tail(cands: list[Mark], order: list[int], why: dict[int, str]) -> None:
    """Near the end no later number can confirm a doubtful one, so the doubt runs on to the end."""
    tail = order[-TAIL:]
    for k, i in enumerate(tail):
        jump = k > 0 and cands[i].n - cands[tail[k - 1]].n > 1
        if why[i] == QUOTED or jump:
            _set(why, tail[k:], QUOTED if why[i] == QUOTED else AFTER_GAP)
            return


def _doubt_scans(cands: list[Mark], places: dict[int, list[int]], why: dict[int, str]) -> None:
    for i in list(why):
        n = cands[i].n
        if cands[i].ocr and not ((n == 1 or n - 1 in places) and n + 1 in places):
            _set(why, [i], SCAN)


def _set(why: dict[int, str], indexes: Iterable[int], reason: str) -> None:
    for i in indexes:
        why[i] = why[i] or reason


# ------------------------------------------------------------------ which style, and is it a numbering at all


def _is_pages(run: _Run) -> bool:
    """One number per page, going up with the pages: page numbers, not paragraphs."""
    c = [run.cands[i] for i in run.main]
    steps = [(b.page or 0) - (a.page or 0) for a, b in zip(c, c[1:])]
    return bool(steps) and sum(s == 1 for s in steps) > 0.8 * len(steps)


def _pick(runs: dict[str, _Run], total: int) -> _Run | None:
    good: list[_Run] = []
    weak: list[_Run] = []
    for style, run in runs.items():
        c = [run.cands[i] for i in run.main]
        late = c[0].at > 0.6 * total
        span = (c[-1].at - c[0].at) / total
        if style in ("bracket", "pilcrow"):
            (weak if late or span < 0.2 else good).append(run)
        elif c[0].n == 1 and not late and span >= 0.4 and total * span / len(c) < 4000:
            if median(x.line_len for x in c) >= 60:  # sentences, not headings
                good.append(run)
    if len(good) == 1:
        return good[0]
    chosen = max(good or weak, key=lambda r: len(r.main), default=None)
    if chosen is not None:  # competing styles, or numbers in a small part of the text
        _set(chosen.chosen, list(chosen.chosen), LAYOUT)
    return chosen


def _build(run: _Run, blocks: list[TextBlock], starts: list[int]) -> tuple[Paragraph, ...]:
    order = sorted(run.chosen)
    out = []
    for k, i in enumerate(order):
        c = run.cands[i]
        nxt = run.cands[order[k + 1]] if k + 1 < len(order) else None
        stop = (nxt.block, nxt.start) if nxt else (len(blocks) - 1, len(blocks[-1].text))
        parts = []
        for bi in range(c.block, stop[0] + 1):
            b = blocks[bi]
            lo = c.end if bi == c.block else 0
            hi = stop[1] if bi == stop[0] else len(b.text)
            text = b.text[lo:hi]
            if text.strip():
                lo += len(text) - len(text.lstrip())
                parts.append((b.kind, Span(b.key, lo, lo + len(text.strip()), b.page)))
        while len(parts) > 1 and parts[-1][0] == "heading":  # a heading belongs to what follows
            parts.pop()
        inside = run.cands[i + 1:order[k + 1] if nxt else None]
        reason = run.chosen[i]
        out.append(Paragraph(
            number="" if reason else str(c.n), state=CHECK if reason else READ, reason=reason, read_as=str(c.n),
            page=c.page, mark=_span(c, blocks), parts=tuple(s for _, s in parts),
            quoted=tuple(_span(q, blocks) for q in inside)))
    return tuple(out)


def _span(c: Mark, blocks: list[TextBlock]) -> Span:
    return Span(blocks[c.block].key, c.start, c.end, c.page)
