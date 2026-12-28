"""Check an AI's quote against the source window it cites (CF7).

Pure: no database, no model. Three outcomes, each shown to the person as a chip:

- ``matches``: the quote is in the window once whitespace, quote marks, dashes and case are made alike. The source's
  own wording is returned and used.
- ``corrected``: no exact match, but one close passage in the window differs by a word or two (never in a word such
  as "not" or "never"). The source's wording replaces the AI's; both are kept so the person can see what changed.
- ``not_found``: nothing close enough. Such a quote can never be accepted.

The fuzzy step is bounded: it only runs on quotes of ``MIN_FUZZY_WORDS`` words or more, on windows up to
``MAX_FUZZY_CHARS`` long, and compares word sequences within a few words of the quote's own length.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from difflib import SequenceMatcher

MATCHES = "matches"
CORRECTED = "corrected"
NOT_FOUND = "not_found"
STATES = (MATCHES, CORRECTED, NOT_FOUND)

MIN_FUZZY_WORDS = 4
MAX_FUZZY_WORDS = 200
MAX_FUZZY_CHARS = 12_000
MIN_RATIO = 0.8
LENGTH_SLACK = 2

_FOLD = str.maketrans({
    "\u2018": "'", "\u2019": "'", "\u201a": "'", "\u201b": "'", "\u2032": "'", "`": "'",
    "\u201c": '"', "\u201d": '"', "\u201e": '"', "\u201f": '"', "\u2033": '"', "\u00ab": '"', "\u00bb": '"',
    "\u2010": "-", "\u2011": "-", "\u2012": "-", "\u2013": "-", "\u2014": "-", "\u2212": "-",
    "\u00a0": " ", "\u2009": " ", "\u202f": " ",
})
_WORD = re.compile(r"\S+")
# A correction must never change whether something is denied: these words must agree between the two wordings.
_NEGATIONS = frozenset({"not", "no", "never", "nor", "none", "nothing", "neither", "without", "cannot"})
_EDGE = re.compile(r"^[\"'(\[]+|[\"')\].,;:!?]+$")


@dataclass(frozen=True)
class QuoteCheck:
    status: str
    quote: str  # the source's wording ("" when not found)
    ai_quote: str  # what the AI sent
    start: int = -1  # offsets of ``quote`` in the window (-1 when not found)
    end: int = -1

    @property
    def ok(self) -> bool:
        return self.status != NOT_FOUND


def normalise(text: str) -> str:
    """Whitespace collapsed, curly quotes and dashes made straight, case folded."""
    return " ".join((text or "").translate(_FOLD).split()).casefold()


def _normalised_with_map(text: str) -> tuple[str, list[int]]:
    """The normalised text and, for each of its characters, the offset of the source character it came from."""
    out: list[str] = []
    where: list[int] = []
    pending_space = False
    for i, ch in enumerate(text.translate(_FOLD)):
        if ch.isspace():
            pending_space = bool(out)
            continue
        if pending_space:
            out.append(" ")
            where.append(i - 1)
            pending_space = False
        for c in ch.casefold():
            out.append(c)
            where.append(i)
    return "".join(out), where


def _word(token: str) -> str:
    return _EDGE.sub("", normalise(token)) or normalise(token)


_LEAD = "\"'\u2018\u201c([\u00ab"
_TRAIL = "\"'\u2019\u201d)],;:\u00bb"


def _trim(window: str, start: int, end: int, ai_quote: str) -> tuple[int, int]:
    """Leave out the source's surrounding quote marks and trailing commas the AI did not quote."""
    quoted = ai_quote.strip()
    while start < end and window[start] in _LEAD and not (quoted and quoted[0] in _LEAD):
        start += 1
    while end > start and window[end - 1] in _TRAIL and not (quoted and quoted[-1] in _TRAIL):
        end -= 1
    return start, end


def _negations(words: list[str]) -> list[str]:
    return [w for w in words if w in _NEGATIONS or w.endswith("n't")]


def check_quote(ai_quote: str, window: str, *, hint: int | None = None) -> QuoteCheck:
    """Find ``ai_quote`` in ``window``. ``hint`` (an offset in the window) breaks ties between equal matches."""
    ai_quote = ai_quote or ""
    window = window or ""
    wanted = normalise(ai_quote)
    if not wanted or not window.strip():
        return QuoteCheck(NOT_FOUND, "", ai_quote)

    exact = window.find(ai_quote)
    if exact >= 0:
        return QuoteCheck(MATCHES, ai_quote, ai_quote, exact, exact + len(ai_quote))

    folded, where = _normalised_with_map(window)
    found = [m.start() for m in re.finditer(re.escape(wanted), folded)]
    if found:
        pos = min(found, key=lambda p: abs(where[p] - hint)) if hint is not None else found[0]
        start, end = where[pos], where[pos + len(wanted) - 1] + 1
        return QuoteCheck(MATCHES, window[start:end], ai_quote, start, end)

    quote_words = [_word(t) for t in _WORD.findall(ai_quote)]
    n = len(quote_words)
    if n < MIN_FUZZY_WORDS or n > MAX_FUZZY_WORDS or len(window) > MAX_FUZZY_CHARS:
        return QuoteCheck(NOT_FOUND, "", ai_quote)

    tokens = list(_WORD.finditer(window))
    words = [_word(t.group()) for t in tokens]
    best: tuple | None = None  # (ratio, -distance from hint, -length difference, -start)
    chosen = (0, 0)
    matcher = SequenceMatcher(autojunk=False)
    matcher.set_seq2(quote_words)
    for size in range(max(1, n - LENGTH_SLACK), n + LENGTH_SLACK + 1):
        for i in range(0, len(words) - size + 1):
            matcher.set_seq1(words[i:i + size])
            if matcher.real_quick_ratio() < MIN_RATIO or matcher.quick_ratio() < MIN_RATIO:
                continue
            ratio = matcher.ratio()
            if ratio < MIN_RATIO:
                continue
            same = sum(block.size for block in matcher.get_matching_blocks())
            if max(n - same, size - same) > max(1, n // 6) or _negations(words[i:i + size]) != _negations(quote_words):
                continue
            distance = abs(tokens[i].start() - hint) if hint is not None else 0
            key = (ratio, -distance, -abs(size - n), -i)
            if best is None or key > best:
                best, chosen = key, (i, size)
    if best is None:
        return QuoteCheck(NOT_FOUND, "", ai_quote)
    i, size = chosen
    start, end = tokens[i].start(), tokens[i + size - 1].end()
    start, end = _trim(window, start, end, ai_quote)
    return QuoteCheck(CORRECTED, window[start:end], ai_quote, start, end)
