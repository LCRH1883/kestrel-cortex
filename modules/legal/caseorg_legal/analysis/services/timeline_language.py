"""Literal temporal phrases that preserve both the wording and the stated reference date."""

import calendar
import re
from datetime import date, timedelta

NUMBERS = {
    "a": 1, "an": 1,
    **dict(zip("one two three four five six seven eight nine ten".split(), range(1, 11), strict=True)),
    "eleven": 11, "twelve": 12, "fifteen": 15, "twenty": 20, "thirty": 30,
}
COUNT = r"\d{1,3}|" + "|".join(sorted(NUMBERS, key=len, reverse=True))
WEEKDAYS = dict(zip("Monday Tuesday Wednesday Thursday Friday Saturday Sunday".split(), range(7), strict=True))
WEEKDAY = "|".join(WEEKDAYS)
KO_WEEKDAYS = {"월요일": 0, "화요일": 1, "수요일": 2, "목요일": 3, "금요일": 4, "토요일": 5, "일요일": 6}
KO_WEEKDAYS |= {name[0] + "욜": n for name, n in KO_WEEKDAYS.items()}
KO_WEEKDAY = "|".join(KO_WEEKDAYS)

MONTHS = ("January February March April May June July August September October November December").split()
MONTH_NUMBERS = {name.casefold(): n for n, month in enumerate(MONTHS, 1) for name in (month, month[:3])}
MONTH_RE = "|".join(sorted(MONTH_NUMBERS, key=len, reverse=True))
_KO_DAY_WORDS = {"하루": 1, "이틀": 2, "사흘": 3, "나흘": 4}
_KO_DAY_WORD = "|".join(_KO_DAY_WORDS)
_MAX_RELATIVE_DAYS = 14

OFFSET = re.compile(
    rf"\b(?P<count>{COUNT}) (?P<unit>days?|weeks?|months?|years?) (?P<direction>before|after)\s+$", re.I,
)
_KO_END = r"(?=(?:에서|부터|까지|으로|에|은|는|도|만|의)?(?![가-힣]))"
KO_OFFSET = re.compile(
    rf"^\s*(?:으로부터|로부터|에서|부터)?\s*"
    rf"(?:(?P<count>\d{{1,3}})\s*(?P<unit>일|주일|주|개월|달|년)|(?P<ko_word>{_KO_DAY_WORD}))\s*"
    rf"(?P<direction>전|후|뒤){_KO_END}"
)
_NOT_BEFORE_DATE = rf"(?!(?:\s+(?:{MONTH_RE}|\d{{4}}))\b)"
DEICTIC = re.compile(
    rf"(?:\b(?:day before yesterday|day after tomorrow|yesterday|today|tomorrow|"
    rf"(?P<same_day>(?:the|that) same day)|"
    rf"the (?P<rel_week>previous|following) week|"
    rf"(?P<rel_days>{COUNT}) days? (?P<rel_dir>earlier|before|later|after){_NOT_BEFORE_DATE}|"
    rf"(?P<past>{COUNT}) (?P<past_unit>days?|weeks?|months?|years?) ago|"
    rf"in (?P<future>{COUNT}) (?P<future_unit>days?|weeks?|months?|years?)|"
    rf"(?P<week_direction>last|next|this) (?P<weekday>{WEEKDAY}))\b|"
    rf"(?<![가-힣])(?:(?P<ko_day>그저께|그제|어제|오늘|내일|모레)|"
    rf"(?P<ko_same_day>같은\s*날|그\s*날)|"
    rf"(?P<ko_word_days>{_KO_DAY_WORD})\s*(?P<ko_word_dir>전|후|뒤)|"
    rf"(?P<ko_past>\d{{1,3}})\s*(?P<ko_past_unit>일|주일|주|개월|달|년)\s*전|"
    rf"(?P<ko_future>\d{{1,3}})\s*(?P<ko_future_unit>일|주일|주|개월|달|년)\s*(?:후|뒤)|"
    rf"(?P<ko_week_dir>지난|다음|이번)(?:\s*주)?\s*(?P<ko_weekday>{KO_WEEKDAY})|"
    rf"(?P<ko_rel_week>지난\s*주|다음\s*주)(?!\s*(?:{KO_WEEKDAY}))){_KO_END})",
    re.I,
)
ANAPHORIC = re.compile(
    rf"(?:\b(?:the (?P<direction>next|previous|following) (?P<span_unit>day|month|year)|"
    rf"(?P<same_day>(?:the|that) same day)|"
    rf"the (?P<rel_week>previous|following) week|"
    rf"(?P<rel_days>{COUNT}) days? (?P<rel_dir>before|after){_NOT_BEFORE_DATE}|"
    rf"(?P<count>{COUNT}) (?P<unit>days?|weeks?|months?|years?) (?P<movement>later|earlier)|"
    rf"the (?P<week_direction>following|previous) (?P<weekday>{WEEKDAY}))\b|"
    rf"(?<![가-힣])(?:(?P<ko_same_day>같은\s*날|그\s*날)|"
    rf"(?P<ko_step>다음\s*날|이튿날|익일|전날|전일|다음\s*달|지난\s*달|전달|다음\s*해|이듬해|전년)|"
    rf"(?P<ko_word_days>{_KO_DAY_WORD})\s*(?P<ko_word_dir>전|후|뒤)|"
    rf"(?P<ko_count>\d{{1,3}})\s*(?P<ko_unit>일|주일|주|개월|달|년)\s*(?P<ko_movement>후|뒤|전)|"
    rf"(?P<ko_rel_week>지난\s*주|다음\s*주)(?!\s*(?:{KO_WEEKDAY}))){_KO_END})",
    re.I,
)
PROCEDURAL_EVENT = re.compile(
    r"\b(?:pronounced|order(?:ed)?\s+entered|entered|filed|resolved|adjudged|heard|adjourned|adopted|"
    r"board\s+meeting\s+held|meeting\s+held|minutes\s+approved|executed|served|certified|judgment|decree)\b"
    r"|(?<![가-힣])(?:선고|판결|결정|결의|접수|제출|송달|개최|승인|체결|의결|기각|인용)(?![가-힣])",
    re.I,
)
ORDER = re.compile(r"^(?P<first>.+?)\s+(?P<operator>before|after)\s+(?P<second>.+)$", re.I)
KO_ORDER = re.compile(r"^(?P<first>.+?)\s+(?P<operator>이전에|전에|이후에|후에|뒤에)\s+(?P<second>.+)$")

