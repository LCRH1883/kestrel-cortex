"""Is a quotation the same words as its source? Pure: no database, no model, no judgement about what the words prove.

    compare(quotation, source_text) -> Comparison

Results
- ``SAME``: the words stand in the source, one after another.
- ``SAME_MARKED``: the same, apart from changes the writer marked: words left out (``left_out``) or put in square
  brackets (``in_brackets``). ``hides_negation`` warns when what was left out or replaced holds "not", "never", "no".
- ``CHANGED``: close to the source but not the same. ``parts`` lists the difference in reading order and
  ``source_words`` is the source's own wording.
- ``ABSENT``: not close to anything in the source: the writer's own words, or words from somewhere else. The caller
  decides what that means. Quotations without any words give this too.

What does not count as a difference: runs of spaces, line breaks, "> " and Markdown marks, quotation marks and their
kind, the kind of dash, capitals, a hyphen that only splits a word at a line end, typographic ligatures, and a final
comma or full stop. Everything else does. Only whole words match and numbers match exactly: 100 is not 1000.

- An ellipsis (``…``, ``...``, ``[…]``) stands for words left out: the pieces must follow in that order. A blank line in
  the quotation starts a new paragraph, and words may be missing between two paragraphs in the same way.
- ``[t]he`` or ``[the landlord]`` is a marked change; the words around it must match.
- Chinese and Japanese are compared character by character. A Korean quotation may end before a particle ("계약" of
  "계약을"), because the particle then belongs to the writer's sentence.

``quote_words.read`` prepares a text once, so one page can be compared with many quotations. ``AI`` quotes are checked by
``quote_check``, which has a different job (it corrects them) and shares the folding of characters.
"""

from __future__ import annotations

import re
from bisect import bisect_right
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from difflib import SequenceMatcher

from .quote_words import ELLIPSIS, FOLDS, Words, is_negation, is_word, read

SAME = "same"
SAME_MARKED = "same_marked"
CHANGED = "changed"
ABSENT = "absent"
MATCHED = (SAME, SAME_MARKED)

# Kinds of ``Part``.
BOTH, YOURS, SOURCE = "same", "yours", "source"

CLOSE = 0.5  # share of three-word runs that must be in the source
CLOSE_SHORT = 0.75  # share of the words, in order, for quotations too short for runs to say much
SHORT_WORDS = 8
MAX_BRACKET_WORDS = 20
MAX_REPLACED_WORDS = 15
MAX_TRIES = 60
MAX_DIFF_WORDS = 3000

_HANGUL = re.compile(r"^[가-힣]+$")
_PARTICLES = frozenset((
    "은 는 이 가 을 를 의 에 에서 에게 께 도 만 와 과 로 으로 라 이라 라고 이라고 라는 이라는 까지 부터 보다 처럼 마다 "
    "이나 나 이며 며 입니다 이다"
).split())


@dataclass(frozen=True)
class Part:
    kind: str  # BOTH, YOURS (only in the quotation) or SOURCE (only in the source)
    text: str


@dataclass(frozen=True)
class Comparison:
    result: str
    source_words: str = ""  # the source's wording at the place found, from its first to its last word
    left_out: tuple[str, ...] = ()  # the source's words at each marked gap
    in_brackets: bool = False
    hides_negation: bool = False  # "not", "never", "no" among the words left out, replaced, added or changed
    parts: tuple[Part, ...] = ()  # only for CHANGED
    start: int = -1  # offsets of ``source_words`` in the prepared source text (``Words.text``)
    end: int = -1

    @property
    def matched(self) -> bool:
        return self.result in MATCHED


# ------------------------------------------------------------------ the quotation as a pattern


@dataclass(frozen=True)
class _Loose:
    """A word of which part stands in brackets, or that may carry a Korean particle in the source."""

    prefix: str
    suffix: str = ""
    endings: frozenset[str] | None = None

    def fits(self, word: str) -> bool:
        if self.endings is not None:
            return word.startswith(self.prefix) and (word == self.prefix or word[len(self.prefix):] in self.endings)
        rest = len(word) - len(self.prefix) - len(self.suffix)
        return 0 <= rest <= 6 and word.startswith(self.prefix) and word.endswith(self.suffix)


