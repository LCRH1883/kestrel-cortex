"""Every place in a decision's text where a paragraph number could stand. Pure: no database.

Which of these places are the court's own paragraphs is decided in `paragraphs.py`.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass

MAX_NUMBER = 3000

_LEAD = r"[\s\u200b\ufeff\u00ad]*"
_STYLES = {
    "bracket": re.compile(_LEAD + r"\[\s*(\d{1,4})\s*\]"),
    "pilcrow": re.compile(_LEAD + r"¶\s*(\d{1,4})(?!\d)"),
    "dot": re.compile(_LEAD + r"(\d{1,4})\s?\.(?=\s|$)"),
    "bare": re.compile(_LEAD + r"(\d{1,4})(?=\s|$)"),
}
INSERTED = re.compile(_LEAD + r"\[\s*(\d{1,4})\s*(?:\.\d+|[A-Za-z])\s*\]")  # [15A], [15.1]
_INLINE = re.compile(r"\[(\d{1,4})\]")
_RANGE = re.compile(r"\s*(?:[-–—]|to\b)\s*\[?\d")  # "[1] - [118]" in a table of contents
_MONTH = re.compile(
    r"(?:jan|feb|mar|apr|jun|jul|aug|sept?|oct|nov|dec|january|february|march|april|may|june|july|august|september|"
    r"october|november|december|janvier|f[ée]vrier|mars|avril|mai|juin|juillet|ao[uû]t|septembre|octobre|novembre|"
    r"d[ée]cembre)\b", re.IGNORECASE)
_COLON = re.compile(r":\s*[\"“«]?\s*$")
_REFERS = re.compile(  # the end of a line that a page broke off: "... in Smith at paras."
    r"(?:[,;(]|\b(?:paras?\.?|paragraphs?|paragraphes?|at|and|or|to|et|au|aux|of|the|see|ss?\.|sections?|rules?|"
    r"nos?\.|pp?\.))\s*$", re.IGNORECASE)
_REASONS_OF = re.compile(r"\s*(?:(?:dissenting|concurring)\s+)?(?:reasons\b|motifs\b)", re.IGNORECASE)
RUN_IN_LINE = re.compile(r"[.?!][\"”»)]*[^\S\n]+\[(\d{1,4})\]\s+[^\W\d_a-z]")  # "... ends. [15] The next ..."


@dataclass(frozen=True)
class TextBlock:
    """One stored block. `words` as in SourceBlock: [start, end, x0, top, x1, bottom], 0..1 of the page."""

    key: int | str
    text: str
    page: int | None = None
    ocr: bool = False
    kind: str = ""
    words: Sequence = ()


@dataclass
class Mark:
    n: int
    block: int  # index into the blocks
    start: int
    end: int
    at: int  # position in the whole text
    ocr: bool
    page: int | None
    quoted: bool  # a quotation block, or set back from the other numbers
    led_in: bool  # the line before introduces something (a colon, "at paras.")
    x: float | None
    line_len: int
    run_in: bool = False


def find_marks(blocks: list[TextBlock], starts: list[int]) -> dict[str, list[Mark]]:
    out: dict[str, list[Mark]] = {style: [] for style in _STYLES}
    before = ""
    for bi, b in enumerate(blocks):
        boxes = {w[0]: w for w in b.words}
        body_left = _body_left(b) if b.words else None
        lines = [(m.start(), m.group()) for m in re.finditer(r"[^\n]+", b.text) if m.group().strip()]
        for li, (pos, line) in enumerate(lines):
            for style, pattern in _STYLES.items():
                m = pattern.match(line)
                if not m or m.group(1).startswith("0") or int(m.group(1)) > MAX_NUMBER \
                        or _RANGE.match(line, m.end()):
                    continue
                first = pos + len(line) - len(line.lstrip())
                box = boxes.get(first) or boxes.get(pos + m.start(1))
                rest = line[m.end():].strip()
                follows = lines[li + 1][1] if lines[li + 1:] else ""
                if style == "bare" and not _bare_ok(rest, b, box, body_left, li in (0, len(lines) - 1)):
                    continue
                out[style].append(Mark(
                    n=int(m.group(1)), block=bi, start=first, end=pos + m.end(), at=starts[bi] + first,
                    ocr=b.ocr, page=b.page, quoted=b.kind == "quote", led_in=_leads_in(before, b.page is not None),
                    x=box[2] if box else None, line_len=len(rest or follows)))
                break
            before = line
    return out


def _leads_in(before: str, on_page: bool) -> bool:
    """The line before introduces a quotation or a reference. "Reasons for Judgment of ...:" does not."""
    if _COLON.search(before):
        return not _REASONS_OF.match(before)
    return on_page and bool(_REFERS.search(before))


def _bare_ok(rest: str, b: TextBlock, box, body_left: float | None, edge: bool) -> bool:
    """A bare number is a candidate before a sentence, or alone in the margin of a page (never a page number)."""
    if b.page is not None and (edge or (box and not 0.07 < box[3] < 0.93)):
        return False
    if rest:
        head = rest.lstrip("\"“«‘'")[:1]
        return bool(head) and head.isalpha() and not head.islower() and not _MONTH.match(rest)
    return bool(box) and body_left is not None and box[4] <= body_left


def _body_left(b: TextBlock) -> float | None:
    """Where most lines of the page begin, leaving out lines that are only a number."""
    lefts: Counter = Counter()
    by_start = {w[0]: w for w in b.words}
    for m in re.finditer(r"[^\n]+", b.text):
        line = m.group()
        box = by_start.get(m.start() + len(line) - len(line.lstrip()))
        if box and not line.strip().isdigit():
            lefts[round(box[2], 2)] += 1
    return lefts.most_common(1)[0][0] if lefts else None


def without_notes(blocks: list[TextBlock], starts: list[int], cands: list[Mark], total: int) -> list[Mark]:
    """Drop lists of notes near the end: [1], [2] ... whose marks already stand inside the text before.

    Only in the second half: a table of contents also prints "[1]" before the paragraphs begin.
    """
    marks: dict[int, int] = {}  # number → first place it is printed inside a line
    at_start = {c.at for c in cands}
    for bi, b in enumerate(blocks):
        for m in _INLINE.finditer(b.text):
            at = starts[bi] + m.start()
            if at not in at_start:
                marks.setdefault(int(m.group(1)), at)
    drop: set[int] = set()
    for i, c in enumerate(cands):
        if c.n != 1 or i in drop or c.at < total / 2:
            continue
        run = [i]
        while run[-1] + 1 < len(cands) and cands[run[-1] + 1].n == len(run) + 1:
            run.append(run[-1] + 1)
        marked = sum(marks.get(cands[j].n, c.at) < c.at for j in run)
        if marked >= 0.8 * len(run):
            drop.update(run)
    return [c for i, c in enumerate(cands) if i not in drop]


def inside_lines(blocks: list[TextBlock], starts: list[int], n: int) -> list[Mark]:
    out = []
    pattern = re.compile(rf"(?<=\s)\[{n}\](?=\s+[^\W\d_a-z])")
    for bi, b in enumerate(blocks):
        for m in pattern.finditer(b.text):
            before = b.text[b.text.rfind("\n", 0, m.start()) + 1:m.start()].rstrip()
            ended = before.rstrip("\"”»)").endswith((".", "?", "!"))
            if before and not _leads_in(before, True) and (ended or len(before) <= 150):
                out.append(Mark(n=n, block=bi, start=m.start(), end=m.end(), at=starts[bi] + m.start(), ocr=b.ocr,
                                 page=b.page, quoted=b.kind == "quote", led_in=False, x=None, line_len=0,
                                 run_in=True))
    return out
