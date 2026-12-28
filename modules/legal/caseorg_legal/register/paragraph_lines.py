"""Read a pleading's line labels from live text, keeping the printed wording and page offsets."""

import re
from dataclasses import dataclass

from caseorg_core.extraction import pdf_marks

PAGE_MARK_RE = re.compile(
    r"^\s*(?:[-–—]?\s*\d{1,3}\s*[-–—]?|page\s+\d{1,4}(?:\s+of\s+\d{1,4})?)\s*$",
    re.IGNORECASE,
)
_PART = re.compile(r"^part\s+(\d{1,2})\b(?!\s+of\b)\s*[:.\-–—]?\s*(.*?)\s*$", re.IGNORECASE)
_HEADING = re.compile(
    r"(?:STATEMENT OF FACTS|FACTS|BACKGROUND|PERFORMANCE|BREACH|LOSS(?: AND DAMAGE)?|DAMAGES|"
    r"PARTICULARS(?: OF [A-Z '’-]{1,60})?|RELIEF SOUGHT|LEGAL BASIS|RESPONSE TO FACTS)"
)
# A faint dot can read as a colon or comma. Only accept those before words and when counting on.
_LABEL = re.compile(r"(\d{1,3})([A-Za-z]?)\s*([.)])(?=\s|$)")
_BRACKET = re.compile(r"(?:\((\d{1,3})\)|\[(\d{1,3})\])(?=\s|$)")
_COLUMN = re.compile(r"(\d{1,3})(?:\t|[ \u00a0]{2,})\s*(?=[^\W\d_])")
_OCR = re.compile(r"""(\d{1,3})\s*([,:])(?=\s+(?:[^\W\d_]|[("'“‘\[]))""")
_PAIR = re.compile(r"(\d{1,3})\s?\.\s?(\d{1,3})\s?\.(?=\s|$)")
_FILE_NUMBER = r"(?:(?:Court File\s+)?No\.?\s*:?\s*)?[A-Z]{1,4}[- ]?\d{4,10}"
_REGISTRY = r"[\w '’.-]{1,40} Registry"
_DOCUMENT = (r"(?:(?:FURTHER )?AMENDED )?(?:NOTICE OF (?:CIVIL CLAIM|APPLICATION)|RESPONSE TO CIVIL CLAIM|"
             r"STATEMENT OF (?:CLAIM|DEFENCE(?: AND COUNTERCLAIM)?)|RESPONSE TO COUNTERCLAIM|"
             r"COUNTERCLAIM|REPLY(?: AND DEFENCE TO COUNTERCLAIM)?)")
_CAPTION = re.compile(rf"(?:{_FILE_NUMBER}\s+{_REGISTRY}|{_DOCUMENT})", re.I)
_PARTICULARS = re.compile(r"Particulars of (?:negligence|breach|fraud|misrepresentation|(?:special )?damages|loss)", re.I)
_DIVISION = re.compile(r"Division\s+(\d{1,2})\s*[-–—:]\s*(\w[^.!?;]{0,70})", re.I)
_DIVISION_TITLE = re.compile(r"(?:Response to Facts|(?:Plaintiff|Defendant)['’]s Version of Facts|Additional Facts)", re.I)
_LETTER = re.compile(r"([A-Z])\.\s+[A-Z][^.!?;]{1,60}")
_ITEM = re.compile(r"\(([a-z])\)\s+")
_OPENING_TITLE = re.compile(r"The(?:\s+[^\W\d_][\w'’-]*){1,3}")
_PAIRED = {"defence": "counterclaim", "reply": "defence to counterclaim"}
_SHORT_TITLE = re.compile(
    r"The\s+(?:(?:first|second|third|last|initial|final|new|original|written|oral|[A-Z][\w'’-]*)\s+)?"
    r"[^\W\d_][\w'’-]*"
)


@dataclass
class Line:
    page: int
    offset: int
    text: str
    live: str
    part: str | None = None
    numbers: tuple[int, ...] = ()
    punctuation: str = ""
    suffix: str = ""
    removed: int | None = None
    replaced: int | None = None
    cut: int = 0  # start of the body in the printed line
    heading_lines: int = 0  # printed lines remaining before the next number
    blank_before: bool = False
    sequence_start: bool = False


