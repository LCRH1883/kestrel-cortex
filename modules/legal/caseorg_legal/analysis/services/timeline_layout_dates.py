"""Dates as they stand in a heading, a column, a labelled field or at the start of a list line.

A day may lack its year ("4 March" under "Notebook 2025") or have two readings ("04/05/2025"). ``Settings`` holds what the
document itself says about both. What the document does not settle is not a date here.
"""

import re
from calendar import monthrange
from dataclasses import dataclass
from datetime import date

from .timeline_dates import MONTH, MONTH_NUMBERS

_WEEKDAY = r"(?:(?:Mon|Tues?|Wed(?:nes)?|Thu(?:rs)?|Fri|Sat(?:ur)?|Sun)(?:day)?\.?,?\s+)?"
_WEEKDAY_AFTER = r"(?:,?\s*\(?(?:Mon|Tues?|Wed(?:nes)?|Thu(?:rs)?|Fri|Sat(?:ur)?|Sun)(?:day)?\.?\)?(?![A-Za-z]))?"
_KO_WEEKDAY = r"(?:\s*[(（]\s*[월화수목금토일](?:요일)?\s*[)）]|\s+[월화수목금토일](?:요일)?(?![가-힣]))?"
_ABOUT = r"(?P<about>(?:about|around|approx(?:imately)?\.?|circa|c\.|약|대략)\s+)?"
_END = r"(?![\w/]|[.-]\d)"
_FORMS = tuple(re.compile(rf"{_ABOUT}{form}", re.I) for form in (
    rf"(?P<y>[12]\d{{3}})\s*년\s*(?P<m>\d{{1,2}})\s*월\s*(?P<d>\d{{1,2}})\s*일{_KO_WEEKDAY}",
    rf"(?P<y>[12]\d{{3}})\s*년\s*(?P<m>\d{{1,2}})\s*월(?!\s*\d)",
    rf"(?P<m>\d{{1,2}})\s*월\s*(?P<d>\d{{1,2}})\s*일{_KO_WEEKDAY}",
    r"(?P<m>\d{1,2})\s*월(?!\s*\d)(?![가-힣])",
    rf"{_WEEKDAY}(?P<y>[12]\d{{3}})(?P<s>[-./])\s?(?P<m>\d{{1,2}})(?P=s)\s?(?P<d>\d{{1,2}})(?!\d)\.?{_KO_WEEKDAY}{_WEEKDAY_AFTER}(?![A-Za-z\d/-])",
    r"(?P<y>[12]\d{3})[-./](?P<m>\d{1,2})(?![\d./-])",
    rf"{_WEEKDAY}(?P<d>\d{{1,2}})(?:st|nd|rd|th)?[ -]+(?:of\s+)?(?P<mn>{MONTH})\b\.?,?(?:[ -]+(?P<y>[12]\d{{3}})|\s+'?(?P<yy>\d{{2}})(?![\d:.]))?{_END}{_WEEKDAY_AFTER}",
    rf"{_WEEKDAY}(?P<mn>{MONTH})\b\.?\s+(?P<d>\d{{1,2}})(?:st|nd|rd|th)?(?:,?\s+(?P<y>[12]\d{{3}}))?(?![\w/:]|[.-]\d){_WEEKDAY_AFTER}",
    rf"(?P<mn>{MONTH})\b\.?(?:\s+(?P<y>[12]\d{{3}}))?(?![\w/-])(?!\s+\d)",
    rf"{_WEEKDAY}(?P<a>\d{{1,2}})(?P<s>[/.-])(?P<b>\d{{1,2}})(?P=s)(?P<y>[12]\d{{3}}|\d{{1,2}})(?!\d)\.?{_KO_WEEKDAY}{_WEEKDAY_AFTER}(?![A-Za-z\d/-])",
    rf"(?P<m>\d{{1,2}})/(?P<d>\d{{1,2}})(?![\d/%]){_KO_WEEKDAY}",
))
_WEEKDAY_NEEDED = _WEEKDAY.removesuffix("?")
_DAY_ONLY = (re.compile(rf"{_WEEKDAY_NEEDED}(?P<d>\d{{1,2}})(?:st|nd|rd|th)?(?![\w:./-])", re.I), re.compile(rf"(?P<d>\d{{1,2}})일(?![가-힣]){_KO_WEEKDAY}\.?"))
_SHORT = re.compile(rf"(?P<m>\d{{1,2}})[./]\s?(?P<d>\d{{1,2}})(?![\d%/]|\.\d)\.?{_KO_WEEKDAY}")
_TITLE_MONTH = (re.compile(rf"\b(?P<mn>{MONTH})\b\.?,?\s+(?P<y>[12]\d{{3}})\b", re.I), re.compile(r"(?P<y>[12]\d{3})\s*(?:년\s*|[./-]\s?)(?P<m>\d{1,2})(?:\s*월|(?![\d./-]))"))
_TO = re.compile(r"\s*(?:~|–|—|-|to|until|부터)\s*", re.I)
_AFTER_ABOUT = re.compile(r"\s*(?:경|쯤|무렵|즈음)(?![가-힣])")
_DAY_RANGE = re.compile(rf"(?P<a>\d{{1,2}})\s*(?:to|-|–|—)\s*(?P<b>\d{{1,2}})\s+(?P<mn>{MONTH})\b\.?(?:\s+(?P<y>[12]\d{{3}}))?", re.I)
_MONTH_DAY_RANGE = re.compile(rf"(?P<mn>{MONTH})\b\.?\s+(?P<a>\d{{1,2}})\s*(?:to|-|–|—)\s*(?P<b>\d{{1,2}})(?!\d)(?:,?\s+(?P<y>[12]\d{{3}}))?", re.I)
_BULLET = re.compile(r"\s*(?:[-–—•*·▪◦○●■□※]|\(?\d{1,2}[).](?=\s+\S))\s+")
_CLOCK = re.compile(
    r"(?:(?P<half>오전|오후)\s*)?(?P<h>[01]?\d|2[0-4])(?:(?P<sep>[:.h])(?P<n>[0-5]\d)|시(?:\s*(?P<k>[0-5]?\d)분)?)(?::[0-5]\d)?(?:\s*(?P<ap>[ap]\.?m\.?(?![a-z])))?(?!\d)(?:\s*경(?![가-힣]))?",
    re.I)
