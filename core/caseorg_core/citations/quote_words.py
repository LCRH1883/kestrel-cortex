"""A text as comparable words, with the way back to its own wording. Used by ``quote_compare``.

``read`` prepares a text once; ``fold`` is for a plain "is this inside that" question. The rules for what does not count
as a difference (spaces, quotation marks, dashes, capitals, line-end hyphens) are listed in ``quote_compare``.
"""

from __future__ import annotations

import re
import unicodedata
from bisect import bisect_right
from collections import defaultdict
from collections.abc import Iterable
from functools import cached_property

from .quote_check import _FOLD, _NEGATIONS

ELLIPSIS = "…"
_LIGATURES = str.maketrans({"\ufb00": "ff", "\ufb01": "fi", "\ufb02": "fl", "\ufb03": "ffi", "\ufb04": "ffl",
                            "\ufb05": "st", "\ufb06": "st"})
FOLDS = {**_FOLD, 0x2015: "-", 0x2043: "-", 0xFF07: "'", 0xFF02: '"'}
_SOFT_BREAK = re.compile("\u00ad[ \t]*(?=\r?\n)")
_INVISIBLE = re.compile("[\u00ad\u200b-\u200d\u2060\ufeff]")
_LINE_MARKS = re.compile(r"^[ \t]*(?:(?:>[ \t]?)+[ \t]*)?(?:#{1,6}[ \t]+)?", re.MULTILINE)
_CJK = "\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff"
_TOKEN = re.compile(
    r"(?P<gap>\[\s*(?:…|\.(?:\s?\.){2,})\s*\]|…+|\.(?:[ ]?\.){2,})"
    rf"|[{_CJK}]"
    rf"|[^\W_{_CJK}]+(?:(?:'|(?<=\d)[.,:/](?=\d))[^\W_{_CJK}]+)*"
    r"|[^\w\s]"
)
_DROPPED = frozenset("\"'*`\\|•▪◦●■")  # quotation marks, Markdown marks, table bars and bullets are not words
_BLANK_LINE = re.compile(r"\n[ \t]*\n")
_KO_NOT = re.compile(r"않|못|아니|없|^안$")


def _clean(text: str) -> str:
    text = unicodedata.normalize("NFC", text or "").translate(_LIGATURES)
    text = _INVISIBLE.sub("", _SOFT_BREAK.sub("-", text))
    return _LINE_MARKS.sub("", text)


def fold(text: str) -> str:
    """One line of plain characters for a simple "is this inside that" question about part of a word or sentence."""
    return " ".join(_clean(text).translate(FOLDS).split()).casefold()


def is_negation(word: str) -> bool:
    return word in _NEGATIONS or word.endswith("n't") or bool(_KO_NOT.search(word))


def is_word(token: str) -> bool:
    return token[0].isalnum()


class Words:
    """A text as comparable words, with the way back to its own wording."""

    def __init__(self, parts: list[str], *, in_place: bool = False):
        cleaned = [_LINE_MARKS.sub(lambda m: " " * len(m[0]), p) if in_place else _clean(p) for p in parts]
        self.text = "\n\n".join(cleaned)
        self.part_starts: list[int] = []
        at = 0
        for part in cleaned:
            self.part_starts.append(at)
            at += len(part) + 2
        self.words: list[str] = []
        self.starts: list[int] = []
        self.ends: list[int] = []
        self.joined: set[str] = set()  # words that a line-end hyphen splits in this text
        self._tokenise()

    def _tokenise(self) -> None:
        folded = self.text.translate(FOLDS)  # one character for one character, so offsets stay true
        words, starts, ends = self.words, self.starts, self.ends
        small: dict[str, str] = {}
        for m in _TOKEN.finditer(folded):
            raw = m.group()
            if raw in _DROPPED:
                continue
            if m.lastgroup == "gap":
                word = ELLIPSIS
            else:
                word = small.get(raw) or small.setdefault(raw, raw.casefold())
            start, end = m.span()
            if word == "-" and words and words[-1] == "-":
                ends[-1] = end  # "--" is one dash
                continue
            if (len(words) > 1 and words[-1] == "-" and word.isalpha() and words[-2].isalpha()
                    and ends[-2] == starts[-1] and folded[ends[-1]:start].strip(" \t\r") == "\n"):
                joined = words[-2] + word
                self.joined.add(joined)
                words[-2:], starts[-2:], ends[-2:] = [joined], [starts[-2]], [end]
                continue
            words.append(word)
            starts.append(start)
            ends.append(end)

    def __len__(self) -> int:
        return len(self.words)

    @cached_property
    def index(self) -> dict[str, list[int]]:
        out: dict[str, list[int]] = defaultdict(list)
        for i, word in enumerate(self.words):
            out[word].append(i)
        return dict(out)

    @cached_property
    def plain(self) -> list[int]:
        """Positions of the real words (no punctuation)."""
        return [i for i, w in enumerate(self.words) if is_word(w)]

    @cached_property
    def masked(self) -> list[str]:
        """The real words with every number made alike, so a changed figure is still "close"."""
        return ["#" if self.words[i][0].isdigit() else self.words[i] for i in self.plain]

    @cached_property
    def runs(self) -> dict[tuple, list[int]]:
        out: dict[tuple, list[int]] = defaultdict(list)
        m = self.masked
        for i, run in enumerate(zip(m, m[1:], m[2:], strict=False)):
            out[run].append(i)
        return dict(out)

    @cached_property
    def paragraph_breaks(self) -> set[int]:
        """Offsets of the words that follow a blank line."""
        found = {bisect_right(self.starts, m.end() - 1) for m in _BLANK_LINE.finditer(self.text)}
        return {self.starts[i] for i in found - {0, len(self.words)}}

    @property
    def word_count(self) -> int:
        return len(self.plain)

    def slice(self, start: int, end: int) -> str:
        """The text's own wording from word ``start`` up to word ``end``, on one line."""
        if start >= end:
            return ""
        return " ".join(self.text[self.starts[start]:self.ends[end - 1]].split())

    def part_text(self, part: int) -> str:
        """One of the texts given to ``read``, as prepared."""
        end = self.part_starts[part + 1] - 2 if part + 1 < len(self.part_starts) else len(self.text)
        return self.text[self.part_starts[part]:end]

    def part_of(self, offset: int) -> int:
        """Which of the texts given to ``read`` an offset lies in."""
        return bisect_right(self.part_starts, offset) - 1


def read(text: str | Iterable[str] | Words) -> Words:
    """Prepare a text, or several texts that follow each other (paragraphs, pages), for ``compare``."""
    if isinstance(text, Words):
        return text
    return Words([text] if isinstance(text, str) else list(text))


def read_in_place(text: str) -> Words:
    """Prepare a text whose own offsets are needed, to change words in it. Nothing is removed, so a word that holds
    an invisible character or a ligature is not recognised."""
    return Words([text], in_place=True)
