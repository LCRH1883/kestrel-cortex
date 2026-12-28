"""Ordinary relative dates: "last night", "on Friday", "end of last month", "이달 초", "며칠 뒤".

Each phrase becomes the days it can mean, never fewer. "Last week" is a week and "a few days ago" is a range. A phrase
that can mean more than that stays undated.
"""

import calendar
import re
from datetime import date, timedelta

from caseorg_core.ai.services.mention_candidates import find_dates

from .timeline_language import KO_MONTH_PART, KO_WEEKDAY, KO_WEEKDAYS, MONTHS, NUMBERS, PARTS_KO, WEEKDAY, WEEKDAYS

UNKNOWN = {"precision": "unknown"}
SHORT = {"mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6}
_PART = r"(?:morning|afternoon|evening|night|lunchtime)"
_KO_PART = r"(?:\s*(?:새벽|아침|오전|낮|점심|오후|저녁|밤))?"
_KO_COUNTS = {
    "하루": 1, "이틀": 2, "사흘": 3, "나흘": 4, "닷새": 5, "엿새": 6, "보름": 15,
    "한": 1, "두": 2, "세": 3, "네": 4, "다섯": 5, "여섯": 6, "일": 1, "이": 2, "삼": 3, "사": 4,
}
_FEW = r"a\s+couple(?:\s+of)?|a\s+few|several|some"
_KO_END = r"(?=(?:에서|부터|까지|에는|에도|에|은|는|도|만|의|쯤|경)?(?![가-힣]))"
_NUMBER = r"\d{1,2}|" + "|".join(sorted(NUMBERS, key=len, reverse=True))


def day_value(value, end=None, **extra):
    row = {"precision": "day", "date_start": value.isoformat()}
    if end and end != value:
        row |= {"date_end": end.isoformat(), "range_meaning": "between"}
    return row | extra


def _week(base, weeks):
    monday = base - timedelta(days=base.weekday()) + timedelta(weeks=weeks)
    return day_value(monday, monday + timedelta(days=6))


def _month(base, months):
    year, month = divmod(base.year * 12 + base.month - 1 + months, 12)
    return date(year, month + 1, 1)


def _month_value(base, months):
    return {"precision": "month", "date_start": _month(base, months).isoformat()}


def _year_value(base, years):
    return {"precision": "year", "date_start": date(base.year + years, 1, 1).isoformat()}


def _month_part(base, months, part):
    first = _month(base, months)
    # Retain the future-date guard, without publishing estimated boundaries.
    if first.replace(day={"early": 1, "mid": 11, "late": 21}[part]) > base:
        return dict(UNKNOWN)
    return _month_value(base, months)


def recent_weekday(base, wanted):
    return day_value(base - timedelta(days=(base.weekday() - wanted) % 7 or 7))


def _weekend(base, weeks_back=1):
    if base.weekday() >= 5:
        return dict(UNKNOWN)
    saturday = base - timedelta(days=base.weekday() + 2 + 7 * (weeks_back - 1))
    return day_value(saturday, saturday + timedelta(days=1))


def _around(base, unit, vague, sign):
    """The days that "a couple of", "a few" or "several" can cover."""
    couple = "couple" in vague or vague == "두어"
    if unit == "day":
        low, high = (1, 4) if couple else (1, 7)
    elif unit == "week":
        low, high = (7, 28) if couple else (14, 49)
    else:
        return dict(UNKNOWN)
    ends = sorted((base + timedelta(days=sign * low), base + timedelta(days=sign * high)))
    return day_value(*ends)


_PARTS_EN = {"early": "early", "start": "early", "beginning": "early", "middle": "mid", "mid": "mid", "end": "late", "late": "late"}


def _weekday_en(match, base):
    return recent_weekday(base, SHORT[match["day"][:3].lower()])


def _hours(match, base):
    """Hours can cross midnight."""
    return day_value(base - timedelta(days=1), base)


# (pattern, value for a match and the day the message was written). Earlier patterns win where two overlap.
DEICTIC = tuple((re.compile(pattern, re.I), value) for pattern, value in (
    (r"\bthe night before last\b", lambda m, b: day_value(b - timedelta(days=2))),
    (rf"\bthe day before yesterday\b(?:\s+{_PART})?", lambda m, b: day_value(b - timedelta(days=2))),
    (rf"\b(?:yesterday(?:['’]s)?(?:\s+{_PART})?|last\s+night(?:['’]s)?)\b", lambda m, b: day_value(b - timedelta(days=1))),
    (rf"\b(?:(?:earlier|later)\s+)?today(?:['’]s)?\b|\bthis\s+(?:morning|afternoon)(?:['’]s)?\b|\bjust\s+now\b", lambda m, b: day_value(b)),
    (rf"\b(?:{_NUMBER}|\d+|{_FEW})\s+(?:minutes?|mins?|moments?)\s+ago\b", lambda m, b: day_value(b)),
    (rf"\b(?:{_NUMBER}|{_FEW}|half\s+an)\s+(?:hours?|hrs?)\s+ago\b", _hours),
    (r"\b(?<=was )just\b|\b(?<=were )just\b", lambda m, b: day_value(b)),
    (r"\bjust\s+(?=(?!wanted|thought|needed|hoped|wondered|tried|felt|had|was|were|did)(?:[a-z]{2,}ed|got|sent|left|came|told|rang|saw|"
     r"spoke|paid|met|broke|let|heard|gave|took|went|signed|lost|found|bought|sold)\b)", lambda m, b: day_value(b)),
    (r"\b(?:at\s+the\s+|the\s+)?(?P<part>start|beginning|middle|end)\s+of\s+(?P<which>last|the|this)\s+month\b", lambda m, b:
        dict(UNKNOWN) if m["part"].lower() == "end" and m["which"].lower() != "last"
        else _month_part(b, -1 if m["which"].lower() == "last" else 0, _PARTS_EN[m["part"].lower()])),
    (r"\b(?P<part>early|late|mid)[ -]+(?P<which>last|this)\s+month\b|\b(?P<part2>early|late)\s+in\s+the\s+month\b", lambda m, b:
        _month_part(b, -1 if (m["which"] or "").lower() == "last" else 0, _PARTS_EN[(m["part"] or m["part2"]).lower()])),
    (r"\b(?:(?P<part>start|beginning|early|end|late)\s+(?:of\s+)?)?(?P<which>last|earlier\s+this|this)\s+week\b(?!\s+(?:on\s+)?" + WEEKDAY + r")(?!end)",
        lambda m, b: _week(b, -1 if m["which"].lower() == "last" else 0)),
    (rf"\b(?:on\s+)?(?P<day>{WEEKDAY})\s+(?:of\s+)?last\s+week\b|\blast\s+week\s+on\s+(?P<day2>{WEEKDAY})\b", lambda m, b:
        day_value(b - timedelta(days=b.weekday() + 7 - SHORT[(m["day"] or m["day2"])[:3].lower()]))),
    (r"\b(?:last|earlier\s+this|this)\s+month\b", lambda m, b: _month_value(b, -1 if m[0].lower().startswith("last") else 0)),
    (r"\b(?:last|earlier\s+this|this)\s+year\b", lambda m, b: _year_value(b, -1 if m[0].lower().startswith("last") else 0)),
    (r"\b(?:over|at|on|during|this|last|this\s+past)\s+(?:the\s+)?weekend\b", lambda m, b: _weekend(b)),
    (rf"\b(?:about|around|roughly|some)\s+(?P<n>{_NUMBER})\s+(?P<unit>day|week)s?\s+ago\b", lambda m, b: day_value(
        b - timedelta(days=number(m["n"]) * (7 if m["unit"].lower() == "week" else 1)), date_qualifier="about")),
    (rf"\b(?P<few>{_FEW})\s+(?P<unit>day|week|month)s?\s+(?:ago|back|earlier)\b", lambda m, b: _around(b, m["unit"].lower(), m["few"].lower(), -1)),
    (rf"\b(?:about\s+|around\s+)?(?P<n>{_NUMBER})\s+(?P<unit>month|year)s?\s+ago\b", lambda m, b:
        _month_value(b, -number(m["n"])) if m["unit"].lower() == "month" else _year_value(b, -number(m["n"]))),
    (r"\bthe\s+other\s+(?:day|week|night)\b", lambda m, b: dict(UNKNOWN)),
    (rf"\b(?P<n>{_NUMBER})\s+(?P<unit>day|week)s?\s+ago\b", lambda m, b: day_value(
        b - timedelta(days=number(m["n"]) * (7 if m["unit"].lower() == "week" else 1)))),
    (rf"\blast\s+(?P<day>{WEEKDAY})\b(?:\s+{_PART}\b)?", _weekday_en),
    (r"\bon\s+(?P<day>Mon|Tues?|Weds?|Thu(?:rs)?|Fri|Sat|Sun)\b(?!\s*,?\s+(?:the\s+)?\d)", _weekday_en),
    (rf"(?<!next )(?<!this )(?<!every )(?<!each )(?<!following )(?<!previous )(?<!last )\b(?:on\s+(?:the\s+)?|this\s+past\s+)?(?P<day>{WEEKDAY})(?:\s+{_PART})?\b(?!\s*,?\s+(?:the\s+)?\d)(?!\s+(?:next|week)\b)",
        _weekday_en),
    # Korean
    (rf"(?<![가-힣])(?:그저께|그제|엊그제){_KO_PART}", lambda m, b: day_value(b - timedelta(days=2)) if m[0][0] == "그" else day_value(b - timedelta(days=3), b - timedelta(days=1))),
    (rf"(?<![가-힣])(?:어제{_KO_PART}|어젯밤|어제저녁|간밤|지난밤|작일)", lambda m, b: day_value(b - timedelta(days=1))),
    (rf"(?<![가-힣])(?:오늘{_KO_PART}(?:부로)?|금일{_KO_PART}|방금(?:\s*전)?|조금\s*전|좀\s*전|아까|막(?=\s))", lambda m, b: day_value(b)),
    (r"(?<![가-힣])(?:몇|\d{1,2})\s*분\s*전", lambda m, b: day_value(b)),
    (r"(?<![가-힣])(?:몇|\d{1,2}|한|두|세|네)\s*시간\s*전", _hours),
    (rf"(?<![가-힣])(?P<which>지지난\s*달|지난\s*달|저번\s*달|전월|이번\s*달|이\s*달|금월)\s*(?P<d>\d{{1,2}})일", lambda m, b:
        _day_in(_month(b, -2 if m["which"].startswith("지지") else 0 if m["which"][0] in "이금" else -1), int(m["d"]), b)),
    (rf"(?<![가-힣])(?P<which>지난\s*달|저번\s*달|전월|이번\s*달|이\s*달|금월)\s*{KO_MONTH_PART}", lambda m, b:
        _month_part(b, 0 if m["which"][0] in "이금" else -1, PARTS_KO[m["part"]])),
    (rf"(?<![가-힣])(?:지난\s*달|저번\s*달|전월){_KO_END}", lambda m, b: _month_value(b, -1)),
    (rf"(?<![가-힣])(?:이번\s*달|이\s*달|금월){_KO_END}", lambda m, b: _month_value(b, 0)),
    (rf"(?<![가-힣])(?P<year>재작년|작년|지난\s*해|올해|금년)\s*(?P<month>1[0-2]|[1-9])월(?!\s*\d)(?:\s*{KO_MONTH_PART})?",
        lambda m, b: _ko_month_of_year(m, b)),
    (rf"(?<![가-힣])(?:작년|지난\s*해){_KO_END}", lambda m, b: _year_value(b, -1)),
    (rf"(?<![가-힣])(?:재작년|지지난\s*해){_KO_END}", lambda m, b: _year_value(b, -2)),
    (rf"(?<![가-힣])(?:지지난\s*달|저저번\s*달){_KO_END}", lambda m, b: _month_value(b, -2)),
    (rf"(?<![가-힣])(?:지지난\s*주|저저번\s*주)(?!\s*(?:{KO_WEEKDAY})){_KO_END}", lambda m, b: _week(b, -2)),
    (rf"(?<![가-힣])(?:지지난\s*주|저저번\s*주)\s*(?P<day>{KO_WEEKDAY})", lambda m, b:
        day_value(b - timedelta(days=b.weekday() + 14 - KO_WEEKDAYS[m["day"]]))),
    (rf"(?<![가-힣])(?:올해|금년){_KO_END}", lambda m, b: _year_value(b, 0)),
    (rf"(?<![가-힣])(?:지난\s*주|저번\s*주)\s*(?P<day>{KO_WEEKDAY})", lambda m, b:
        day_value(b - timedelta(days=b.weekday() + 7 - KO_WEEKDAYS[m["day"]]))),
    (rf"(?<![가-힣])(?:지난\s*주|저번\s*주|전주)(?:\s*(?:초|말쯤|중|내내))?{_KO_END}", lambda m, b: _week(b, -1)),
    (rf"(?<![가-힣])(?:이번\s*주|금주){_KO_END}", lambda m, b: _week(b, 0)),
    (rf"(?<![가-힣])(?:지난\s*)?주말{_KO_END}", lambda m, b: _weekend(b)),
    (rf"(?<![가-힣])(?:며칠|몇\s*일)\s*전{_KO_END}", lambda m, b: _around(b, "day", "few", -1)),
    (rf"(?<![가-힣])몇\s*주\s*전{_KO_END}", lambda m, b: _around(b, "week", "few", -1)),
    (rf"(?<![가-힣])(?P<n>{'|'.join(_KO_COUNTS)}|\d{{1,2}})\s*(?P<unit>주일|주|개월|달|년|일)?\s*(?P<vague>쯤|정도)?\s*전{_KO_END}", lambda m, b: _ko_ago(m, b)),
    (rf"(?<![가-힣])(?<!다음 )(?<!매주 )(?<!이번 )(?<!매 )(?:지난\s*)?(?P<day>{KO_WEEKDAY}){_KO_PART}(?=에|날|부터|\s|$|[,.!?])(?!마다)", lambda m, b: recent_weekday(b, KO_WEEKDAYS[m["day"]])),
))

# "10월에", "2월 말에" with no year: the latest one, when it is within half a year.
_KO_MONTH_ONLY = re.compile(
    rf"(?<![\d년가-힣.])(?<!년 )(?<!년\s\s)(?P<month>1[0-2]|[1-9])월(?!\s*\d)(?:\s*{KO_MONTH_PART}(?:에는|에도|에|쯤|경|부터)"
    r"|(?:에|에는|에도|부터|쯤|경)(?![가-힣]))")

_DAY_OF_MONTH = re.compile(
    r"\bon\s+the\s+(?P<en>\d{1,2})(?:st|nd|rd|th)\b(?!\s+(?:floor|street|st|ave|avenue|of|day|time|try|attempt|page|item))"
    r"|(?<![\d월가-힣.])(?<!월 )(?P<ko>\d{1,2})일(?=\s*(?:에|날|밤|아침|오전|오후|저녁)(?!에?\s*(?:걸쳐|걸려|(?:한|두|세|\d)\s*번)))", re.I,
)


_KO_YEARS = {"재작년": -2, "작년": -1, "지난해": -1, "올해": 0, "금년": 0}


def _day_in(first, day, base):
    if not 1 <= day <= calendar.monthrange(first.year, first.month)[1] or first.replace(day=day) > base:
        return dict(UNKNOWN)
    return day_value(first.replace(day=day))


def _ko_month_of_year(match, base):
    year = base.year + _KO_YEARS[re.sub(r"\s", "", match["year"])]
    back = (year - base.year) * 12 + int(match["month"]) - base.month
    if back > 0:
        return dict(UNKNOWN)
    return _month_part(base, back, PARTS_KO[match["part"]]) if match["part"] else _month_value(base, back)


def named_year(passage, start, end, written_on):
    """The year in "작년 3월 5일" or "on March 5 last year", or None."""
    base = date.fromisoformat(written_on)
    if match := re.search(r"(?<![가-힣])(재작년|작년|지난\s*해|올해|금년)\s*$", passage[:start]):
        return base.year + _KO_YEARS[re.sub(r"\s", "", match[1])]
    if match := re.match(r"\s*,?\s+(?:of\s+)?(last|this)\s+year\b", passage[end:], re.I):
        return base.year - (match[1].lower() == "last")
    return None


def number(token):
    return int(token) if token.isdigit() else NUMBERS[token.lower()]


def _ko_ago(match, base, sign=-1):
    token, unit = match["n"], match["unit"]
    count = int(token) if token.isdigit() else _KO_COUNTS[token]
    about = {"date_qualifier": "about"} if match["vague"] else {}
    whole = token in ("하루", "이틀", "사흘", "나흘", "닷새", "엿새", "보름")
    if whole == bool(unit) or not count or count > 60:
        return dict(UNKNOWN)
    if whole or unit in ("일", "주", "주일"):
        return day_value(base + timedelta(days=sign * count * (7 if unit in ("주", "주일") else 1)), **about)
    return _year_value(base, sign * count) if unit == "년" else _month_value(base, sign * count)


def month_before(base, month, part=None):
    """The latest such month before the message, or a part of it, when that is within half a year."""
    back = (base.month - month) % 12
    if back > 6:
        return dict(UNKNOWN)
    return _month_part(base, -back, part) if part else _month_value(base, -back)


def day_of_month(match, base):
    wanted = int(match["en"] or match["ko"])
    for back in (0, -1):
        first = _month(base, back)
        if 1 <= wanted <= calendar.monthrange(first.year, first.month)[1] and first.replace(day=wanted) <= base:
            return day_value(first.replace(day=wanted))
        if back == 0 and wanted > calendar.monthrange(first.year, first.month)[1]:
            return dict(UNKNOWN)
    return dict(UNKNOWN)


def wordings(passage, written_on):
    """Relative wording read against the day the message was written: (start, end, date)."""
    base, found = date.fromisoformat(written_on), []

    def add(match, value):
        if not any(a < match.end() and match.start() < b for a, b, _ in found):
            text = re.sub(r"^\s*on\s+|\s+$", "", match[0], flags=re.I)
            found.append((match.start(), match.end(), {**value, "date_text": f"{text} (message dated {written_on})"}))

    for pattern, value in DEICTIC:
        for match in pattern.finditer(passage):
            add(match, value(match, base))
    for match in _KO_MONTH_ONLY.finditer(passage):
        add(match, month_before(base, int(match["month"]), PARTS_KO[match["part"]] if match["part"] else None))
    for match in _DAY_OF_MONTH.finditer(passage):
        add(match, day_of_month(match, base))
    return sorted(found, key=lambda row: row[0])


def without_year(value, written_on, days=None, named=None):
    """"April 3" or "in June" as the latest one before the message, when that is within half a year."""
    base, wording = date.fromisoformat(written_on), value.get("date_text", "")
    shown = {"date_text": f"{wording} (message dated {written_on})"}
    if wording in MONTHS:
        back = (base.month - MONTHS.index(wording) - 1) % 12
        return {**_month_value(base, -back), **shown} if back <= 6 else None
    if days:
        for year in (base.year, base.year - 1):
            try:
                first, last = (date(year, *day) for day in days)
            except ValueError:
                return None
            if first < last <= base:
                return {**day_value(first, last), "range_meaning": "lasted", **shown} if (base - last).days <= 183 else None
        return None
    mention = next((m for m in find_dates(wording) if m.precision == "day without year"), None)
    if mention is None or len(mention.readings) != 1:
        return None
    month, day = int(mention.readings[0][2:4]), int(mention.readings[0][5:7])
    if named is not None:
        try:
            return {**day_value(date(named, month, day)), **shown}
        except ValueError:
            return None
    for year in (base.year, base.year - 1):
        try:
            value = date(year, month, day)
        except ValueError:
            continue
        if value <= base:
            return {**day_value(value), **shown} if (base - value).days <= 183 else None
    return None


# ------------------------------------------------------------------ against another event

ANAPHORIC = tuple((re.compile(pattern, re.I), value) for pattern, value in (
    (rf"\b(?:later\s+)?(?:that|the\s+same)\s+(?:day|{_PART})\b", lambda m, b: day_value(b)),
    (rf"\bthe\s+(?:next|following)\s+(?:morning|afternoon|evening|night)\b|\bthe\s+(?:next|following)\s+day\b", lambda m, b: day_value(b + timedelta(days=1))),
    (r"\bthe\s+day\s+before(?=\s*[,.]|$)", lambda m, b: day_value(b - timedelta(days=1))),
    (r"\bthe\s+(?:next|following)\s+week\b|\bthe\s+week\s+after(?:\s+that)?\b(?!\s+(?:the|\w+ing)\b)", lambda m, b: _week(b, 1)),
    (r"\blater\s+(?:that|the\s+same)\s+week\b", lambda m, b: day_value(b, b + timedelta(days=6 - b.weekday()))),
    (r"\b(?:later\s+)?(?:that|the\s+same)\s+month\b", lambda m, b: _month_value(b, 0)),
    (rf"\b(?P<few>{_FEW})\s+(?P<unit>day|week|month)s?\s+(?:later|after(?:\s+that|wards)?)\b", lambda m, b: _around(b, m["unit"].lower(), m["few"].lower(), 1)),
    (rf"\b(?:about|around|roughly|some)\s+(?P<n>{_NUMBER})\s+(?P<unit>day|week)s?\s+later\b", lambda m, b: day_value(
        b + timedelta(days=number(m["n"]) * (7 if m["unit"].lower() == "week" else 1)), date_qualifier="about")),
    (r"\ba\s+day\s+or\s+two\s+later\b", lambda m, b: day_value(b + timedelta(days=1), b + timedelta(days=2))),
    (rf"\b(?P<n>{_NUMBER})\s+(?P<unit>day|week)s?\s+later\b", lambda m, b: day_value(
        b + timedelta(days=number(m["n"]) * (7 if m["unit"].lower() == "week" else 1)))),
    (rf"(?<![가-힣])(?:그날|그\s+날|당일|같은\s*날){_KO_PART}", lambda m, b: day_value(b)),
    (rf"(?<![가-힣])(?:그\s*|바로\s*)?전날{_KO_PART}", lambda m, b: day_value(b - timedelta(days=1))),
    (rf"(?<![가-힣])(?:그\s*)?(?:다음\s*날|이튿날|익일){_KO_PART}", lambda m, b: day_value(b + timedelta(days=1))),
    (rf"(?<![가-힣])(?:그\s*)?다음\s*주(?!\s*(?:{KO_WEEKDAY})){_KO_END}", lambda m, b: _week(b, 1)),
    (rf"(?<![가-힣])(?:하루\s*이틀)\s*(?:후|뒤){_KO_END}", lambda m, b: day_value(b + timedelta(days=1), b + timedelta(days=2))),
    (rf"(?<![가-힣])(?:며칠|몇\s*일)\s*(?:후|뒤){_KO_END}", lambda m, b: _around(b, "day", "few", 1)),
    (rf"(?<![가-힣])몇\s*주\s*(?:후|뒤){_KO_END}", lambda m, b: _around(b, "week", "few", 1)),
    (rf"(?<![가-힣])(?P<n>{'|'.join(_KO_COUNTS)}|\d{{1,2}})\s*(?P<unit>주일|주|일)?\s*(?P<vague>쯤|정도)?\s*(?:후|뒤){_KO_END}", lambda m, b: _ko_ago(m, b, 1)),
))


def after_event(passage, day):
    """"Two weeks later", "that evening": one phrase read against another event's day, or None."""
    base, found = date.fromisoformat(day), []
    for pattern, value in ANAPHORIC:
        for match in pattern.finditer(passage):
            if not any(a < match.end() and match.start() < b for a, b, _ in found):
                found.append((match.start(), match.end(), {
                    **value(match, base), "date_text": f"{match[0]} (relative to {day})"}))
    return found[0] if len(found) == 1 else None


_NAMED = re.compile(
    rf"\b(?:(?P<same>on)\s+the\s+(?:day|date)\s+of|(?:(?P<n>{_NUMBER})\s+(?P<unit>day|week)s?|the\s+(?P<one>day|week))\s+(?P<way>after|before))"
    r"\s+(?:the|that|our|my|his|her|their)\s+(?P<name>[a-z]+)\b(?!\s+of\b)", re.I,
)
_FAMILIES = (
    r"meet(?:ing)?s?|met", r"call(?:ed|s)?|phoned?|telephoned|rang|spoke", r"hearing|heard", r"sign(?:ed|ing)|execut(?:ed|ion)",
    r"inspect(?:ed|ion|or)?", r"deliver(?:y|ed|ies)?", r"pa(?:id|yment)", r"accident|crash(?:ed)?|collision|collided", r"trip|travel(?:led)?",
    r"sale|sold|completion|completed", r"fire|burn(?:ed|t)", r"flood(?:ed)?|leak(?:ed)?", r"surgery|operation|operated",
    r"mov(?:e|ed)|moving", r"mediat(?:ion|ed)", r"wedding|married", r"interview(?:ed)?", r"terminat(?:ion|ed)|dismiss(?:al|ed)"
    r"|fired",
)


def after_named(passage, events):
    """"Two weeks after the meeting", when exactly one earlier event with a day is a meeting. ``events``: (day, text)."""
    match = _NAMED.search(passage)
    if not match:
        return None
    name = match["name"].lower()
    family = next((f for f in _FAMILIES if re.fullmatch(f, name)), re.escape(name))
    fits = {day for day, text in events if re.search(rf"\b(?:{family})\b", text, re.I)}
    if len(fits) != 1:
        return None
    day = fits.pop()
    base, sign = date.fromisoformat(day), -1 if (match["way"] or "").lower() == "before" else 1
    if match["same"]:
        value = day_value(base)
    elif match["one"]:
        value = _week(base, sign) if match["one"].lower() == "week" else day_value(base + timedelta(days=sign))
    else:
        value = day_value(base + timedelta(days=sign * number(match["n"]) * (7 if match["unit"].lower() == "week" else 1)))
    return match.start(), match.end(), {**value, "date_text": f"{match[0]} (relative to {day})"}, day


_BEFORE_DATE = re.compile(
    r"\b(?:(?P<two>a\s+day\s+or\s+two)|the\s+(?P<one>day|week)|(?P<within>within)\s+(?P<n>\w+)\s+(?P<unit>day|week)s?)\s+"
    r"(?P<way>after|following|before|of)\s+(?:(?:the|that|our|my|his|her|their)\s+(?:\w+\s+){1,3}(?:of|on)\s+)?$", re.I,
)
_AFTER_DATE = re.compile(
    r"^\s*(?:에서|부터|로부터)?\s*(?:(?P<two>하루\s*이틀|하루나\s*이틀)\s*(?:정도\s*)?(?:지나서?|지난|후|뒤)|(?P<few>며칠)\s*(?:지나서?|지난|후|뒤|이후)"
    rf"|(?:[가-힣]+(?<![고며서])\s+){{0,2}}(?P<week>다음\s*주)(?!\s*(?:{KO_WEEKDAY}))|(?:[가-힣]+(?<![고며서])\s+){{0,2}}(?P<day>다음\s*날|이튿날)"
    r"|(?:바로\s*)?(?P<eve>전날|하루\s*전))",
)


def beside_date(passage, start, end, value):
    """"The week after May 8, 2026": a phrase around a written day. Returns (start, end, date) or None."""
    if value.get("precision") != "day" or value.get("date_end") or value.get("time"):
        return None
    base = date.fromisoformat(value["date_start"])
    if match := _BEFORE_DATE.search(passage[:start]):
        way = match["way"].lower()
        sign = -1 if way == "before" else 1
        if match["two"]:
            found = day_value(*sorted((base + timedelta(days=sign), base + timedelta(days=2 * sign))))
        elif match["one"] and way != "of":
            found = _week(base, sign) if match["one"].lower() == "week" else day_value(base + timedelta(days=sign))
        elif match["within"] and way != "before" and re.fullmatch(_NUMBER, match["n"], re.I):
            found = day_value(base, base + timedelta(days=number(match["n"]) * (7 if match["unit"].lower() == "week" else 1)))
        else:
            return None
        return match.start(), end, {**found, "date_text": passage[match.start():end]}
    if match := _AFTER_DATE.match(passage[end:]):
        if match["two"]:
            found = day_value(base + timedelta(days=1), base + timedelta(days=2))
        elif match["few"]:
            found = day_value(base, date_qualifier="after")
        elif match["eve"]:
            found = day_value(base - timedelta(days=1))
        else:
            found = _week(base, 1) if match["week"] else day_value(base + timedelta(days=1))
        return start, end + match.end(), {**found, "date_text": passage[start:end + match.end()]}
    return None


def strip_wording(passage):
    """The passage without its relative wording, to compare what two sources say happened."""
    for pattern, _ in (*DEICTIC, *ANAPHORIC):
        passage = pattern.sub(" ", passage)
    return passage