_SHIP_CLOCK = re.compile(r"(?P<h>[01]\d|2[0-3])(?P<n>[0-5]\d)(?=\s+[^\d\s])")
_YEAR = re.compile(r"(?<![\d/.,-])(20\d\d|19[5-9]\d)(?![\d/-]|[.,]\d)")
_NOT_ITS_YEAR = re.compile(r"\b(?:form|version|revised|edition|born|d\.?o\.?b|act|order|model|no\.|©|copyright)\b|서식|개정|년생|[).\d]\s*생|생년|약관|제정|제\s*\d", re.I)
_MONTH_FIRST = re.compile(r"month\s*/\s*day|mm\s*/\s*dd", re.I)
_DAY_FIRST = re.compile(r"day\s*/\s*month|dd\s*/\s*mm", re.I)


@dataclass
class Settings:
    """What a document settles for its own short dates. ``order``: "dmy", "mdy" or None. ``year``: the one its title names."""

    order: str | None = None
    year: int | None = None
    korean: bool = False
    month: int | None = None  # the only month the title names, for headings such as "Friday 11th"
    conflicting_order: bool = False
    short: bool = False  # "4.3" and "4/3" are month and day, because they stand in a column of days


def _pairs(texts):
    for text in texts:
        for match in re.finditer(r"(?<![\d./-])(\d{1,2})([/.-])(\d{1,2})\2(?:[12]\d{3}|\d{2})(?![\d/-]|\.\d)", text):
            yield int(match[1]), int(match[3])


