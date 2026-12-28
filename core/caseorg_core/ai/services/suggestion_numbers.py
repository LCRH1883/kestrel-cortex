"""Whether the numbers of a text are also in its translation: the reading behind ``number_missing``.

English and Korean only. ``number_wording`` works out the value of each number on both sides, so "41만" is 410,000. A
number is called missing in two cases only:

- the translation has another number of the same unit that nothing in the original accounts for ("28 days", "18일"), or
  each side has exactly one number left over;
- it has two or more digits, its form is certain, and the translation has no other way of saying it.

"All there" is said only when every number of two or more digits was found again by its value, as often as it was there. Anything else counts as not
run. Numbers that changed places, and numbers the translation adds, are not looked for.
"""

from __future__ import annotations

import re
from decimal import Decimal

from . import number_wording
from .number_units import CLOCK, HOURS, MONTH_NO, SIZES
from .number_wording import Number

MISSING, ALL_THERE, UNSURE = "missing", "all_there", "unsure"
MOST = 500  # numbers in one text: comparing each with each takes too long after that
SHOWN = 3  # numbers named in the sentence

# Words for an amount that is not a number: with one of them a number may be there in another form.
_VAGUE = {
    "en": re.compile(r"\b(?:half|halves|quarter(?:s|ly)?|thirds?|dozens?|score|several|few|all|entire(?:ly)?|whole|full(?:y)?|"
                     r"every|daily|weekly|monthly|yearly|annual(?:ly)?|overnight|around the clock|teen(?:s|agers?|age)?|[a-z]+ties)\b|[½¼¾]", re.I),
    "ko": re.compile(r"절반|(?<![가-힣])반(?![가-힣])|분기|몇|수[십백천만억]|여러|전부|전액|모두|전체|완전|종일|연중|상시|매[일주월년달]|[½¼¾]"
                     r"|(?<![가-힣])(?:열|스물|스무|서른|마흔|쉰|예순|일흔|여든|아흔)|[이삼사오육칠팔구]십"),
}
_VAGUE_LARGE = {
    "en": re.compile(r"\b(?:hundreds?|thousands?|millions?|billions?)\b", re.I),
    "ko": re.compile(r"수[십백천만억]|몇\s?[십백천만억]|[일이삼사오육칠팔구십백천][백천만억]"),
}
_NOT_DIGITS = {ord(c): None for c in " \t\n\r+-.()"}
_JOINED = re.compile(r"(?<![\d-])\d{2,}(?:-\d{2,})+(?![\d-])")
_OTHER_SCRIPT = re.compile(r"[\u3040-\u30ff\u4e00-\u9fff]")


def _same(a: Number, b: Number) -> bool:
    """One of the meanings has the same value; a length of time also in another unit."""
    for x, unit in a.meanings:
        for y, other in b.meanings:
            if (unit == CLOCK) != (other == CLOCK):
                time, (hour, bare) = (x, (y, other)) if unit == CLOCK else (y, (x, unit))
                if not bare and hour <= 24 and time == hour % 12 * 60:
                    return True  # "around 7"
                if bare in ("hour", "minute") and hour * 60 % 720 == time:
                    return True  # "1:24" for 1 minute 24 seconds
                continue
            if x == y and not (MONTH_NO in (unit, other) and unit != other):
                return True
            if unit in HOURS and other in HOURS:
                first, second = x * HOURS[unit], y * HOURS[other]
                # A month has 30 or 31 days.
                loose = unit != other and {unit, other} & {"month", "year"}
                if abs(first - second) <= max(first, second) * (Decimal("0.03") if loose else Decimal("0.0001")):
                    return True
            if unit != other and unit in SIZES and other in SIZES and SIZES[unit][0] == SIZES[other][0]:
                first, second = x * SIZES[unit][1], y * SIZES[other][1]
                if abs(first - second) <= max(first, second) * (Decimal("0.02") if SIZES[unit][0] == "area" else 0):
                    return True
    return False


def _units(n: Number) -> set[str]:
    return {unit for _, unit in n.meanings if unit}


def _is_one_of(n: Number, others: list[Number]) -> bool:
    return any(_same(n, other) for other in others)