def _number(line: Line, struck: list[list[int]]) -> None:
    """Map just the live number and its punctuation back to the printed line.

    Including the whitespace after the label would skip a struck first word, e.g.
    '1. Old New terms.' looks like '1.  New terms.' after striking 'Old'.
    """
    if not line.live.strip():
        if removed := _LABEL.match(line.text):
            if not removed[2]:
                line.removed = int(removed[1])
        return
    # A corrected scan may still show a dash where the strike crossed the first dot.
    # Use that digit as sequence evidence only if it was actually struck out.
    old = re.match(r"(\d{1,3})[.-]\s*\d{1,3}\.(?=\s|$)", line.text)
    if old and any(a <= line.offset and b >= line.offset + old.end(1) for a, b in struck):
        line.replaced = int(old[1])
    pair = _PAIR.match(line.text)
    if pair:
        # A short strike sometimes leaves the old number's period visible.
        remaining = [
            int(pair[i]) for i in (1, 2)
            if not any(a <= line.offset + pair.start(i) and b >= line.offset + pair.end(i) for a, b in struck)
        ]
        if len(remaining) == 1 or (len(remaining) == 2 and remaining[1] > remaining[0]):
            line.numbers, line.cut, line.punctuation = tuple(reversed(remaining)), pair.end(), "."
            return
    live = line.live.lstrip(". \t") if line.live != line.text else line.text
    if match := _LABEL.match(live):
        line.numbers, line.suffix, line.punctuation = (int(match[1]),), match[2], match[3]
    elif match := _BRACKET.match(live):
        line.numbers, line.punctuation = (int(match[1] or match[2]),), "()" if match[1] else "[]"
    elif match := _COLUMN.match(live):
        line.numbers, line.punctuation = (int(match[1]),), "column"
    elif match := _OCR.match(live):
        line.numbers, line.punctuation = (int(match[1]),), match[2]
    else:
        return
    need = len(line.live) - len(live) + match.end()
    if line.live == line.text:
        line.cut = need
        return
    while line.cut < len(line.text) and need:
        if not any(a <= line.offset + line.cut < b for a, b in struck):
            need -= 1
        line.cut += 1


def _number_style(section: list[Line], preceding: str) -> str:
    """Require a sequence or a single 1 in the established style immediately after a heading."""
    numbered = [line for line in section if line.numbers]
    if not numbered:
        return ""
    first = numbered[0]
    style, start = first.punctuation, first.numbers[0]
    need = 3 if style == "column" else 2
    first.sequence_start = start > 0 and len(numbered) >= need and all(
        line.punctuation == style and line.numbers == (start + i,) and not line.suffix
        for i, line in enumerate(numbered[:need])
    )
    if not first.sequence_start and style == "." and start > 0 and len(numbered) >= 2:
        second = numbered[1]
        first.sequence_start = (first.numbers == (start,) and not first.suffix
                                and second.replaced == start + 1 and second.numbers == (start + 2,))
    single = (style == preceding and len(numbered) == 1 and section[0] is first
              and first.numbers == (1,) and not first.suffix)
    for line in numbered:
        if line.punctuation in (")", "()", "[]", "column"):
            if not (first.sequence_start or single) or line.punctuation != style:
                line.numbers = ()
        elif first.sequence_start and style in (")", "()", "[]", "column"):
            line.numbers = ()
    return style if first.sequence_start or single else ""


def _ends_list(lines: list[Line], i: int) -> bool:
    """A sequence ending in e.g. '(b) damages; and' / '(c) costs.' supports a new heading."""
    if i < 2:
        return False
    first = _ITEM.match(lines[i - 2].live.strip())
    second = _ITEM.match(lines[i - 1].live.strip())
    return bool(first and second and ord(second[1]) == ord(first[1]) + 1)


def _heading(lines: list[Line], i: int, previous_letter: str, opening: str) -> bool:
    line = lines[i]
    text = line.live.strip()
    if _HEADING.fullmatch(text) or _DIVISION.fullmatch(text):
        return True
    if line.blank_before and _PARTICULARS.fullmatch(text):
        return True
    if letter := _LETTER.fullmatch(text):
        return bool(previous_letter) and ord(letter[1]) == ord(previous_letter) + 1
    if text.casefold() == _PAIRED.get(opening.casefold()):
        return True
    if not _SHORT_TITLE.fullmatch(text):
        return False
    return bool(_OPENING_TITLE.fullmatch(opening)) or (line.blank_before and lines[i + 1].blank_before) or _ends_list(lines, i)


def _court_header(rows: list[str]) -> tuple[str, ...]:
    """Treat file, registry and document as one header. A different file may be quoted."""
    top = []
    for raw in rows:
        if (body := raw.strip()) and not PAGE_MARK_RE.fullmatch(body):
            top.append(" ".join(body.split()))
            if len(top) == 3:
                break
    if not top:
        return ()
    if re.fullmatch(rf"{_DOCUMENT} {_FILE_NUMBER}|{_FILE_NUMBER} {_DOCUMENT}", top[0], re.I):
        return (top[0],)
    if len(top) >= 2:
        if re.fullmatch(_FILE_NUMBER, top[0], re.I) and re.fullmatch(_REGISTRY, top[1], re.I):
            return tuple(top if len(top) == 3 and re.fullmatch(_DOCUMENT, top[2], re.I) else top[:2])
        if re.fullmatch(rf"{_FILE_NUMBER}(?: {_REGISTRY})?|{_REGISTRY}", top[0], re.I) and re.fullmatch(_DOCUMENT, top[1], re.I):
            return tuple(top[:2])
    return ()