def settle(texts, titles):
    """Read the order of day and month, and the year, from the whole document."""
    texts = list(texts)
    letters = "".join(texts)
    korean = len(re.findall(r"[가-힣]", letters)) * 2 > sum(c.isalpha() for c in letters)
    first = any(a > 12 >= b for a, b in _pairs(texts))
    second = any(b > 12 >= a for a, b in _pairs(texts))
    order = "dmy" if first and not second else "mdy" if second and not first else None
    said = {name for name, words in (("mdy", _MONTH_FIRST), ("dmy", _DAY_FIRST)) if any(words.search(t) for t in texts)}
    # A contradictory example cannot silently override a printed date format.
    conflict = ("mdy" in said and first) or ("dmy" in said and second) or len(said) > 1
    if conflict:
        order = None
    elif said:
        order = next(iter(said))
    years = {int(year) for title in titles if not _NOT_ITS_YEAR.search(title) for year in _YEAR.findall(title)}
    years |= {int(match["y"]) for title in titles if not _NOT_ITS_YEAR.search(title) for form in _TITLE_MONTH for match in form.finditer(title)}
    year = years.pop() if len(years) == 1 else None
    months = {MONTH_NUMBERS.get((parts.get("mn") or "").casefold().rstrip(".")) or int(parts["m"])
              for title in titles for form in _TITLE_MONTH for match in form.finditer(title) if (parts := match.groupdict())}
    month = months.pop() if year and len(months) == 1 else None
    return Settings(order, year, korean, month if month and month <= 12 else None, conflicting_order=conflict)


def _two_digits(year):
    return 2000 + year if year < 70 else 1900 + year


def _value(match, settings, year):
    """(precision, first day, last day) or None when the wording is no day or is not settled."""
    parts = match.groupdict()
    month = MONTH_NUMBERS.get((parts.get("mn") or "").casefold().rstrip(".")) or (int(parts["m"]) if parts.get("m") else None)
    day = int(parts["d"]) if parts.get("d") else None
    written = int(parts["y"]) if parts.get("y") else _two_digits(int(parts["yy"])) if parts.get("yy") else None
    if parts.get("a"):
        a, b = int(parts["a"]), int(parts["b"])
        if written < 100 and settings.korean:  # 25.9.15
            if a < 15 or not 1 <= b <= 12:
                return None
            return None if written > 31 else ("day", _two_digits(a), b, written)
        if len(parts["y"]) == 1 or (settings.conflicting_order and a != b):
            return None
        written = _two_digits(written) if written < 100 else written
        order = settings.order or ("dmy" if a > 12 else "mdy" if b > 12 else "dmy" if a == b else None)
        if order is None:
            return None
        day, month = (a, b) if order == "dmy" else (b, a)
    elif written is None and parts.get("m") and "/" in match[0] and not settings.korean and not settings.short:
        return None  # "6/4" without a year is a fraction, a flat or a size
    written = written or year or settings.year
    if month == 0 or day == 0:
        return None
    month = month or settings.month
    if not written or not month:
        return None
    return ("day", written, month, day) if day else ("month", written, month, None)


def _made(value):
    if not value:
        return None
    precision, year, month, day = value
    if not 1 <= month <= 12 or not 1950 <= year <= 2100 or (day and not 1 <= day <= monthrange(year, month)[1]):
        return None
    return {"precision": precision, "date_start": date(year, month, day or 1).isoformat()}


def _one(text, at, settings, year=None):
    for form in (*_FORMS, *((_SHORT,) if settings.short else ()), *(_DAY_ONLY if settings.month else ())):
        match = form.match(text, at)
        if match and (made := _made(_value(match, settings, year))):
            return match.end(), made, bool(match.groupdict().get("about"))
    return None


