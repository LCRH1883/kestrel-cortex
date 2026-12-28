"""More ways to write a day, for reports, minutes and chats: "28 feb", "mid-March", "between 19 and 21 April 2025",
"this evening", "7/20", "2. 19.", "10월 중순 이후". Each gives the days it can mean and never fewer.

They are read only in the languages named in ``CASEORG_CHRONOLOGY_STATES_LANGUAGES``.
"""

import calendar
import re
from datetime import date, timedelta

from caseorg_core.ai.services.mention_candidates import find_dates

from . import timeline_relative as relative
from .language_switch import languages_of, switched_on
from .timeline_dates import MONTH, MONTH_NUMBERS, dates_in
from .timeline_language import KO_MONTH_PART, KO_WEEKDAY, KO_WEEKDAYS, PARTS_KO

SETTING = "CASEORG_CHRONOLOGY_STATES_LANGUAGES"
UNKNOWN = {"precision": "unknown"}
_DAY = r"(?P<{0}>0?[1-9]|[12]\d|3[01])(?:st|nd|rd|th)?"
_YEAR = r"(?:,?\s+(?P<y>[12]\d{3}))?(?![\w/-])"
_WEEKDAY = r"(?:(?:Mon|Tues|Wednes|Thurs|Fri|Satur|Sun)day,?\s+)?"
_AND = r"\s*(?:and|to|through|until|[-–—])\s*"
_BETWEEN = re.compile(
    rf"\bbetween\s+(?:the\s+)?(?:{_DAY.format('a')}(?:\s+(?P<m0>{MONTH})\.?)?\s+and\s+(?:the\s+)?{_DAY.format('b')}\s+(?:of\s+)?(?P<m1>{MONTH})\.?"
    rf"|(?P<m2>{MONTH})\.?\s+{_DAY.format('c')}\s+and\s+(?:(?P<m3>{MONTH})\.?\s+)?{_DAY.format('d')}){_YEAR}", re.I)
_SPAN = re.compile(
    rf"(?<![\w/])(?:{_DAY.format('a')}(?:\s+(?P<m0>{MONTH})\.?)?{_AND}{_DAY.format('b')}\s+(?P<m1>{MONTH})\.?"
    rf"|(?P<m2>{MONTH})\.?\s+{_DAY.format('c')}{_AND}(?:(?P<m3>{MONTH})\.?\s+)?{_DAY.format('d')}){_YEAR}", re.I)
# "28 feb", "aug 7": the months a chat writes in lower case. "may 4" and "march 5" stay out unless a word before them helps.
_LOWER = re.compile(
    rf"(?<![\w/])(?:{_DAY.format('a')}\s+(?:of\s+)?(?P<m1>{MONTH})|(?P<m2>{MONTH})\.?\s+{_DAY.format('b')}){_YEAR}", re.I)
_LOWER_MONTH = re.compile(rf"\b(?:in|since|before|after|during|from)\s+(?P<m>{'|'.join(name.lower() for name in calendar.month_name[1:])})\b(?!\s+\d)")
_HOLIDAY = re.compile(r"\b(?P<name>Christmas\s+Eve|Christmas(?:\s+Day)?|Boxing\s+Day|New\s+Year['’]s\s+Day|New\s+Year['’]s\s+Eve|Hallowe['’]?en|Valentine['’]s\s+Day)"
                      r",?\s+(?P<y>[12]\d{3})\b", re.I)
_HOLIDAYS = {"christmas eve": (12, 24), "christmas": (12, 25), "christmas day": (12, 25), "boxing day": (12, 26), "new year's day": (1, 1),
             "new year's eve": (12, 31), "halloween": (10, 31), "hallowe'en": (10, 31), "valentine's day": (2, 14)}