_QUARTER_EN = re.compile(
    r"\b(?:Q(?P<q>[1-4])|(?:(?P<qword>first|second|third|fourth|1st|2nd|3rd|4th) quarter(?: of)?))"
    r"\s+(?P<year>[1-9]\d{3})\b",
    re.I,
)
_QUARTER_KO = re.compile(r"(?P<year>[1-9]\d{3})년\s*(?P<q>[1-4])분기")
_HALF_EN = re.compile(
    r"\b(?:H(?P<h>[12])|(?:(?P<hword>first|second) half(?: of)?))\s+(?P<year>[1-9]\d{3})\b", re.I,
)
_HALF_KO = re.compile(r"(?P<year>[1-9]\d{3})년\s*(?P<hword>상반기|하반기)")
_MONTH_PART_EN = re.compile(
    rf"\b(?P<part>early|mid|late)[ -]+(?P<month>{MONTH_RE})\.?(?:,?\s+|\s+)(?P<year>[1-9]\d{{3}})\b", re.I,
)
_MONTH_BOUNDARY_EN = re.compile(
    rf"\b(?:(?:at|by)\s+the\s+|the\s+)?(?P<part>beginning|start|middle|end)\s+of\s+"
    rf"(?P<month>{MONTH_RE})\.?(?:,?\s+|\s+)(?P<year>[1-9]\d{{3}})\b",
    re.I,
)
# Keep attached particles, but don't read the first syllable of 초안 (draft)
# or 말소 (cancellation) as the beginning or end of a month.
PARTS_KO = {
    "상순": "early", "초": "early", "초순": "early", "초반": "early",
    "중순": "mid", "중반": "mid", "말": "late", "하순": "late", "말경": "late",
}
KO_PERIOD_END = (
    r"(?=(?:쯤|경|께|무렵)?(?:에서|부터|까지|에|의|이후|이전|이래|현재|내내|로|으로)?"
    r"(?:은|는|도|만|을|를|이|가|으로|로|"
    r"이(?:다|었(?:다|어요|습니다|고|는데|죠)|며|고|라고|라서|에요)|입니다|였다|였습니다|예요)?(?![가-힣]))"
)
KO_MONTH_PART = rf"(?P<part>{'|'.join(sorted(PARTS_KO, key=len, reverse=True))}){KO_PERIOD_END}"
_MONTH_PART_KO = re.compile(r"(?<!\d)(?P<year>[1-9]\d{3})년\s*(?P<month>1[0-2]|0?[1-9])월\s*" + KO_MONTH_PART)
_MONTH_HALF_EN = re.compile(
    rf"\b(?:the\s+)?(?P<part>first|second)\s+half\s+of\s+(?P<month>{MONTH_RE})\.?,?\s+(?P<year>[1-9]\d{{3}})\b", re.I,
)
_MONTH_HALF_KO = re.compile(
    r"(?<!\d)(?P<year>[1-9]\d{3})년\s*(?P<month>1[0-2]|0?[1-9])월\s*(?P<part>전반|후반)(?:부|기)?" + KO_PERIOD_END
)
_YEAR_PART_EN = re.compile(r"\b(?P<part>early|mid|late)[ -]+(?P<year>[1-9]\d{3})\b", re.I)
_YEAR_BOUNDARY_EN = re.compile(
    r"\b(?:(?:at|by)\s+the\s+|the\s+)?(?P<part>beginning|start|end)\s+of\s+(?P<year>[1-9]\d{3})\b(?![-/.]\d)",
    re.I,
)
_YEAR_PART_KO = re.compile(r"(?<!\d)(?P<year>[1-9]\d{3})년\s*(?P<part>초반|초|중순|중반|말)" + KO_PERIOD_END)
_SEASON = re.compile(
    r"\b(?:spring|summer|autumn|fall|winter)(?: of)?\s+[1-9]\d{3}\b"
    r"|[1-9]\d{3}년\s*(?:봄|여름|가을|겨울)",
    re.I,
)
_Q_WORDS = {"first": 1, "1st": 1, "second": 2, "2nd": 2, "third": 3, "3rd": 3, "fourth": 4, "4th": 4}


