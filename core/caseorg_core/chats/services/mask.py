"""A structure-only sample of a chat file, for an AI that proposes how to read it (plan §5.6).

Letters become ``a`` and digits ``9``; punctuation, spacing and line breaks stay. Words are kept as written only
when they are format words, never content:

- words the built-in profiles and the parser already know (month, weekday and AM/PM names, "Sent", "Received",
  "Saved", words of system lines such as "Messages and calls are end-to-end encrypted"), but not everyday words
  ("and", "to", "you" …);
- words that stand in the same place on at least ``POSITION_SHARE`` of the lines (a fixed label such as
  ``Sent to``). A sender's name in a two-person chat is on about half the lines, so it is masked.

For example ``2024-10-13, 12:06 a.m. - Alex Doe: Running late`` becomes
``9999-99-99, 99:99 a.m. - aaaa aaa: aaaaaaa aaaa``. No-break spaces read as spaces and invisible marks are dropped.
"""

from __future__ import annotations

import json
import re
import unicodedata
from collections import Counter
from functools import lru_cache

from ..parsers import patterns
from ..parsers import profiles as builtin

WORD = re.compile(r"[^\W\d_]+")
POSITION_SHARE = 0.8
POSITION_MIN = 5
POSITIONS = 4  # only the first words of a line are format candidates
STATS_LINES = 400
HEAD_LINES = 40
ODD_LINES = 20
MAX_LINE = 160
SPACES = {" ", " ", " ", " ", "\t"}
WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
KO_WEEKDAYS = ["월요일", "화요일", "수요일", "목요일", "금요일", "토요일", "일요일"]
PIECE_NAMES = set(patterns.PIECES)
# Everyday words that the built-in system lines happen to use: kept only when they stand in a fixed place.
COMMON = {"a", "an", "and", "are", "at", "by", "for", "here", "in", "is", "it", "of", "on", "or", "the", "this", "to",
          "was", "with", "you", "your", "has", "have", "this"}


@lru_cache(maxsize=1)
def known_words() -> frozenset[str]:
    """Format and locale words; every one is kept as written."""
    words: set[str] = set()
    for spec in builtin.BUILT_IN.values():
        text = json.dumps({k: v for k, v in spec.items() if k not in ("key", "label")}, ensure_ascii=False)
        text = re.sub(r"\\[a-zA-Z]", " ", text.replace("\\\\", "\\"))  # regex escapes (\d, \s) are not words
        words.update(w for w in WORD.findall(text) if len(w) >= 2 and w not in PIECE_NAMES and w.lower() not in COMMON)
    for ws in patterns.AMPM_WORDS.values():
        for w in ws:
            words.update(WORD.findall(w))
    for name in patterns.MONTHS + WEEKDAYS:
        words.update({name, name.capitalize(), name[:3].capitalize(), name.upper()})
    words.update(KO_WEEKDAYS)
    return frozenset(words)


def _clean(text: str) -> str:
    out = []
    for ch in text:
        if ch in SPACES:
            out.append(" ")
        elif unicodedata.category(ch) in ("Cf", "Cc"):
            continue
        else:
            out.append(ch)
    return "".join(out)


def _mask_word(word: str) -> str:
    return "a" * len(word)


def positional_words(texts: list[str]) -> set[str]:
    """Words found at the same word position on at least POSITION_SHARE of the non-blank lines."""
    lines = [t for t in texts if t.strip()]
    if not lines:
        return set()
    counts: Counter[tuple[int, str]] = Counter()
    for t in lines:
        for i, w in enumerate(WORD.findall(t)[:POSITIONS]):
            counts[(i, w)] += 1
    need = max(POSITION_MIN, POSITION_SHARE * len(lines))
    return {w for (_, w), n in counts.items() if n >= need}


def mask_line(text: str, keep: set[str] | frozenset[str]) -> str:
    text = _clean(text)
    out, pos = [], 0
    for m in WORD.finditer(text):
        out.append(re.sub(r"\d", "9", text[pos:m.start()]))
        word = m.group(0)
        out.append(word if word in keep else _mask_word(word))
        pos = m.end()
    out.append(re.sub(r"\d", "9", text[pos:]))
    masked = "".join(out)
    return masked if len(masked) <= MAX_LINE else masked[:MAX_LINE] + "…"


def sample(lines: list[tuple[int, str]], odd: list[int] | None = None) -> str:
    """The first lines of the file, then up to ODD_LINES lines the current rules can't read, all masked.

    ``lines`` is (line number, text) for the whole file in order; ``odd`` the numbers of unrecognised lines.
    Each line is shown as ``<number>| <masked text>`` so the AI can refer to it.
    """
    texts = {no: t for no, t in lines}
    keep = known_words() | positional_words([_clean(t) for _, t in lines[:STATS_LINES]])
    picked = [no for no, _ in lines[:HEAD_LINES]]
    extra = [no for no in (odd or []) if no not in set(picked)][:ODD_LINES]
    out = [f"{no}| {mask_line(texts[no], keep)}" for no in picked]
    if extra:
        out.append("… (lines the current rules can't read)")
        out += [f"{no}| {mask_line(texts.get(no, ''), keep)}" for no in extra]
    return "\n".join(out)