_EN_SLASH = re.compile(r"\b(?:on|since|from|dated|of)\s+(?P<a>\d{1,2})/(?P<b>\d{1,2})(?![\d/%])")
_SINCE_NTH = re.compile(r"\bsince\s+the\s+(?P<en>\d{1,2})(?:st|nd|rd|th)\b(?!\s+(?:of|floor|time|day)\b)(?P<ko>)?", re.I)
_NAMED_NIGHT = re.compile(r"(?<!next )(?<!this )(?<!every )(?<!on )\b(?P<d>mon|tues?|weds?|thu(?:rs)?|fri|sat|sun)(?:day)?\s+(?:nite|night|morning|afternoon|arvo|evening)\b", re.I)
_LAST_NITE = re.compile(r"\blast\s+nite\b", re.I)
_WEEK_AGO = re.compile(r"\b(?P<n>a|one|two|three|\d)\s+weeks?\s+ago\s+(?:today|to\s+the\s+day)\b", re.I)
_NEW_YEAR = re.compile(r"\b(?P<name>new\s+year['’]?s\s+(?:day|eve)|christmas\s+(?:day|eve)|boxing\s+day)\b(?!,?\s+\d{4})", re.I)
_MONTHS = re.compile(
    rf"\b(?P<how>from|between)\s+(?P<m1>{MONTH})\.?(?:\s+(?P<y1>[12]\d{{3}}))?\s+(?:to|until|till|through|and|[-–—])\s+(?P<m2>{MONTH})\.?,?\s+(?P<y2>[12]\d{{3}})\b"
    r"|(?P<y3>[12]\d{3})년\s*(?P<k1>1[0-2]|[1-9])월\s*(?:부터|에서|~|-)\s*(?:(?P<y4>[12]\d{3})년\s*)?(?P<k2>1[0-2]|[1-9])월(?!\s*\d)(?:\s*까지)?", re.I)
_KO_SPAN = re.compile(
    r"(?<![\d.\w])(?P<m1>1[0-2]|0?[1-9])(?P<sep>/|\.\s?)(?P<d1>3[01]|[12]\d|0?[1-9])\.?\s*(?:~|–|-|부터)\s*(?:(?P<m2>1[0-2]|0?[1-9])(?:/|\.\s?))?(?P<d2>3[01]|[12]\d|0?[1-9])(?:\.(?!\d)|(?!\d))(?:\s*까지)?")
_SAME_MONTH = re.compile(r"(?<![가-힣])같은\s*달\s*(?P<d>\d{1,2})일")
_KO_SLASH = re.compile(r"(?<![\d/.\w])(?P<m>1[0-2]|0?[1-9])/(?P<d>3[01]|[12]\d|0?[1-9])(?=\s*(?:에|부터|까지|현재|기준|일자|자|이후|경|오전|오후|\(|,|:|\s))(?!\s*(?:정도|이상|수준|지점|가량))")
_KO_DOTS = re.compile(r"(?<![\d.\w])(?<!\d\.\s)(?P<m>1[0-2]|0?[1-9])\.\s?(?P<d>3[01]|[12]\d|0?[1-9])\.(?!\s?\d)(?=\s*(?:\(|자|에|부터|까지|현재|기준|이후|경|[가-힣]))")

_SINCE_DAY = re.compile(r"\bsince\s+(?:last\s+)?(?P<d>mon|tues?|weds?|thu(?:rs)?|fri|sat|sun)\b(?!\s*,?\s+\d)", re.I)
_FIRST_OF = re.compile(rf"\bthe\s+first\s+(?:day\s+)?of\s+(?P<m1>{MONTH})\b{_YEAR}", re.I)
_KO_THIS_WEEK = re.compile(rf"(?<![가-힣])(?:이번|금)\s*주\s*(?P<d>{KO_WEEKDAY})")
_KO_PAST_MONTH = re.compile(rf"(?<![가-힣])지난\s+(?P<m>1[0-2]|[1-9])월(?!\s*\d)(?:\s*{KO_MONTH_PART})?")
_EVENING = re.compile(r"\b(?:earlier\s+)?(?:this\s+evening|tonight)(?:['’]s)?\b|\bearlier\s+on\b", re.I)
_PART = re.compile(
    rf"\b(?:(?P<part>early|mid|late)[ -]+(?:in\s+)?|(?:the\s+)?(?P<edge>beginning|start|middle|end)\s+of\s+)(?P<m>{MONTH})\b\.?(?!\s+\d)", re.I)
_PARTS = {"beginning": "early", "start": "early", "middle": "mid", "end": "late"}
_KO_MONTH = re.compile(
    rf"(?<![\d년가-힣.])(?<!년 )(?P<m>1[0-2]|[1-9])월(?!\s*\d)\s*(?:{KO_MONTH_PART})?"
    r"(?=\s*(?:이후|이래|들어|내내|까지|현재|한\s*달|중에?|의))"
)


def on(passage):
    return languages_of(passage) <= switched_on(SETTING)


def _number(name):
    return MONTH_NUMBERS[name.casefold().rstrip(".")]