def _count(token: str) -> int:
    return int(token) if token.isdigit() else NUMBERS[token.lower()]


def _unit_kind(unit: str) -> str:
    low = unit.lower()
    if low.startswith("day") or low == "일":
        return "day"
    if low.startswith("week") or low in ("주", "주일"):
        return "week"
    if low.startswith("month") or low in ("개월", "달"):
        return "month"
    return "year"


def _shift(base, days, wording):
    try:
        day = date.fromisoformat(base) + timedelta(days=days)
    except (ValueError, OverflowError):
        return {"precision": "unknown", "date_text": wording}
    return {"precision": "day", "date_start": day.isoformat(), "date_text": wording}


def _shift_months(base, months, wording, *, precision="day"):
    if months is None or months == 0 or abs(months) > 120:
        return {"precision": "unknown", "date_text": wording}
    try:
        origin = date.fromisoformat(base)
        total = origin.year * 12 + (origin.month - 1) + months
        year, month = divmod(total, 12)
        month += 1
        if precision == "month":
            return {"precision": "month", "date_start": date(year, month, 1).isoformat(), "date_text": wording}
        if precision == "year":
            return {"precision": "year", "date_start": date(year, 1, 1).isoformat(), "date_text": wording}
        # Fail closed instead of guessing Feb 28 for "one month after January 31".
        target = date(year, month, origin.day)
    except (ValueError, OverflowError):
        return {"precision": "unknown", "date_text": wording}
    return {"precision": "day", "date_start": target.isoformat(), "date_text": wording}


def _shift_unit(base, count, unit, sign, wording, *, base_precision="day"):
    if count <= 0:
        return {"precision": "unknown", "date_text": wording}
    kind = _unit_kind(unit)
    if kind in ("day", "week"):
        if base_precision != "day":
            return {"precision": "unknown", "date_text": wording}
        days = count * (7 if kind == "week" else 1) * sign
        return _bounded_shift(base, days, wording)
    if kind == "month":
        if count > 24 or base_precision not in ("day", "month"):
            return {"precision": "unknown", "date_text": wording}
        return _shift_months(base, count * sign, wording, precision=base_precision)
    if count > 10:
        return {"precision": "unknown", "date_text": wording}
    return _shift_months(base, count * 12 * sign, wording, precision=base_precision)


def _bounded_shift(base, days, wording):
    if days is None or abs(days) > 365:
        return {"precision": "unknown", "date_text": wording}
    return _shift(base, days, wording)