def _divisions(lines: list[Line]) -> list[Line]:
    """Keep a common Part unless a Division actually restarts numbering.

    The first Division must then have its own locator too. Otherwise its paragraph
    1 and a later paragraph 1 would be indistinguishable during review.
    """
    parent = ""
    numbered = False
    first = None
    skip = set()
    for i, line in enumerate(lines):
        if line.part is not None:
            parent = line.part.split(":", 1)[0]
            numbered, first = False, None
            continue
        if line.numbers:
            numbered = True
            continue
        if not parent or i + 1 >= len(lines) or not line.live.lower().startswith("division"):
            continue
        if numbered and not lines[i - 1].live.rstrip().endswith((".", "!", "?")):
            continue
        title = line.live.strip()
        next_line = lines[i + 1]
        if (re.fullmatch(r"Division\s+\d{1,2}", title, re.I) and i + 2 < len(lines)
                and next_line.page == line.page and _DIVISION_TITLE.fullmatch(next_line.live.strip())
                and lines[i + 2].numbers and next_line.live == next_line.text and line.live == line.text):
            title += " – " + next_line.live.strip()
            if lines[i + 2].numbers != (1,) or lines[i + 2].suffix:
                # The detector still has to check that the next number follows.
                # Keep the two original lines intact in case it does not.
                line.heading_lines, next_line.heading_lines = 2, 1
                continue
            skip.add(i)
            line, next_line = next_line, lines[i + 2]
        match = _DIVISION.fullmatch(title)
        if not match or next_line.numbers != (1,) or next_line.suffix:
            continue
        name = match[2].capitalize() if match[2].isupper() else match[2]
        locator = f"{parent}: Division {match[1]} – {name}"[:80]
        if not numbered:
            first = line, locator
        else:
            if first:
                first[0].part = first[1]
            line.part = locator
    return [line for i, line in enumerate(lines) if i not in skip]


def read_lines(pages: list[tuple[int, str]], struck: dict[int, list[list[int]]]) -> list[Line]:
    lines = []
    captions: set[str] = set()
    headers = set()
    current_part = ""
    for page, text in pages:
        ranges = struck.get(page, [])
        pos = count = 0
        blank = False
        header = True
        rows = (text or "").splitlines(keepends=True)
        head = _court_header(rows)
        repeated = head and head in headers
        if head:
            headers.add(head)
        for raw in rows:
            body = raw.strip()
            offset = pos + len(raw) - len(raw.lstrip())
            pos += len(raw)
            if not body:
                blank = True
                continue
            if PAGE_MARK_RE.fullmatch(body):
                continue
            live = pdf_marks.without_struck(body, ranges, offset) if ranges else body
            count += 1
            part = _PART.match(live.strip())
            if count <= len(head):
                if repeated:
                    continue
            elif header and count <= 3 and _CAPTION.fullmatch(live):
                if live in captions:
                    continue
                captions.add(live)
            elif not part:
                header = False
            line = Line(page, offset, body, live, blank_before=blank)
            blank = False
            if part:
                title = re.sub(r"\s*\(continued\)$", "", part[2], flags=re.I)
                title = title.capitalize() if title.isupper() else title
                line.part = (f"Part {part[1]}: {title}" if title else f"Part {part[1]}")[:80]
                if header and count <= 4 and current_part.casefold() == line.part.casefold():
                    continue
                current_part = line.part
                header = False
            else:
                _number(line, ranges)
            lines.append(line)

    lines = _divisions(lines)
    start = 0
    numbered = False
    previous_letter = preceding = ""
    opening = ""
    for i, line in enumerate(lines):
        # A detached heading belongs to neither allegation. Only detach familiar headings
        # after a complete sentence and before another numbered paragraph.
        if (line.part is None and numbered and i + 1 < len(lines) and lines[i + 1].numbers
                and lines[i - 1].live.rstrip().endswith((".", "!", "?"))
                and _heading(lines, i, previous_letter, opening)):
            if lines[i + 1].numbers == (1,):
                line.part = line.live.strip().capitalize()  # keep restarted locators distinct
            else:
                line.heading_lines = 1
        if line.part is not None:
            style = _number_style(lines[start:i], preceding)
            preceding = style if _PART.match(line.part) else ""
            start, numbered = i + 1, False
            previous_letter = ""
            opening = ""
        elif letter := _LETTER.fullmatch(line.live.strip()):
            previous_letter = letter[1]
        elif line.numbers:
            if not numbered and i > start:
                opening = lines[i - 1].live.strip()
            numbered = True
    _number_style(lines[start:], preceding)
    return lines