def _span(match, meaning):
    """Two days of one or two months. Without a year they wait for the day the source was written."""
    groups = match.groupdict()
    if groups["a"]:
        first, last = (_number(groups["m0"] or groups["m1"]), int(groups["a"])), (_number(groups["m1"]), int(groups["b"]))
    else:
        first, last = (_number(groups["m2"]), int(groups["c"])), (_number(groups["m3"] or groups["m2"]), int(groups["d"]))
    if not groups["y"]:
        return {**UNKNOWN, "_days": (first, last), "_meaning": meaning}
    try:
        low, high = date(int(groups["y"]), *first), date(int(groups["y"]), *last)
    except ValueError:
        return None
    return {"precision": "day", "date_start": low.isoformat(), "date_end": high.isoformat(), "range_meaning": meaning} if low < high else None


def _month_day(month, day, year=None):
    if not 1 <= day <= calendar.monthrange(year or 2000, month)[1]:
        return None
    if year:
        return {"precision": "day", "date_start": date(year, month, day).isoformat()}
    return {**UNKNOWN, "_month_day": (month, day)}


def written(passage):
    """``dates_in`` and the further ways to write a day, as (start, end, date) in order."""
    known = dates_in(passage)
    if not on(passage):
        return known
    rows, backwards = [], []

    def add(start, end, value):
        if value and not any(a < end and start < b for a, b in backwards) and not any(a < end and start < b for a, b, _ in rows):
            rows.append((start, end, {**value, "date_text": passage[start:end]}))

    for pattern, meaning in ((_BETWEEN, "between"), (_SPAN, "lasted")):
        for match in pattern.finditer(passage):
            value = _span(match, meaning)
            if value is None:
                backwards.append(match.span())  # "April 14–10, 2026": neither day can be trusted.
            add(*match.span(), value)
    for match in _MONTHS.finditer(passage):
        korean = bool(match["k1"])
        y2 = int(match["y4"] or match["y3"]) if korean else int(match["y2"])
        y1 = int(match["y3"]) if korean else int(match["y1"] or y2)
        first, last = (int(match["k1"]), int(match["k2"])) if korean else (_number(match["m1"]), _number(match["m2"]))
        if (y1, first) < (y2, last):
            add(*match.span(), {"precision": "month", "date_start": date(y1, first, 1).isoformat(), "date_end": date(y2, last, 1).isoformat(),
                                "range_meaning": "between" if (match["how"] or "").lower() == "between" else "lasted"})
    for match in _KO_SPAN.finditer(passage) if re.search(r"[가-힣]", passage) else ():
        first = int(match["m1"]), int(match["d1"])
        add(*match.span(), {**UNKNOWN, "_days": (first, (int(match["m2"] or first[0]), int(match["d2"]))), "_meaning": "lasted"})
    # A range replaces the single days inside it.
    rows = [row for row in rows if not any(value.get("date_end") and a <= row[0] and row[1] <= b for a, b, value in known)]
    for start, end, value in known:
        if not any(a < end and start < b for a, b, _ in rows):
            rows.append((start, end, value))
    for match in _LOWER.finditer(passage):
        month, day = match["m1"] or match["m2"], int(match["a"] or match["b"])
        if month in ("may", "march", "mar", "sun") and match["m2"] and not re.search(r"\b(?:on|since|from|by|of|dated|until)\s+$", passage[:match.start()], re.I):
            continue
        add(*match.span(), _month_day(_number(month), day, int(match["y"]) if match["y"] else None))
    for match in _LOWER_MONTH.finditer(passage):
        add(*match.span("m"), {**UNKNOWN, "_month": _number(match["m"])})
    for match in _FIRST_OF.finditer(passage):
        add(*match.span(), _month_day(_number(match["m1"]), 1, int(match["y"]) if match["y"] else None))
    for match in _HOLIDAY.finditer(passage):
        name = " ".join(match["name"].lower().replace("’", "'").split())
        add(*match.span(), _month_day(*_HOLIDAYS[name], int(match["y"])))
    for match in _EN_SLASH.finditer(passage):
        a, b = int(match["a"]), int(match["b"])
        if (a > 12) != (b > 12) and min(a, b) >= 1:
            add(match.start("a"), match.end(), _month_day(min(a, b), max(a, b)))
    if re.search(r"[가-힣]", passage):
        for match in _SAME_MONTH.finditer(passage):
            add(*match.span(), {**UNKNOWN, "_same_month": int(match["d"])})
        for pattern in (_KO_SLASH, _KO_DOTS):
            for match in pattern.finditer(passage):
                add(*match.span(), _month_day(int(match["m"]), int(match["d"])))
    return sorted(rows, key=lambda row: row[0])