def _shift_week(base, weeks, wording):
    """Return a bounded 7-day calendar week (Mon–Sun) without inventing a single exact day."""
    try:
        origin = date.fromisoformat(base)
        monday = origin - timedelta(days=origin.weekday()) + timedelta(days=7 * weeks)
        sunday = monday + timedelta(days=6)
    except (ValueError, OverflowError):
        return {"precision": "unknown", "date_text": wording}
    return {
        "precision": "day",
        "date_start": monday.isoformat(),
        "date_end": sunday.isoformat(),
        "range_meaning": "between",
        "date_text": wording,
    }


def _bounded_rel_days(base, count, sign, wording):
    if not (1 <= count <= _MAX_RELATIVE_DAYS):
        return {"precision": "unknown", "date_text": wording}
    return _shift(base, count * sign, wording)


def is_procedural_passage(text: str) -> bool:
    return bool(PROCEDURAL_EVENT.search(text or ""))


def _weekday_shift(base, weekday, *, before):
    start = date.fromisoformat(base).weekday()
    target = KO_WEEKDAYS[weekday] if weekday in KO_WEEKDAYS else WEEKDAYS[weekday.title()]
    return -((start - target) % 7 or 7) if before else (target - start) % 7 or 7


def explicit_offset(passage, start, end, value):
    if value.get("date_end"):
        return None
    match = OFFSET.search(passage[:start])
    if match:
        wording = passage[match.start():end]
        if value.get("time") or value["precision"] == "unknown":
            return {"precision": "unknown", "date_text": wording}
        sign = 1 if match["direction"].lower() == "after" else -1
        return _shift_unit(
            value["date_start"], _count(match["count"]), match["unit"], sign, wording,
            base_precision=value["precision"],
        )
    ko_match = KO_OFFSET.match(passage[end:])
    if ko_match:
        wording = passage[start:end + ko_match.end()]
        if value.get("time") or value["precision"] == "unknown":
            return {"precision": "unknown", "date_text": wording}
        sign = -1 if ko_match["direction"] == "전" else 1
        if ko_match["ko_word"]:
            return _shift_unit(
                value["date_start"], _KO_DAY_WORDS[ko_match["ko_word"]], "일", sign, wording,
                base_precision=value["precision"],
            )
        return _shift_unit(
            value["date_start"], _count(ko_match["count"]), ko_match["unit"], sign, wording,
            base_precision=value["precision"],
        )
    return None


def relative_to_message(passage, reported_date):
    matches = list(DEICTIC.finditer(passage))
    if len(matches) != 1:
        return None
    match, = matches
    base = reported_date["date_start"]
    wording = f"{match[0]} (message dated {base})"
    if match["same_day"] or match["ko_same_day"]:
        return _bounded_shift(base, 0, wording)
    if match["rel_week"]:
        return _shift_week(base, -1 if match["rel_week"].lower() == "previous" else 1, wording)
    if match["ko_rel_week"]:
        return _shift_week(base, -1 if match["ko_rel_week"].startswith("지난") else 1, wording)
    if match["rel_days"]:
        sign = -1 if match["rel_dir"].lower() in ("earlier", "before") else 1
        return _bounded_rel_days(base, _count(match["rel_days"]), sign, wording)
    if match["ko_word_days"]:
        sign = -1 if match["ko_word_dir"] == "전" else 1
        return _bounded_shift(base, _KO_DAY_WORDS[match["ko_word_days"]] * sign, wording)
    if match["past"]:
        return _shift_unit(base, _count(match["past"]), match["past_unit"], -1, wording)
    if match["future"]:
        return _shift_unit(base, _count(match["future"]), match["future_unit"], 1, wording)
    if match["ko_past"]:
        return _shift_unit(base, _count(match["ko_past"]), match["ko_past_unit"], -1, wording)
    if match["ko_future"]:
        return _shift_unit(base, _count(match["ko_future"]), match["ko_future_unit"], 1, wording)
    if match["weekday"]:
        # "Next" and "this" can name different weeks under common conventions.
        days = _weekday_shift(base, match["weekday"], before=True) if match["week_direction"].lower() == "last" else None
        return _bounded_shift(base, days, wording)
    if match["ko_weekday"]:
        days = _weekday_shift(base, match["ko_weekday"], before=True) if match["ko_week_dir"] == "지난" else None
        return _bounded_shift(base, days, wording)
    if match["ko_day"]:
        days = {"그저께": -2, "그제": -2, "어제": -1, "오늘": 0, "내일": 1, "모레": 2}[match["ko_day"]]
        return _bounded_shift(base, days, wording)
    days = {"day before yesterday": -2, "yesterday": -1, "today": 0,
            "tomorrow": 1, "day after tomorrow": 2}[match[0].lower()]
    return _bounded_shift(base, days, wording)


