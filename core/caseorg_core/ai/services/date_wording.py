"""Every way a day is written in a passage, for ``suggestion_dates``: read, or seen but not readable.

``mention_candidates.find_dates`` marks dates for a person to look at, so it may leave a form out. A check that says a
date is *not* there may not: it also has to know which words might be a date that this reader cannot work out.

``read(text, near)`` gives each written day as one or more readings, and the months written without a day. Nothing here
decides anything. Text is read through ``plain``, which keeps every character in its place.
"""

from __future__ import annotations

import re
from calendar import monthrange
from dataclasses import dataclass, replace
from datetime import date

from .calendar_forms import full_dates, mask_identifiers
from .mention_candidates import MONTHS, year_options

_FRENCH = ("janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre",
           "décembre")
_NAMES = MONTHS | {name: n for n, name in enumerate(_FRENCH, 1)} | {"fevrier": 2, "aout": 8, "decembre": 12}
_WORDS_TOO = frozenset({"may", "march", "mar", "mars", "mai"})  # in small letters these are also ordinary words
_CJK = str.maketrans("年月日’‘–—−～〜／．", "년월일''---~~/.")

_MONTH_NAMES = "|".join(sorted(_NAMES, key=len, reverse=True))
_MON = "(?P<mn>" + _MONTH_NAMES + r")(?![^\W\d_])\.?"
_DAY = r"\d{1,2}(?!\d)(?:st|nd|rd|th|er)?"
_JOIN = r"\s{0,8}(?:,?\s{0,8}(?:and|or|to|through|until|&|et|au)\s|[,&-])\s{0,8}(?:the\s{1,8})?"
_DAYS = rf"(?P<days>{_DAY}(?:{_JOIN}{_DAY}(?!\s?(?::\d|h\b|[ap]\.?m\b))){{0,9}})"
_Y4 = r"(?P<y>(?:19|20)\d\d)(?!\d)"
_THEN = rf"\s{{0,8}}(?:\([^)\d]{{1,10}}\))?[\s,/-]{{0,8}}(?:(?:of|in the year|a\.?d\.?)\s{{1,8}})?{_Y4}"  # what may stand before the year
_BEFORE = r"(?<![A-Za-z0-9_.,/-])"
_AFTER = r"(?!\d|[/-]\d|[.,]\d)"
_FULL_DMY = rf"{_DAY}[ \t]+(?:{_MONTH_NAMES})\.?[ \t]+(?:19|20)\d\d"
_JOINED_DAYS = re.compile(rf"{_BEFORE}({_FULL_DMY})-(?={_FULL_DMY}{_AFTER})", re.I)
_FRAMED_DAY = re.compile(rf"[–—](?={_DAY}[ -](?:{_MONTH_NAMES})\.?[ -](?:19|20)\d\d[–—](?!\d))", re.I)
_PATTERNS = tuple((re.compile(p, re.I), order) for p, order in (  # earlier ones win where two overlap
    (r"(?<!\d)(?:(?P<y>\d{4})|(?P<yy>\d{2}))\s{0,8}년\s{0,8}(?P<m>\d{1,2})\s{0,8}월\s{0,8}(?P<d>\d{1,2})\s{0,8}일", "ymd"),
    (r"(?<!\d)(?P<y>\d{4})\s{0,8}년\s{0,8}(?P<m>\d{1,2})\s{0,8}월", "month"),
    (r"(?<!\d)(?P<m>\d{1,2})\s{0,8}월\s{0,8}(?P<d>\d{1,2})\s{0,8}일", "ymd"),
    (rf"{_BEFORE}(?P<y>\d{{4}})\s?(?P<s>[/.-])\s?(?P<m>\d{{1,2}})\s?(?P=s)\s?(?P<d>\d{{1,2}}){_AFTER}", "ymd"),
    (rf"{_BEFORE}(?P<y>(?:19|20)\d\d)(?P<s> )(?P<m>\d\d) (?P<d>\d\d)(?![\d:])", "ymd"),
    (rf"{_BEFORE}(?P<a>\d{{1,2}})(?P<s>[/.-])\s?(?P<b>\d{{1,2}})(?P=s)\s?(?P<c>\d{{4}}|\d{{1,2}}){_AFTER}", "numeric"),
    # The year of a day named with its month: "2024", "'24", "/24" and, after "17-Mar", "-24".
    (rf"{_BEFORE}{_DAYS}[\s/-]{{0,8}}(?:day\s{{1,8}})?(?:of\s{{1,8}})?{_MON}(?:{_THEN}|\s{{0,8}}[,/-]?\s{{0,8}}'(?P<yy>\d\d)(?!\d)"
     rf"|[/-](?P<yy2>\d\d)(?!\d))", "named"),
    (rf"(?<![^\W_]){_MON}[\s/-]{{0,8}}(?:the\s{{1,8}})?{_DAYS}(?:{_THEN}|\s{{0,8}},?\s{{0,8}}(?:of\s{{1,8}})?'(?P<yy>\d\d)(?!\d)"
     rf"|\s?/\s?(?P<yy2>\d\d)(?!\d|,?\s{{0,8}}(?:19|20)\d\d))", "named"),
    # Complete days with their own trailing year take priority over the
    # apparent year-first day in "Dec 20, 2024 - Jan 6, 2025".
    (rf"{_BEFORE}(?P<y>(?:19|20)\d\d)[\s,/-]{{0,8}}{_MON}[\s/-]{{0,8}}(?P<days>{_DAY})(?!\s?:)", "named"),
    (rf"(?<![^\W_]){_MON}[\s,-]{{0,8}}{_Y4}", "month"),
    (rf"(?<![^\W_]){_MON}[\s/-]{{0,8}}(?:the\s{{1,8}})?{_DAYS}", "named"),
    (rf"{_BEFORE}{_DAYS}[\s/-]{{0,8}}(?:day\s{{1,8}})?(?:of\s{{1,8}})?{_MON}", "named"),
))