@dataclass
class _Piece:
    """Words that must follow each other, and how many source words may stand before them (None: any number)."""

    items: list
    gap: int | None = 0
    bracket: str | None = None  # the writer's words in brackets at the gap before this piece


def _trimmed(items: list) -> list:
    while items and items[-1] in (".", ","):
        items = items[:-1]
    while items and items[0] in (".", ","):
        items = items[1:]
    return items


def _hyphen_variants(quotation: Words, source: Words) -> list[tuple[list[str], list[int], list[int]]]:
    """The quotation's words; first with "self-employed" as one word where the source splits it at a line end, and
    with its own line-end splits undone where the source has the word with a hyphen."""
    words, starts, ends = [], [], []
    changed = False
    for w, s, e in zip(quotation.words, quotation.starts, quotation.ends, strict=True):
        if (len(words) > 1 and words[-1] == "-" and words[-2] + w in source.joined
                and ends[-2] == starts[-1] and ends[-1] == s):
            words[-2:], starts[-2:], ends[-2:] = [words[-2] + w], [starts[-2]], [e]
            changed = True
        elif w in quotation.joined and w not in source.index:
            cut = quotation.text[s:e].translate(FOLDS).casefold()
            left, _, right = cut.partition("-")
            words += [left, "-", right.strip()]
            starts += [s, s + len(left), e - len(right.strip())]
            ends += [s + len(left), s + len(left) + 1, e]
            changed = True
        else:
            words.append(w)
            starts.append(s)
            ends.append(e)
    own = (quotation.words, quotation.starts, quotation.ends)
    return [(words, starts, ends), own] if changed else [own]


def _pieces(words, starts, ends, breaks: set[int]) -> tuple[list[_Piece], bool]:
    """Split at ellipses, brackets and (when given) the offsets where a paragraph starts."""
    out = [_Piece([])]
    brackets = False
    i, n = 0, len(words)

    def cut(gap, bracket=None):
        last = out[-1]
        if last.items or last.bracket is not None or len(out) == 1:
            out.append(_Piece([], gap, bracket))
        elif last.gap is not None:
            last.gap = gap

    while i < n:
        word = words[i]
        if starts[i] in breaks:
            cut(None)
        if word == ELLIPSIS:
            cut(None)
            i += 1
            continue
        if word == "[":
            close = next((j for j in range(i + 1, min(n, i + MAX_BRACKET_WORDS + 2)) if words[j] == "]"), None)
            if close is not None:
                brackets = True
                before = i > 0 and ends[i - 1] == starts[i] and is_word(words[i - 1]) and bool(out[-1].items)
                after = close + 1 < n and ends[close] == starts[close + 1] and is_word(words[close + 1])
                if (before or after) and close - i <= 2:
                    prefix = out[-1].items.pop() if before and isinstance(out[-1].items[-1], str) else ""
                    out[-1].items.append(_Loose(prefix, words[close + 1] if after else ""))
                    i = close + (2 if after else 1)
                    continue
                cut(MAX_REPLACED_WORDS, " ".join(words[i + 1:close]))
                i = close + 1
                continue
        out[-1].items.append(word)
        i += 1
    for piece in out:
        piece.items = _trimmed(piece.items)
    # Words left out before the first or after the last piece say nothing about the source.
    kept = [p for p in out if p.items]
    if kept:
        kept[0].gap, kept[0].bracket = 0, None
    return kept, brackets


def _fits(items: list, source: Words, at: int) -> bool:
    if at < 0 or at + len(items) > len(source):
        return False
    return all(source.words[at + k] == item if isinstance(item, str) else item.fits(source.words[at + k])
               for k, item in enumerate(items))


def _starts(items: list, source: Words, low: int = 0, high: int | None = None) -> Iterable[int]:
    """Where ``items`` stand in the source, in order. Looks only at the places of their rarest word."""
    pivot, places = None, None
    for k, item in enumerate(items):
        if isinstance(item, str):
            found = source.index.get(item)
            if found is None:
                return
            if places is None or len(found) < len(places):
                pivot, places = k, found
    if places is None:
        pivot, places = 0, range(len(source))
    first = bisect_right(places, low + pivot - 1)
    for i in range(first, len(places)):
        at = places[i] - pivot
        if high is not None and at > high:
            return
        if _fits(items, source, at):
            yield at