def relative_to_preceding_day(passage, preceding):
    matches = list(ANAPHORIC.finditer(passage))
    if len(matches) != 1:
        return None
    match, = matches
    wording = f"{match[0]} (relative to {preceding})"
    if match["same_day"] or match["ko_same_day"]:
        return _bounded_shift(preceding, 0, wording)
    if match["rel_week"]:
        return _shift_week(preceding, -1 if match["rel_week"].lower() == "previous" else 1, wording)
    if match["ko_rel_week"]:
        return _shift_week(preceding, -1 if match["ko_rel_week"].startswith("지난") else 1, wording)
    if match["rel_days"]:
        sign = -1 if match["rel_dir"].lower() == "before" else 1
        return _bounded_rel_days(preceding, _count(match["rel_days"]), sign, wording)
    if match["ko_word_days"]:
        sign = -1 if match["ko_word_dir"] == "전" else 1
        return _bounded_shift(preceding, _KO_DAY_WORDS[match["ko_word_days"]] * sign, wording)
    if match["weekday"]:
        days = _weekday_shift(preceding, match["weekday"], before=match["week_direction"].lower() == "previous")
        return _bounded_shift(preceding, days, wording)
    if match["count"]:
        sign = -1 if match["movement"].lower() == "earlier" else 1
        if _unit_kind(match["unit"]) == "day":
            return _bounded_rel_days(preceding, _count(match["count"]), sign, wording)
        return _shift_unit(preceding, _count(match["count"]), match["unit"], sign, wording)
    if match["ko_count"]:
        sign = -1 if match["ko_movement"] == "전" else 1
        return _shift_unit(preceding, _count(match["ko_count"]), match["ko_unit"], sign, wording)
    if match["ko_step"]:
        step = re.sub(r"\s+", "", match["ko_step"])
        if step in ("다음날", "이튿날", "익일"):
            return _bounded_shift(preceding, 1, wording)
        if step in ("전날", "전일"):
            return _bounded_shift(preceding, -1, wording)
        if step == "다음달":
            return _shift_months(preceding, 1, wording, precision="month")
        if step in ("지난달", "전달"):
            return _shift_months(preceding, -1, wording, precision="month")
        if step in ("다음해", "이듬해"):
            return _shift_months(preceding, 12, wording, precision="year")
        return _shift_months(preceding, -12, wording, precision="year")
    sign = -1 if match["direction"].lower() == "previous" else 1
    unit = match["span_unit"].lower()
    if unit == "month":
        return _shift_months(preceding, sign, wording, precision="month")
    if unit == "year":
        return _shift_months(preceding, 12 * sign, wording, precision="year")
    return _bounded_shift(preceding, sign, wording)


_APPROXIMATE_MONTHS = (_MONTH_PART_EN, _MONTH_BOUNDARY_EN, _MONTH_PART_KO)


def approximate_month(text):
    return any(pattern.fullmatch(text) for pattern in _APPROXIMATE_MONTHS)