@dataclass(frozen=True)
class Written:
    """One day as written. ``readings``: (year or None, month, day), more than one when the words allow it."""

    start: int
    end: int
    readings: tuple[tuple[int | None, int, int], ...]
    sure: bool = True  # False: the form is known, but it may mean something else
    order: str = ""  # "dmy" or "mdy" when figures can only be read that way
    figures: bool = False

    @property
    def years(self) -> set[int]:
        return {year for year, _, _ in self.readings if year is not None}


@dataclass(frozen=True)
class Wording:
    days: tuple[Written, ...]  # in the order of the text
    months: tuple[tuple[int, int], ...]
    impossible: bool  # something has the form of a date but no such day exists
    rest: str  # the text without what was read


def plain(text: str) -> str:
    """The text with one form of dash, quote mark and 年月日. Every character stays in its place."""
    # In a note like 'Entry—12-Jan-2025—Signed', keep the opening dash distinct
    # from the hyphen that would join a day to a file number.
    if "—" in text or "–" in text:
        text = _FRAMED_DAY.sub(" ", text)
    return text.translate(_CJK)


def _valid(year: int | None, month: int, day: int) -> bool:
    return (year is None or year > 0) and 1 <= month <= 12 and 1 <= day <= monthrange(year or 2000, month)[1]


def _readings(raw: str | None, month: int, day: int) -> tuple[tuple[int | None, int, int], ...]:
    """Validate each candidate separately. 29 February '00 is possible in only one century."""
    years = year_options(raw) if raw else (None,)
    return tuple((year, month, day) for year in years if _valid(year, month, day))


def _numeric(m: re.Match, near: date, korean: bool, order: str) -> Written | None:
    a, b, c = m["a"], m["b"], m["c"]
    if len(a) == 2 and len(c) < 3 and korean:  # the year comes first unless a slash date fits the other way
        year_first = _readings(a, int(b), int(c))
        other = (m["s"] == "/" and len(c) == 2 and near.year in year_options(c)
                 and sorted((int(a), int(b))) == sorted((near.month, near.day)))
        if year_first and (not other or (near.year, near.month, near.day) in year_first):
            return Written(m.start(), m.end(), year_first, figures=True)
    if len(c) == 1:
        return None  # "4.2.1" is more often a number of a section
    ways = {key: days for key, days in (("dmy", _readings(c, int(b), int(a))),
                                       ("mdy", _readings(c, int(a), int(b)))) if days}
    if order in ways:
        ways = {order: ways[order]}
    readings = tuple(sorted({day for days in ways.values() for day in days}))
    if not readings:
        return None
    only = next(iter(ways)) if len(ways) == 1 else ""
    return Written(m.start(), m.end(), readings, sure=not (korean and len(c) == 2 and m["s"] != "/"), order=only, figures=True)