def leading(text, settings):
    """(start, end, date) for a date at the very start of a line, after a bullet, or None."""
    bullet = None if settings.short else _BULLET.match(text)  # "1. 9." is a day there, not a numbered line
    start = bullet.end() if bullet else len(text) - len(text.lstrip())
    if opened := re.compile(r"[\[(【<]\s*").match(text, start):
        start = opened.end()
    days = _DAY_RANGE.match(text, start) or _MONTH_DAY_RANGE.match(text, start)
    if days and (written := int(days["y"]) if days["y"] else settings.year):
        month = MONTH_NUMBERS[days["mn"].casefold().rstrip(".")]
        ends = [_made(("day", written, month, int(days[name]))) for name in "ab"]
        if all(ends) and ends[0]["date_start"] < ends[1]["date_start"]:
            return start, days.end(), _period(ends[0], ends[1], text[start:days.end()])
        return None
    found = _one(text, start, settings)
    if not found:
        return None
    end, value, about = found
    to = _TO.match(text, end)
    if to and value["precision"] == "day" and (last := _one(text, to.end(), settings, int(value["date_start"][:4]))):
        if last[1]["precision"] == "day" and last[1]["date_start"] > value["date_start"]:
            stop = re.compile(r"\s*까지").match(text, last[0])
            end = stop.end() if stop else last[0]
            return start, end, _period(value, last[1], text[start:end])
    if value["precision"] == "month" and not re.match(r"\s*(?:[:：–—-]|$|에(?=\s))", text[end:]):
        return None  # "May be late", "8월 관리비"
    if near := _AFTER_ABOUT.match(text, end):
        end, about = near.end(), True
    value["date_text"] = text[start:end].strip()
    if about:
        value["date_qualifier"] = "about"
    return start, end, value


def _period(first, last, wording):
    return {"precision": "day", "date_start": first["date_start"], "date_end": last["date_start"], "range_meaning": "lasted",
            "date_text": wording.strip()}


def clock(text, *, ship=False):
    """(end, "HH:MM") for a time at the start of ``text``, or None."""
    match = _CLOCK.match(text)
    if match and (match["sep"] != "." or match["ap"] or not re.match(r"\s*(?:[%x×]|(?:kg|g|km|m|cm|mm|ml|l|lb|oz|hrs?|hours?|min|pm|litres?|metres?|miles?)\b)", text[match.end():], re.I)):
        hour, minute = int(match["h"]), int(match["n"] or match["k"] or 0)
        afternoon = match["half"] == "오후" or (match["ap"] or "").lower().startswith("p")
        if afternoon and hour < 12:
            hour += 12
        elif hour == 12 and (match["half"] == "오전" or (match["ap"] or "").lower().startswith("a")):
            hour = 0
        return (match.end(), f"{hour:02d}:{minute:02d}") if hour < 24 else None
    if ship and (match := _SHIP_CLOCK.match(text)):
        return match.end(), f"{match['h']}:{match['n']}"
    return None


_ONLY_WEEKDAY = re.compile(r"^(?:[월화수목금토일](?:요일)?|(?:mon|tues?|wed(?:nes)?|thu(?:rs)?|fri|sat(?:ur)?|sun)(?:day)?|경|쯤)$", re.I)


def whole(text, settings):
    """The date when a cell or a line holds a date and nothing else but a weekday or a time. (start, end, date) or None."""
    found = leading(text, settings)
    if not found:
        return None
    start, end, value = found
    rest = text[end:].strip(" ,.()[]")
    rest = re.sub(r"^(?:about|around|at|approx\.?|약)\s+(?=\d|오)", "", rest, flags=re.I)
    if rest and value["precision"] == "day" and not value.get("date_end") and (time := clock(rest)):
        rest, value = rest[time[0]:].strip(" ,.()"), {**value, "time": time[1]}
        rest = re.sub(r"^(?:to|until|[-–~])\s*", "", rest)
        rest = rest[later[0]:] if (later := clock(rest)) else rest
    rest = _ONLY_WEEKDAY.sub("", rest)
    return None if any(char.isalnum() for char in rest) else (start, len(text.rstrip()), value)
