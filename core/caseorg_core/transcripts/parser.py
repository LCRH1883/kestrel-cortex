"""Court-reporter transcript layout: pages of numbered lines (1–25, sometimes up to 50).

Pure functions, no database. The parser follows the chats engine rule: every non-blank source line is either a
page header, a numbered line, a wrapped continuation of the line above, or *unexplained*. Unexplained lines are
never dropped silently: they are listed with their place and counted, and the layout check shows them.

Two inputs share one page parser:
- ``split_text`` cuts a plain-text transcript into pages (form feeds, "Page 45" headers, a page number set far to
  the right, or line numbers starting again at 1);
- a PDF transcript arrives already in pages (one extracted text block per physical page).

Offsets are zero-based, half-open code-point offsets into the page text the line came from, so a line can be
cited as an ordinary text anchor on that page.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

LAYOUT_VERSION = 2
MAX_LINE_NUMBER = 50

# "Page 45", "- 45 -", "PAGE 45 OF 212" on its own line.
PAGE_HEADER = re.compile(r"^\s*(?:page(?:\s*:\s*|\s+)(\d{1,5})(?:\s+of\s+\d{1,5})?|[-–—]\s*(\d{1,5})\s*[-–—])\s*$", re.IGNORECASE)
# A bare page number pushed far to the right (the usual reporter header).
RIGHT_NUMBER = re.compile(r"^\s{20,}(\d{1,5})\s*$")
# A printed line number near the left edge, then the testimony.
NUMBERED = re.compile(r"^\s{0,8}(\d{1,2})(?:(\s+)(.*?))?\s*$")
SPEAKER = re.compile(r"^(Q|A|문|답)[.:：]\s*|^((?:BY\s+)?(?:MR|MRS|MS|DR|THE)\.?\s+[A-Z][A-Z'’\-]*(?:\s+[A-Z][A-Z'’\-]*){0,3}):\s*")


@dataclass
class Page:
    """One page of source text. ``number`` is the printed page number if a header gave one."""

    index: int  # 1-based physical order
    text: str
    number: int | None = None


@dataclass
class Line:
    page: int
    line: int
    speaker: str
    text: str
    page_index: int  # which Page (physical) the offsets refer to
    start: int
    end: int


@dataclass
class Unexplained:
    page_index: int
    source_line: int  # 1-based line within the page text
    text: str


@dataclass
class Parsed:
    lines: list[Line] = field(default_factory=list)
    unexplained: list[Unexplained] = field(default_factory=list)
    wrapped: int = 0
    warnings: list[dict] = field(default_factory=list)
    page_count: int = 0
    lines_per_page: int = 0

    def summary(self) -> dict:
        return {
            "page_count": self.page_count, "line_count": len(self.lines), "lines_per_page": self.lines_per_page,
            "wrapped": self.wrapped, "unexplained": len(self.unexplained), "warnings": self.warnings,
            "layout_version": LAYOUT_VERSION,
        }


def normalise(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n").replace("\t", "    ")


def _header_number(raw: str) -> int | None:
    m = PAGE_HEADER.match(raw)
    if m:
        return int(m.group(1) or m.group(2)) or None
    m = RIGHT_NUMBER.match(raw)
    return (int(m.group(1)) or None) if m else None


def split_text(text: str) -> list[Page]:
    """Cut a plain-text transcript into pages. A header line stays at the top of the page it starts."""
    text = normalise(text)
    pages: list[list[str]] = [[]]
    numbers: list[int | None] = [None]
    last_line = 0
    for chunk_no, chunk in enumerate(text.split("\f")):
        if chunk_no and (pages[-1] and any(s.strip() for s in pages[-1])):
            pages.append([])
            numbers.append(None)
            last_line = 0
        for raw in chunk.split("\n"):
            header = _header_number(raw)
            if header is not None:
                if last_line:
                    pages.append([])
                    numbers.append(None)
                    last_line = 0
                pages[-1].append(raw)
                numbers[-1] = header
                last_line = 0
                continue
            n = _numbered(raw)
            if n == 1 and last_line > 1:
                # Only a restart at 1 implies a page break. A duplicated or reversed
                # line number needs review rather than a new page and shifted citations.
                pages.append([])
                numbers.append(None)
                last_line = 0
            if n is not None:
                last_line = max(last_line, n)
            pages[-1].append(raw)
    out = []
    for i, (lines, number) in enumerate(((p, n) for p, n in zip(pages, numbers) if any(s.strip() for s in p)), 1):
        out.append(Page(index=i, text="\n".join(lines), number=number))
    return out


def _numbered(raw: str) -> int | None:
    m = NUMBERED.match(raw)
    if not m:
        return None
    n = int(m.group(1))
    if not 1 <= n <= MAX_LINE_NUMBER:
        return None
    if m.group(3) is None and raw.strip() != m.group(1):
        return None
    return n


def speaker_of(text: str) -> tuple[str, str]:
    """(speaker, text) — Q, A or a name such as "MR. SMITH"; blank when the line has no marker."""
    m = SPEAKER.match(text)
    if not m:
        return "", text
    who = m.group(1) or m.group(2)
    return who.strip(), text


def parse_pages(pages: list[Page]) -> Parsed:
    """Numbered lines of every page. Page numbers come from headers; without one, the page after the previous."""
    result = Parsed(page_count=len(pages))
    previous_number = 0
    per_page: list[int] = []
    seen: set[tuple[int, int]] = set()
    for page in pages:
        number = page.number
        lines_here: list[Line] = []
        offset = 0
        header_seen = False
        can_wrap = False
        for source_no, physical in enumerate(page.text.splitlines(keepends=True), 1):
            begin, offset = offset, offset + len(physical)
            raw = physical.rstrip("\r\n")
            if not raw.strip():
                continue
            header = _header_number(raw)
            if header is not None and not header_seen and not lines_here:
                header_seen = True
                number = header if number is None else number
                continue
            m = NUMBERED.match(raw)
            n = _numbered(raw)
            if n is not None and (not lines_here or n > lines_here[-1].line):
                body = m.group(3) or ""
                start = begin + (m.start(3) if m.group(3) is not None else len(raw))
                speaker, _ = speaker_of(body)
                can_wrap = True
                lines_here.append(Line(page=0, line=n, speaker=speaker, text=body, page_index=page.index,
                                       start=start, end=start + len(body)))
                continue
            if can_wrap and raw[:1].isspace() and n is None and header is None:
                # A long line wrapped onto the next physical line, without a number of its own.
                last = lines_here[-1]
                stripped = raw.strip()
                last.text = f"{last.text} {stripped}".strip()
                last.end = begin + len(raw.rstrip())
                result.wrapped += 1
                continue
            can_wrap = False
            result.unexplained.append(Unexplained(page_index=page.index, source_line=source_no, text=raw[:300]))
        if number is None:
            number = previous_number + 1
        elif number <= previous_number:
            result.warnings.append({"code": "page_order", "message": f"Page {number} comes after page "
                                    f"{previous_number}.", "page": number})
        previous_number = number
        for line in lines_here:
            line.page = number
            if (number, line.line) in seen:
                result.warnings.append({"code": "duplicate", "message": f"{number}:{line.line} appears twice."})
                continue
            seen.add((number, line.line))
            result.lines.append(line)
        if lines_here:
            per_page.append(lines_here[-1].line)
    if per_page:
        result.lines_per_page = max(set(per_page), key=per_page.count)
    if not result.lines:
        result.warnings.append({"code": "no_lines", "message": "No numbered lines were found."})
    if result.unexplained:
        result.warnings.append({"code": "unexplained", "message": f"{len(result.unexplained)} lines were not "
                                "numbered testimony or page headers.", "count": len(result.unexplained)})
    return result


def parse_text(text: str) -> tuple[list[Page], Parsed]:
    pages = split_text(text)
    return pages, parse_pages(pages)


# --------------------------------------------------------------------------- page:line references

RANGE = re.compile(r"^\s*(\d{1,5})\s*:\s*(\d{1,2})\s*(?:[-–—]\s*(?:(\d{1,5})\s*:\s*)?(\d{1,2})\s*)?$")


def parse_range(value: str) -> tuple[tuple[int, int], tuple[int, int]] | None:
    """"45:12–46:3" → ((45, 12), (46, 3)); "45:12" and "45:12-16" also work. None if not a reference."""
    m = RANGE.match(value or "")
    if not m:
        return None
    a = (int(m.group(1)), int(m.group(2)))
    if not a[0] or not 1 <= a[1] <= MAX_LINE_NUMBER:
        return None
    if m.group(4) is None:
        return a, a
    b = (int(m.group(3)) if m.group(3) else a[0], int(m.group(4)))
    return (a, b) if b >= a and 1 <= b[1] <= MAX_LINE_NUMBER else None


def range_label(a: tuple[int, int], b: tuple[int, int]) -> str:
    if a == b:
        return f"{a[0]}:{a[1]}"
    return f"{a[0]}:{a[1]}–{b[0]}:{b[1]}"


_EXHIBIT_ID = r"[A-Z]{0,3}-?\d{1,4}[A-Z]?\b"
EXHIBIT = re.compile(rf"\b(Exhibits?)\s+(?:Nos?\.?\s*)?#?({_EXHIBIT_ID})", re.IGNORECASE)
_NEXT_EXHIBIT = re.compile(rf"\s*(?:,\s*(?:and\s+)?|(?:and|&)\s+)#?({_EXHIBIT_ID})", re.IGNORECASE)


def exhibit_names(text: str) -> list[str]:
    """Exhibits named in a line of testimony, including a list after the plural 'Exhibits'."""
    found = []
    for match in EXHIBIT.finditer(text or ""):
        found.append(f"Exhibit {match[2].upper()}")
        if match[1].lower() == "exhibits":
            while following := _NEXT_EXHIBIT.match(text, match.end()):
                found.append(f"Exhibit {following[1].upper()}")
                match = following
    return found