def _chain(pieces: list[_Piece], source: Words) -> list[tuple[int, int]] | None:
    """Every piece in order; of several ways the one that spans the fewest source words."""
    dead: set[tuple[int, int]] = set()

    def rest(k: int, pos: int):
        if k == len(pieces):
            return []
        if (k, pos) in dead:
            return None
        gap = pieces[k].gap
        for tried, at in enumerate(_starts(pieces[k].items, source, pos, None if gap is None else pos + gap)):
            if tried >= MAX_TRIES:
                break
            end = at + len(pieces[k].items)
            tail = rest(k + 1, end)
            if tail is not None:
                return [(at, end), *tail]
        dead.add((k, pos))
        return None

    best = None
    for tried, at in enumerate(_starts(pieces[0].items, source)):
        if tried >= MAX_TRIES:
            break
        end = at + len(pieces[0].items)
        tail = rest(1, end)
        if tail is None:
            continue
        spans = [(at, end), *tail]
        if best is None or spans[-1][1] - spans[0][0] < best[-1][1] - best[0][0]:
            best = spans
        if len(pieces) == 1:
            break
    return best


# ------------------------------------------------------------------ comparing


def _korean_tail(items: list) -> list | None:
    last = items[-1]
    if isinstance(last, str) and _HANGUL.match(last):
        return [*items[:-1], _Loose(last, endings=_PARTICLES)]
    return None


def _exact(words: list[str], source: Words) -> tuple[int, int] | None:
    items = _trimmed(list(words))
    if not items:
        return None
    for tries in (items, _korean_tail(items)):
        if tries is not None and (at := next(iter(_starts(tries, source)), None)) is not None:
            return at, at + len(items)
    return None


def _found(result: str, source: Words, start: int, end: int, **more) -> Comparison:
    return Comparison(result, source.slice(start, end), start=source.starts[start], end=source.ends[end - 1], **more)


def _marked(variant, breaks: set[int], source: Words) -> Comparison | None:
    pieces, brackets = _pieces(*variant, breaks)
    if not pieces or not any(is_word(i) for p in pieces for i in p.items if isinstance(i, str)):
        return None
    spans = _chain(pieces, source)
    if spans is None and (tail := _korean_tail(pieces[-1].items)):
        pieces[-1].items = tail
        spans = _chain(pieces, source)
    if spans is None:
        return None
    left_out, negation = [], False
    for piece, (_, before), (after, _) in zip(pieces[1:], spans, spans[1:], strict=False):
        words = source.words[before:after]
        own = piece.bracket.split() if piece.bracket is not None else []
        negation |= [w for w in words if is_negation(w)] != [w for w in own if is_negation(w)]
        while before < after and source.words[before] in (".", ","):
            before += 1
        if piece.bracket is None and any(is_word(w) for w in words):
            left_out.append(source.slice(before, after))
    return _found(SAME_MARKED, source, spans[0][0], spans[-1][1], left_out=tuple(left_out), in_brackets=brackets,
                  hides_negation=negation)


def _is_close(quotation: Words, source: Words) -> bool:
    mine, theirs = quotation.runs, source.runs
    if not mine or not theirs:
        return False
    # The shorter of the two decides, so a long passage that swallowed a short quotation is still recognised.
    return sum(1 for run in mine if run in theirs) >= CLOSE * min(len(mine), len(theirs))