def plain(value):
    """The date fields without the notes this module keeps for itself."""
    return {key: item for key, item in value.items() if key not in ("_month_day", "_days", "_meaning", "_month", "_same_month")}


def after(value, earlier):
    """"2024년 8월 14일 계약하고 9월 2일 인도받았다", "같은 달 12일": a day that takes its year or month from the one written before it."""
    if earlier.get("precision") != "day" or not earlier.get("date_start"):
        return None
    base = date.fromisoformat(earlier.get("date_end") or earlier["date_start"])
    if value.get("_same_month"):
        month, day = base.month, value["_same_month"]
    elif value.get("_month_day"):
        month, day = value["_month_day"]
    else:
        found = next((m for m in find_dates(value.get("date_text", "")) if m.precision == "day without year"), None)
        if not found:
            return None
        month, day = int(found.readings[0][2:4]), int(found.readings[0][5:7])
    try:
        later = date(base.year, month, day)
    except ValueError:
        return None
    return {"precision": "day", "date_start": later.isoformat(), "date_text": value["date_text"]} if later >= base else None


def without_year(value, written_on, named=None):
    """Give a day found by ``written`` its year from the day the source was written, or None."""
    wording = {"date_text": f"{value['date_text']} (message dated {written_on})"}
    if days := value.get("_days"):
        found = relative.without_year(plain(value), written_on, days)
        return found and {**found, "range_meaning": value["_meaning"], **wording}
    if month := value.get("_month"):
        found = relative.without_year({"date_text": calendar.month_name[month]}, written_on)
    elif month_day := value.get("_month_day"):
        found = relative.without_year({"date_text": f"{month_day[0]}월 {month_day[1]}일"}, written_on, None, named)
    else:
        return None
    return found and {**found, **wording}


def wordings(passage, written_on):
    """The relative wordings of ``timeline_relative`` and a few more, as (start, end, date) in order."""
    known = relative.wordings(passage, written_on)
    if not on(passage):
        return known
    base, rows = date.fromisoformat(written_on), list(known)

    def replace(match, value, group=0):
        """A wording that holds a shorter known one, such as "a week ago today" or "이번 주 월요일"."""
        start, end = match.span(group)
        rows[:] = [row for row in rows if row[1] <= start or end <= row[0]]
        add(match, value, group)

    def add(match, value, group=0):
        start, end = match.span(group)
        if value and not any(a < end and start < b for a, b, _ in rows):
            rows.append((start, end, {**value, "date_text": f"{match[group].strip()} (message dated {written_on})"}))

    for match in _WEEK_AGO.finditer(passage):
        replace(match, relative.day_value(base - timedelta(weeks=relative.number(match["n"]))))
    for match in _LAST_NITE.finditer(passage):
        add(match, relative.day_value(base - timedelta(days=1)))
    for match in _NAMED_NIGHT.finditer(passage):
        add(match, relative.recent_weekday(base, relative.SHORT[match["d"][:3].lower()]))
    for match in _SINCE_NTH.finditer(passage):
        add(match, relative.day_of_month(match, base), "en")
    for match in _NEW_YEAR.finditer(passage):
        name = " ".join(match["name"].lower().replace("’", "'").replace("years", "year's").split())
        found = max((day for year in (base.year, base.year - 1) if (day := date(year, *_HOLIDAYS[name])) <= base), default=None)
        add(match, relative.day_value(found) if found and (base - found).days <= 183 else None)
    for match in _EVENING.finditer(passage):
        add(match, {"precision": "day", "date_start": base.isoformat()})
    for match in _PART.finditer(passage):
        part = (match["part"] or _PARTS[match["edge"].lower()]).lower()
        add(match, relative.month_before(base, _number(match["m"]), part))
    for match in _SINCE_DAY.finditer(passage):
        add(match, relative.recent_weekday(base, relative.SHORT[match["d"][:3].lower()]), "d")
    for match in _KO_THIS_WEEK.finditer(passage):
        back = base.weekday() - KO_WEEKDAYS[match["d"]]
        if back >= 0:
            replace(match, relative.day_value(base - timedelta(days=back)))
    for match in (*_KO_PAST_MONTH.finditer(passage), *_KO_MONTH.finditer(passage)):
        add(match, relative.month_before(base, int(match["m"]), PARTS_KO[match["part"]] if match["part"] else None))
    return sorted(rows, key=lambda row: row[0])
