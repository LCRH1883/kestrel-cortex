"""Decide from two readings' words whether one repeats the other. Pure functions, bounded work.

``quoted`` checks one quoted message against one email; ``similar`` checks two items. Both return None unless the
shared text is particular to the two items. Shared wording is not enough when it is only a frame around different
text (a letterhead, a footer), a form filled in twice, or wording that several other documents also carry.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher

from .origin_text import Token, shingles, weight

MIN_WORDS = 30
MIN_WORDS_WHOLE = 15  # when both items are the shared text and nothing else
MIN_SHARE = 0.6
WHOLE = 0.95
GAP = 12  # words that may differ inside one passage
MAX_PASSAGES = 8
MIN_PASSAGE = 16  # weight: eight words
FORM_VALUES = 2  # different names, dates or amounts in the same places


@dataclass
class Doc:
    tokens: list[Token]
    email: bool = False
    ocr: bool = False
    hashes: list[int | None] = field(default_factory=list)

    def __post_init__(self):
        self.hashes = shingles(self.tokens)
        self.weight = weight(self.tokens)


@dataclass
class Passage:
    a: tuple[int, int]
    b: tuple[int, int]
    replaced: list[tuple[list[Token], list[Token]]] = field(default_factory=list)


@dataclass
class Match:
    share: float
    other_share: float
    own_words: int
    passages: list[Passage]


def _runs(a: Doc, b: Doc) -> list[tuple[int, int, int]]:
    """Equal word runs (start in a, start in b, length), in the order of ``a``."""
    places: dict[int, list[int]] = {}
    for j, h in enumerate(b.hashes):
        if h is not None and len(places.setdefault(h, [])) < 8:
            places[h].append(j)
    out: list[tuple[int, int, int]] = []
    ta, tb = a.tokens, b.tokens
    i = done = expected = 0
    while i < len(ta):
        best = None
        for j in places.get(a.hashes[i], ()) if a.hashes[i] is not None else ():
            back = 0
            while i - back > done and j - back > 0 and ta[i - back - 1].norm == tb[j - back - 1].norm:
                back += 1
            n = 0
            while i + n < len(ta) and j + n < len(tb) and ta[i + n].norm == tb[j + n].norm:
                n += 1
            rank = (n + back, -abs(j - expected))
            if n and (best is None or rank > best[0]):
                best = rank, i - back, j - back, n + back
        if best is None:
            i += 1
            continue
        _, x, y, n = best
        out.append((x, y, n))
        i = done = x + n
        expected = y + n
    return out


def _text(items: list[Token]) -> str:
    return "".join(t.norm for t in items)


def _alike(old: list[Token], new: list[Token]) -> float:
    return SequenceMatcher(None, _text(old), _text(new), autojunk=False).ratio()


def align(a: Doc, b: Doc) -> tuple[list[Passage], int, set[int]]:
    """Passages the two share, the weight of ``a`` they cover, and the covered positions of ``b``."""
    passages: list[Passage] = []
    covered = 0
    seen: set[int] = set()
    for x, y, n in _runs(a, b):
        last = passages[-1] if passages else None
        gap_a = x - last.a[1] if last else 0
        gap_b = y - last.b[1] if last else 0
        if last and 0 <= gap_a <= GAP and 0 <= gap_b <= GAP:
            old, new = a.tokens[last.a[1]:x], b.tokens[last.b[1]:y]
            matcher = SequenceMatcher(None, [t.norm for t in old], [t.norm for t in new], autojunk=False)
            for tag, i1, i2, j1, j2 in matcher.get_opcodes() if old and new else ():
                left, right = old[i1:i2], new[j1:j2]
                if tag == "replace":
                    last.replaced.append((left, right))
                # The same words, or the same words misread, as in a scan.
                if tag == "equal" or (tag == "replace" and _alike(left, right) >= 0.7):
                    covered += weight(left)
                    seen.update(range(last.b[1] + j1, last.b[1] + j2))
            last.a, last.b = (last.a[0], x + n), (last.b[0], y + n)
        else:
            passages.append(Passage((x, x + n), (y, y + n)))
        covered += weight(a.tokens[x:x + n])
        seen.update(range(y, y + n))
    return passages, covered, seen


def _values(a: Doc, b: Doc, passages: list[Passage]) -> int:
    """Places where a name, date or amount is a different one, not the same one misread."""
    ocr = a.ocr or b.ocr
    found = set()
    for p in passages:
        for old, new in p.replaced:
            left, right, ratio = _text(old), _text(new), _alike(old, new)
            numbers = re.findall(r"\d+", left), re.findall(r"\d+", right)
            if ocr:  # misread letters and digits are not different values
                if ratio < 0.4 and min(len(left), len(right)) >= 3:
                    found.add((left, right))
            elif numbers[0] != numbers[1] if numbers[0] and numbers[1] else ratio < 0.5:
                found.add((left, right))
    return len(found)


def _filled_in_again(a: Doc, b: Doc, passages: list[Passage]) -> bool:
    allowed = min(a.weight, b.weight) / 1000 if a.ocr or b.ocr else 0  # a long scan has some hopeless words
    return _values(a, b, passages) >= max(FORM_VALUES, allowed)


def _own_runs(total: int, ranges: list[tuple[int, int]], items: list[Token]) -> tuple[int, int, int]:
    """Weight of the text before, after and in the longest gap between the shared ranges."""
    ranges = sorted(ranges)
    if not ranges:
        return weight(items), 0, weight(items)
    before, after = weight(items[:ranges[0][0]]), weight(items[max(e for _, e in ranges):total])
    longest, cursor = max(before, after), ranges[0][1]
    for s, e in ranges[1:]:
        if s > cursor:
            longest = max(longest, weight(items[cursor:s]))
        cursor = max(cursor, e)
    return before, after, longest


def _framed(a: Doc, b: Doc, passages: list[Passage], share: float, other: float) -> bool:
    """Different text of their own in both, with the shared part as a header, a footer or the bulk of a template."""
    def floor(doc: Doc) -> float:
        return 4 if doc.email else min(16, max(6, doc.weight * 0.05))

    before_a, after_a, most_a = _own_runs(len(a.tokens), [p.a for p in passages], a.tokens)
    before_b, after_b, most_b = _own_runs(len(b.tokens), [p.b for p in passages], b.tokens)
    fa, fb = floor(a), floor(b)
    footer = before_a >= fa and before_b >= fb and after_a < fa and after_b < fb
    header = after_a >= fa and after_b >= fb and before_a < fa and before_b < fb
    # In a long scan a badly read stretch is not text of its own.
    template = (share >= 0.5 and other >= 0.5 and most_a >= max(fa, a.weight * 0.01)
                and most_b >= max(fb, b.weight * 0.01))
    return footer or header or template


def similar(a: Doc, b: Doc, *, same_message: bool = False, widespread: bool = False) -> Match | None:
    """Two items that share most of their text, or None. ``same_message``: both emails carry one Message-ID."""
    if not a.weight or not b.weight:
        return None
    passages, covered, seen = align(a, b)
    shared = weight(b.tokens[j] for j in seen)
    share, other = covered / a.weight, shared / b.weight
    whole = min(share, other) >= WHOLE
    if not same_message:
        words = min(covered, shared) / 2
        if words < (MIN_WORDS_WHOLE if whole else MIN_WORDS) or max(share, other) < MIN_SHARE:
            return None
        if widespread and not whole:
            return None
        if min(share, other) >= 0.5 and _filled_in_again(a, b, passages):
            return None
        if _framed(a, b, passages, share, other):
            return None
    elif max(share, other) < MIN_SHARE:
        return None
    return Match(round(share, 3), round(other, 3), round((a.weight - covered) / 2), _largest(passages))


def _largest(passages: list[Passage]) -> list[Passage]:
    kept = [p for p in passages if p.a[1] - p.a[0] >= MIN_PASSAGE / 2] or passages
    kept = sorted(kept, key=lambda p: p.a[0] - p.a[1])[:MAX_PASSAGES]
    return sorted(kept, key=lambda p: p.a)


def quoted(quote: Doc, email: Doc, *, named: bool | None, when: str, widespread: bool = False) -> Match | None:
    """The quoted text comes from this email, or None.

    ``named``: the heading names its sender (None = names nobody). ``when``: ``origin_quotes.time_matches``. A
    heading that fits lets a short or altered quote through; without one the wording alone must be long and exact.
    """
    if not quote.weight or not email.weight:
        return None
    exact = when == "exact" and named is not False
    fits = exact or (named and when == "day")
    passages, covered, seen = align(quote, email)
    if not passages:
        # Too short for a word run: the whole quote must stand in the email.
        n, need = len(quote.tokens), [t.norm for t in quote.tokens]
        texts = [t.norm for t in email.tokens]
        at = next((j for j in range(len(texts) - n + 1) if texts[j:j + n] == need), None)
        if at is None or not fits or quote.weight < 6:
            return None
        passages, covered, seen = [Passage((0, n), (at, at + n))], quote.weight, set(range(at, at + n))
    share = covered / quote.weight
    if fits:
        if share < MIN_SHARE or quote.weight < 6:
            return None
    elif when == "no" or named is False or widespread or covered / 2 < 20 or share < 0.85:
        return None
    # Show the whole quote beside the part of the email it covers, so altered wording is visible.
    span = Passage((0, len(quote.tokens)), (min(seen), max(seen) + 1))
    other = weight(email.tokens[j] for j in seen) / email.weight
    return Match(round(share, 3), round(other, 3), 0, [span])