def calendar_periods(passage: str) -> list[tuple[int, int, dict]]:
    """Parse explicit, bounded calendar-period expressions (quarters, half-years, approximate months)."""
    found: list[tuple[int, int, dict]] = []

    def add(start: int, end: int, value: dict):
        if not any(a < end and start < b for a, b, _ in found):
            found.append((start, end, value))

    for pattern in (_MONTH_HALF_EN, _MONTH_HALF_KO):
        for match in pattern.finditer(passage):
            year = int(match["year"])
            month = int(match["month"]) if match["month"].isdigit() else MONTH_NUMBERS[match["month"].casefold()]
            lo, hi = (1, 15) if match["part"].lower() in ("first", "전반") else (16, calendar.monthrange(year, month)[1])
            add(match.start(), match.end(), {
                "precision": "day",
                "date_start": date(year, month, lo).isoformat(),
                "date_end": date(year, month, hi).isoformat(),
                "range_meaning": "between",
                "date_text": match[0],
            })
    # "11월 말" and "late November" describe part of a month without
    # supplying endpoints. Keep that wording alongside the month for review.
    for pattern in _APPROXIMATE_MONTHS:
        for match in pattern.finditer(passage):
            month = int(match["month"]) if match["month"].isdigit() else MONTH_NUMBERS[match["month"].casefold()]
            add(match.start(), match.end(), {
                "precision": "month",
                "date_start": date(int(match["year"]), month, 1).isoformat(),
                "date_text": match[0],
            })
    for match in _QUARTER_EN.finditer(passage):
        year = int(match["year"])
        q = int(match["q"]) if match["q"] else _Q_WORDS[match["qword"].lower()]
        start_month = (q - 1) * 3 + 1
        add(match.start(), match.end(), {
            "precision": "month",
            "date_start": date(year, start_month, 1).isoformat(),
            "date_end": date(year, start_month + 2, 1).isoformat(),
            "range_meaning": "between",
            "date_text": match[0],
        })
    for match in _QUARTER_KO.finditer(passage):
        year, q = int(match["year"]), int(match["q"])
        start_month = (q - 1) * 3 + 1
        add(match.start(), match.end(), {
            "precision": "month",
            "date_start": date(year, start_month, 1).isoformat(),
            "date_end": date(year, start_month + 2, 1).isoformat(),
            "range_meaning": "between",
            "date_text": match[0],
        })
    for match in _HALF_EN.finditer(passage):
        year = int(match["year"])
        h = int(match["h"]) if match["h"] else (1 if match["hword"].lower() == "first" else 2)
        start_month = 1 if h == 1 else 7
        add(match.start(), match.end(), {
            "precision": "month",
            "date_start": date(year, start_month, 1).isoformat(),
            "date_end": date(year, start_month + 5, 1).isoformat(),
            "range_meaning": "between",
            "date_text": match[0],
        })
    for match in _HALF_KO.finditer(passage):
        year = int(match["year"])
        start_month = 1 if match["hword"] == "상반기" else 7
        add(match.start(), match.end(), {
            "precision": "month",
            "date_start": date(year, start_month, 1).isoformat(),
            "date_end": date(year, start_month + 5, 1).isoformat(),
            "range_meaning": "between",
            "date_text": match[0],
        })
    for match in _YEAR_PART_EN.finditer(passage):
        year = int(match["year"])
        add(match.start(), match.end(), {
            "precision": "year",
            "date_start": f"{year:04d}-01-01",
            "date_text": match[0],
        })
    for match in _YEAR_BOUNDARY_EN.finditer(passage):
        year = int(match["year"])
        add(match.start(), match.end(), {
            "precision": "year",
            "date_start": f"{year:04d}-01-01",
            "date_text": match[0],
        })
    for match in _YEAR_PART_KO.finditer(passage):
        year = int(match["year"])
        add(match.start(), match.end(), {
            "precision": "year",
            "date_start": f"{year:04d}-01-01",
            "date_text": match[0],
        })
    for match in _SEASON.finditer(passage):
        # Seasons vary by hemisphere; keep exact wording for human review.
        add(match.start(), match.end(), {"precision": "unknown", "date_text": match[0]})
    return sorted(found, key=lambda row: row[0])


def projected_order(links):
    """Bound transitive order to visible, reviewed and undisputed source assertions."""
    edges = {}
    for link in links:
        if (link.get("relation_kind") == "precedes" and link.get("review_status") == "reviewed"
                and link.get("dispute_state") != "disputed"):
            edges.setdefault((link["from"], link["to"]), link["relation_id"])
    if len(edges) > 250:
        return {"inferred": [], "conflicts": [], "limited": True}
    outgoing = {}
    for start, end in sorted(edges):
        outgoing.setdefault(start, []).append(end)
    reachable = {}
    for start in outgoing:
        paths = {}
        todo = [(end, [edges[start, end]]) for end in outgoing[start]]
        for end, path in todo:
            if end in paths:
                continue
            paths[end] = path
            todo.extend((next_end, [*path, edges[end, next_end]]) for next_end in outgoing.get(end, ()))
        reachable[start] = paths
    cycles = {start for start, paths in reachable.items() if start in paths}
    if cycles:
        # Do not derive order from a contradictory graph. Keep the reviewed records intact.
        conflicts = [edge for (a, b), edge in sorted(edges.items()) if a in reachable.get(b, {})]
        return {"inferred": [], "conflicts": conflicts, "limited": False}
    inferred = []
    for start, paths in reachable.items():
        for end, path in paths.items():
            if len(path) > 1:
                inferred.append({"from": start, "to": end, "relations": path})
                if len(inferred) == 100:
                    return {"inferred": inferred, "conflicts": [], "limited": True}
    return {"inferred": inferred, "conflicts": [], "limited": False}