def _named(m: re.Match, near: int) -> list[Written]:
    """"3-7 June 2024" is two written days: the 3rd and the 7th."""
    g = m.groupdict()
    month, small = _NAMES[g["mn"].casefold()], g["mn"].islower()
    short = g.get("yy") or g.get("yy2")
    year = g.get("y") or short
    out = []
    for n, d in enumerate(re.finditer(r"\d{1,2}", g["days"])):
        # "June 17/18" may be two nights, "June 3, 10" may be anything, and "may 4" need not be a month.
        doubt = (g.get("yy2") and int(short) == int(d[0]) + 1 and near not in year_options(short)) or (n and not year) or (
            small and not year and g["mn"] in _WORDS_TOO)
        start = m.start("days") + d.start()
        out.append(Written(start, start + len(d[0]), _readings(year, month, int(d[0])), sure=not doubt))
        if doubt and g.get("yy2"):
            out.append(Written(m.start("yy2"), m.end("yy2"), _readings(None, month, int(short)), sure=False))
    out[0] = replace(out[0], start=m.start())
    out[-1] = replace(out[-1], end=m.end())
    return out


def stated_order(text: str) -> str:
    """The order the text itself gives for its figures ("DD/MM/YYYY", "일/월/년"): "dmy", "mdy", "both" or ""."""
    found = set()
    for m in re.finditer(r"(?<![a-z])(d{1,2}|m{1,2})[\s/.-]{1,3}(d{1,2}|m{1,2})(?![a-z])", text, re.I):
        found.add(m[1][0].lower() + m[2][0].lower())
    for m in re.finditer(r"\b(day|month)\s?[\s/.,-]\s?(day|month)\s?[\s/.,-]\s?year\b|(일|월)\s?[/.,-]\s?(일|월)\s?[/.,-]\s?[년연]",
                         text, re.I):
        first = (m[1] or m[3]).lower()
        found.add("dm" if first in ("day", "일") else "md")
    found |= {"dm" for _ in re.finditer(r"\bday[ -]first\b", text, re.I)}
    found |= {"md" for _ in re.finditer(r"\bmonth[ -]first\b", text, re.I)}
    found &= {"dm", "md"}
    return "both" if len(found) > 1 else f"{found.pop()}y" if found else ""


def _available(pattern: re.Pattern, text: str, taken: bytearray):
    """An overlap can hide the next match, as in “17 Sep '25 and 18 October”.

    After reading the first date, reject “25 and 18 October” but resume
    just after the occupied digits so that “18 October” is still seen.
    """
    at = 0
    while match := pattern.search(text, at):
        occupied = taken.rfind(b"x", match.start(), match.end())
        if occupied != -1:
            at = occupied + 1
        else:
            at = match.end()
            yield match


def read(text: str, near: date, korean: bool) -> Wording:
    """Use the proposed day to check alternative formats, never to supply a missing century."""
    order = stated_order(text)
    # Let the second day follow a tight range dash without relaxing the rule for codes such as ID-2.
    scan = _JOINED_DAYS.sub(r"\1 ", mask_identifiers(text))
    spans: list[tuple[int, int]] = []
    taken = bytearray(len(text))
    days, months, impossible = [], set(), False
    for start, end, reading, figures in full_dates(scan):
        taken[start:end] = b"x" * (end - start)
        if _valid(*reading):
            days.append(Written(start, end, (reading,), figures=figures))
            spans.append((start, end))
        else:
            impossible = True
    for pattern, form in _PATTERNS:
        for m in _available(pattern, scan, taken):
            if form == "month":
                month = _NAMES[m["mn"].casefold()] if "mn" in m.groupdict() else int(m["m"])
                months.add((int(m["y"]), month))
                spans.append(m.span())
                taken[m.start():m.end()] = b"x" * (m.end() - m.start())
                continue
            if form == "named":
                found = _named(m, near.year)
            elif form == "numeric":
                one = _numeric(m, near, korean, order)
                if one is None and len(m["c"]) == 1:
                    continue
                found = [one] if one else []
            else:
                g = m.groupdict()
                readings = _readings(g.get("y") or g.get("yy"), int(g["m"]), int(g["d"]))
                found = [Written(m.start(), m.end(), readings, figures=bool(g.get("s")))]
            good = [w for w in found if w.readings]
            if not good or len(good) < len(found):
                impossible = True
            if good:
                spans.append(m.span())
                taken[m.start():m.end()] = b"x" * (m.end() - m.start())
                days += good
    rest, at = [], 0
    for start, end in sorted(spans):
        rest += [text[at:start], " …. " if text[end - 1] == "." else " … "]
        at = end
    rest = "".join([*rest, text[at:]])
    return Wording(tuple(sorted(days, key=lambda w: w.start)), tuple(sorted(months)), impossible, rest)
