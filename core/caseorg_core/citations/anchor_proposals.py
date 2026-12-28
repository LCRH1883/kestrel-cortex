"""Suggest where a passage whose words changed may now stand, for a person to accept or refuse.

OCR noise changes a letter, a digit or the spacing. The suggestion is the text between the same words before and after
the passage, or else the most similar run of words on the same page or section. It is never applied on its own.
"""

from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher

from .anchor_match import Part, Reading, occurrences
from .models import Anchor
from .services import Segment

MIN_LIKENESS = 0.6
CONTEXT = 24
MAX_QUOTE = 4000  # longer passages are picked by hand
_WORDS = re.compile(r"\S+")


def _plain(text: str) -> str:
    # Hangul may be stored composed or as separate letters; both are the same word to a reader.
    return unicodedata.normalize("NFC", " ".join(text.split())).casefold()


def _likeness(a: str, b: str) -> float:
    return SequenceMatcher(None, a, b, autojunk=False).ratio()


def _between(text: str, want: str, before: str, after: str) -> tuple[int, int] | None:
    """The text between the passage's old neighbours, when each is there exactly once."""
    before, after = before[-CONTEXT:].strip(), after[:CONTEXT].strip()
    if len(before) < 4 or len(after) < 4:
        return None
    left, right = occurrences(text, before), occurrences(text, after)
    if len(left) != 1 or len(right) != 1:
        return None
    start, end = left[0][1], right[0][0]
    while start < end and text[start].isspace():
        start += 1
    while end > start and text[end - 1].isspace():
        end -= 1
    if not 0 < end - start <= 2 * len(want) + 20:
        return None
    return start, end


def _similar(text: str, want: str) -> tuple[int, int] | None:
    words = [(m.start(), m.end()) for m in _WORDS.finditer(text)]
    page = [_plain(text[a:b]) for a, b in words]
    quote = want.split()
    n = len(quote)
    if not page or not n:
        return None
    if n <= 3:
        starts = set(range(len(page)))
    else:
        blocks = SequenceMatcher(None, page, quote, autojunk=False).get_matching_blocks()
        best = sorted((b for b in blocks if b.size), key=lambda b: -b.size)[:6]
        starts = {max(0, b.a - b.b + shift) for b in best for shift in (-1, 0, 1)}
    top, chosen = MIN_LIKENESS, None
    for i in sorted(starts):
        for size in {max(1, n - 1), n, n + 1}:
            if i + size > len(page):
                continue
            score = _likeness(" ".join(page[i:i + size]), want)
            if score > top:
                top, chosen = score, (words[i][0], words[i + size - 1][1])
    return chosen


def near(text: str, part: Part, *, before: str, after: str) -> tuple[int, int] | None:
    want = _plain(part.text)
    if not want or len(want) > MAX_QUOTE:
        return None
    return _between(text, want, before, after) or _similar(text, want)


def propose(anchor: Anchor, parts: list[Part] | None, new: Reading) -> list[Segment] | None:
    """The passage's likely place in ``new``, or None. Pages may have shifted a little in a replaced file."""
    if not parts:
        return None
    paged = parts[0].block.page is not None
    shifts = (0, 1, -1, 2, -2) if paged and anchor.version_id != new.run.version_id else (0,)
    for shift in shifts:
        out = []
        for part in parts:
            block = new.pages.get(part.block.page + shift) if paged else new.at(part.block)
            old = part.block.text
            found = None if block is None else near(
                block.text, part, before=old[max(0, part.start - 64):part.start], after=old[part.end:part.end + 64])
            if found is None:
                break
            out.append(Segment(page=block.page, start=found[0], end=found[1]) if paged
                       else Segment(start=found[0], end=found[1], block=block.block_key))
        else:
            return out
    return None