def _held_together(n: Number, text: str) -> bool:
    """The same figures, grouped in another way: "025550142" or "+82 2 555 0142" for "02-555-0142"."""
    def digits(written: str) -> str:
        return re.sub(r"^\+\s?82[\s(-]*0?", "0", written.strip()).translate(_NOT_DIGITS)

    parts = [set(re.findall(r"\d+", run)) for run in _JOINED.findall(text)]
    if _JOINED.fullmatch(n.written) and set(re.findall(r"\d+", n.written)) <= set(re.findall(r"\d+", text)):
        return True  # "101-1502" for "101동 1502호"
    if n.written.isdigit() and n.long and any(n.written in run for run in parts):
        return True
    mine = digits(n.written)
    return len(mine) > 4 and "id" in _units(n) and any(digits(run) == mine for run in re.findall(r"\+?\d[\d\s.()-]*\d", text))


def _whole(n: Number) -> bool:
    """A value of a hundred or more, or three digits: it has no usual form in words."""
    return len(re.sub(r"\D", "", n.written)) > 2 or all(value >= 100 for value, unit in n.meanings if unit != CLOCK)


def compare(original: str, translation: str, language: str) -> tuple[str, list[str]]:
    """What the translation says of the original's numbers, and those that are missing, as the original writes them."""
    into = language.split("-")[0].casefold()
    original, translation = number_wording.plain(original), number_wording.plain(translation)
    if into not in _VAGUE or not original.strip() or not translation.strip():
        return UNSURE, []
    from_korean = bool(re.search("[가-힣]", original))
    if (into == "ko") == from_korean or len(_OTHER_SCRIPT.findall(original)) > 5:
        return UNSURE, []  # nothing was translated, or from a language with number words of its own
    if any(len(re.findall(r"\d+", text)) > 4 * MOST for text in (original, translation)):
        return UNSURE, []
    ours, ours_rest = number_wording.read(original, from_korean)
    theirs, rest = number_wording.read(translation, not from_korean)
    if max(len(ours), len(theirs)) > MOST:
        return UNSURE, []
    lost = [n for n in ours if not _is_one_of(n, theirs) and not _held_together(n, translation)]
    extra = [n for n in theirs if not _is_one_of(n, ours) and not _held_together(n, original)]
    sure_lost, sure_extra = [n for n in lost if n.sure], [n for n in extra if n.sure]
    vague, vague_large = _VAGUE[into].search(rest), _VAGUE_LARGE[into].search(rest)
    vague_here = _VAGUE["ko" if from_korean else "en"].search(ours_rest)
    missing = []
    for n in sure_lost:
        rivals = [e for e in sure_extra if _units(e) & _units(n)]
        if rivals or _only_two_left(lost, extra, vague or vague_here):
            missing.append(n)
        elif n.figures and n.long and CLOCK not in _units(n) and not vague_large and (
                _whole(n) or not vague and not any(not e.figures for e in extra)):
            missing.append(n)
    if missing:
        return MISSING, list(dict.fromkeys(n.written for n in missing))[:SHOWN]
    # A number in figures that was not found, or one in words of two or more digits, leaves the question open.
    if any(n.long or n.figures or n.sure for n in lost) or not any(n.long for n in ours) or _fewer(ours, theirs):
        return UNSURE, []
    return ALL_THERE, []


def _fewer(ours: list[Number], theirs: list[Number]) -> bool:
    """A number of two or more digits that the original has more often: one of them may have become another number."""
    return any(sum(_same(n, o) for o in ours) > sum(_same(n, t) for t in theirs) > 0 for n in ours if n.long)


def _only_two_left(lost: list[Number], extra: list[Number], vague) -> bool:
    """One number on each side that the other side does not have, and nothing else that could account for it."""
    # "one", "a month" and "첫" come and go with the language.
    lost, extra = ([n for n in side if n.sure or n.meanings[0][0] != 1] for side in (lost, extra))
    if vague or len(lost) != 1 or len(extra) != 1 or not (lost[0].sure and extra[0].sure):
        return False
    a, b = _units(lost[0]), _units(extra[0])
    return not (a and b)  # with two different units they need not be the same thing