def _window(quotation: Words, source: Words) -> tuple[int, int]:
    """The stretch of real words of ``source`` where most of the quotation's three-word runs lie together."""
    votes: Counter = Counter()
    for i, run in enumerate(_runs_in_order(quotation)):
        for p in source.runs.get(run, ())[:MAX_TRIES]:
            votes[(p - i) // 32] += 1
    centre = max(votes, key=lambda b: (votes[b] + votes.get(b + 1, 0), -b)) * 32
    return max(0, centre - 8), min(source.word_count, centre + 64 + quotation.word_count + 8)


def _runs_in_order(text: Words) -> list[tuple]:
    m = text.masked
    return list(zip(m, m[1:], m[2:], strict=False))


def _short_window(quotation: Words, source: Words) -> tuple[int, int] | None:
    """For a few words: the best stretch of ``source`` that holds nearly all of them in order."""
    mine, theirs = quotation.masked, source.masked
    n = len(mine)
    if n < 2:
        return None
    wanted = set(mine)
    best, best_at = 0.0, None
    matcher = SequenceMatcher(autojunk=False)
    matcher.set_seq2(mine)
    tried = 0
    for i, word in enumerate(theirs):
        if word not in wanted:
            continue
        window = theirs[i:i + n + 3]
        if len(wanted.intersection(window)) < CLOSE_SHORT * len(wanted):
            continue
        tried += 1
        if tried > 20 * MAX_TRIES:
            break
        matcher.set_seq1(window)
        share = sum(b.size for b in matcher.get_matching_blocks()) / n
        if share > best:
            best, best_at = share, i
    return None if best_at is None or best < CLOSE_SHORT else (max(0, best_at - n), min(len(theirs), best_at + n + 3))


def _difference(quotation: Words, source: Words, window: tuple[int, int]) -> Comparison:
    """The two wordings side by side."""
    start, end = source.plain[window[0]], source.plain[window[1] - 1] + 1
    mine = _trimmed(list(quotation.words))
    if len(mine) > MAX_DIFF_WORDS or end - start > 2 * MAX_DIFF_WORDS:
        return Comparison(CHANGED)
    theirs = source.words[start:end]
    skip = quotation.words.index(mine[0]) if mine else 0
    ops = SequenceMatcher(None, mine, theirs, autojunk=False).get_opcodes()
    if ops and ops[0][0] == "insert":
        ops = ops[1:]
    elif ops and ops[0][0] == "replace":
        tag, a, b, c, d = ops[0]
        ops[0] = (tag, a, b, max(c, d - (b - a)), d)
    if ops and ops[-1][0] == "insert":
        ops = ops[:-1]
    elif ops and ops[-1][0] == "replace":
        tag, a, b, c, d = ops[-1]
        ops[-1] = (tag, a, b, c, min(d, c + (b - a)))
    if not ops:
        return Comparison(CHANGED)
    parts: list[Part] = []
    negation = False
    for tag, a, b, c, d in ops:
        yours, other = quotation.slice(a + skip, b + skip), source.slice(start + c, start + d)
        if tag == "equal":
            parts.append(Part(BOTH, yours))
            continue
        negation |= [w for w in mine[a:b] if is_negation(w)] != [w for w in theirs[c:d] if is_negation(w)]
        parts += [Part(kind, text) for kind, text in ((YOURS, yours), (SOURCE, other)) if text]
    first, last = start + ops[0][3], start + ops[-1][4]
    if first >= last:
        return Comparison(CHANGED, parts=tuple(parts), hides_negation=negation)
    return _found(CHANGED, source, first, last, parts=tuple(parts), hides_negation=negation)


def compare(quotation: str | Words, source_text: str | Iterable[str] | Words) -> Comparison:
    """Whether ``quotation`` is the same words as (part of) ``source_text``; see the module note."""
    mine, source = read(quotation), read(source_text)
    if not mine.plain or not source.plain:
        return Comparison(ABSENT)
    variants = _hyphen_variants(mine, source)
    for words, _, _ in variants:
        if (span := _exact(words, source)) is not None:
            return _found(SAME, source, *span)
    marks = ELLIPSIS in mine.index or "[" in mine.index
    for breaks in (set(), mine.paragraph_breaks):
        if marks or breaks:
            for variant in variants:
                if (found := _marked(variant, breaks, source)) is not None:
                    return found
    if _is_close(mine, source):
        return _difference(mine, source, _window(mine, source))
    if mine.word_count < SHORT_WORDS and (window := _short_window(mine, source)) is not None:
        return _difference(mine, source, window)
    return Comparison(ABSENT)


def places(quotation: str | Words, source_text: str | Iterable[str] | Words) -> list[tuple[int, int]]:
    """Every place where the whole quotation stands word for word, as offsets into ``Words.text`` of the source."""
    mine, source = read(quotation), read(source_text)
    if not mine.plain:
        return []
    out: set[tuple[int, int]] = set()
    for words, _, _ in _hyphen_variants(mine, source):
        items = _trimmed(list(words))
        for at in _starts(items, source):
            out.add((source.starts[at], source.ends[at + len(items) - 1]))
    return sorted(out)
