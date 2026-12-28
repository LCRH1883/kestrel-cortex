"""Put the source's words back into a quotation, inside the text it stands in. Pure: no database.

Only what differs is replaced, so line breaks, quotation marks and formatting around the same words stay as they are.
``restore`` gives None rather than guess: when the quotation does not stand in the text exactly once, or when formatting
marks lie inside what would be replaced.
"""

from __future__ import annotations

import re
from difflib import SequenceMatcher

from .quote_compare import _trimmed
from .quote_words import Words, read, read_in_place

_MARKS = re.compile(r"[*_`\\|<\[\]]")  # Markdown that a replacement could break in two
_SPECIAL = re.compile(r"([\\`*_\[\]<>])")
_END = re.compile(r"[*_.,;:!?…\s]*[\"”»」』’][*_]*")
_CLOSING = re.compile(r"(?<=[\w.,;:!?)\]])[\"“”]")


def escape_markdown(text: str) -> str:
    return _SPECIAL.sub(r"\\\1", text)


def _inner_marks(text: str) -> str:
    """Quotation marks of the source inside a quotation in quotation marks become single ones."""
    return re.sub(r"[\"“”„]", "‘", _CLOSING.sub("’", text))


def _core(words: Words) -> tuple[int, int]:
    """The first and last word, without a full stop or comma at either end."""
    kept = _trimmed(list(words.words))
    first = next((i for i in range(len(words)) if words.words[i:i + len(kept)] == kept), 0)
    return first, first + len(kept)


def _find(own: Words, wanted: list[str]) -> int | None:
    found = [i for i in range(len(own) - len(wanted) + 1) if own.words[i:i + len(wanted)] == wanted]
    return found[0] if wanted and len(found) == 1 else None


def end_of(text: str, quotation: str) -> int | None:
    """The offset just after the closing mark of a quotation in quotation marks; None when that is not certain."""
    own, mine = read_in_place(text), read(quotation)
    a, b = _core(mine)
    at = _find(own, mine.words[a:b])
    closing = _END.match(text, own.ends[at + b - a - 1]) if at is not None else None
    return closing.end() if closing else None


def restore(text: str, quotation: str, source_words: str, *, markdown: bool = False, block: bool = False) -> str | None:
    """``text`` with ``source_words`` in place of the ``quotation`` in it; ``block``: it has no quotation marks."""
    own, mine, theirs = read_in_place(text), read(quotation), read(source_words)
    (a0, a1), (b0, b1) = _core(mine), _core(theirs)
    wanted, given = mine.words[a0:a1], theirs.words[b0:b1]
    at, out, pos = _find(own, wanted), [], 0
    if at is None or not given:
        return None
    for tag, a, b, c, d in SequenceMatcher(None, wanted, given, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        # The space around a change belongs to it: "agreed" + ", then" needs none before the comma.
        left = own.ends[at + a - 1] if a else own.starts[at]
        right = own.starts[at + b] if b < len(wanted) else own.ends[at + len(wanted) - 1]
        new = theirs.text[theirs.ends[b0 + c - 1] if a else theirs.starts[b0]:
                          theirs.starts[b0 + d] if b < len(wanted) else theirs.ends[b1 - 1]]
        gaps, seen = "", left
        for i in range(at + a, at + b):
            gaps, seen = gaps + text[seen:own.starts[i]], own.ends[i]
        if _MARKS.search(gaps + text[seen:right]):
            return None
        if not block:
            new = _inner_marks(new)
        out += [text[pos:left], escape_markdown(new) if markdown else new]
        pos = right
    return "".join([*out, text[pos:]])
