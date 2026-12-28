"""Stateless date parsing, qualification, and sentence segmentation for chronology discovery."""

import re
from datetime import date, datetime

from caseorg_core.ai.services.calendar_forms import NUMERIC_YMD_RANGE, mask_identifiers
from caseorg_core.ai.services.mention_candidates import find_dates

from . import timeline_language

PASSAGE_LIMIT = 500
MONTHS = ("January February March April May June July August September October November December").split()
MONTH_NUMBERS = {
    **{name.casefold(): n for n, month in enumerate(MONTHS, 1) for name in (month, month[:3])},
    "sept": 9,
}
MONTH = "|".join(sorted(MONTH_NUMBERS, key=len, reverse=True))
ISO = r"\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2})?(?:Z|[+-]\d{2}:\d{2})?)?"
SLASH_YMD = r"[1-9]\d{3}/\d{1,2}/\d{1,2}"
ORDINAL_DAY = r"\d{1,2}(?:st|nd|rd|th)?"
DATES = re.compile(
    rf"(?<![\w/])(?:{ISO}|{SLASH_YMD}|"
    rf"(?:the +)?\d{{1,2}}(?:st|nd|rd|th) +(?:day +)?of +(?:{MONTH})\.?,? +\d{{4}}|"
    rf"(?:{MONTH})\.? +{ORDINAL_DAY},? +\d{{4}}|"
    rf"{ORDINAL_DAY} +(?:{MONTH})\.? +\d{{4}}|"
    rf"\d{{1,2}}-(?:{MONTH})-\d{{4}}|"
    rf"(?:{MONTH})-\d{{1,2}}-\d{{4}})(?![\w/:+\-]|\.\d)",
    re.IGNORECASE,
)

_RANGE_SEP = r"(?:\s*(?:~|–|—|-)\s*|\s+to\s+)"
_RANGE_MON_DAYS = re.compile(
    rf"(?<![\w/])(?P<m1>{MONTH})\.? +(?P<d1>{ORDINAL_DAY}){_RANGE_SEP}(?P<d2>{ORDINAL_DAY}),? +(?P<y>[1-9]\d{{3}})(?![\w/:+\-]|\.\d)",
    re.IGNORECASE,
)
_RANGE_DAYS_MON = re.compile(
    rf"(?<![\w/])(?P<d1>{ORDINAL_DAY}){_RANGE_SEP}(?P<d2>{ORDINAL_DAY}) +(?P<m1>{MONTH})\.? +(?P<y>[1-9]\d{{3}})(?![\w/:+\-]|\.\d)",
    re.IGNORECASE,
)
_RANGE_CROSS_MON = re.compile(
    rf"(?<![\w/])(?:(?P<m1>{MONTH})\.? +(?P<d1>{ORDINAL_DAY}){_RANGE_SEP}(?P<m2>{MONTH})\.? +(?P<d2>{ORDINAL_DAY}),?|"
    rf"(?P<d3>{ORDINAL_DAY}) +(?P<m3>{MONTH})\.?{_RANGE_SEP}(?P<d4>{ORDINAL_DAY}) +(?P<m4>{MONTH})\.?)"
    rf" +(?P<y>[1-9]\d{{3}})(?![\w/:+\-]|\.\d)",
    re.IGNORECASE,
)
# "부터 5일까지", "에서 5일 사이", "~ 5일". "부터 5일 동안" is a length of time, not a day.
_KO_TO_DAY = (
    r"\s*(?:\([^)]{1,4}\)\s*)?(?P<sep>~|–|—|-|부터|에서)\s*(?:(?P<m2>\d{1,2})\s*월\s*)?(?P<d2>\d{1,2})\s*일"
    r"(?:\s*\([^)]{1,4}\))?(?:\s*(?:까지|사이)|(?!\s*(?:간|동안|뒤|후|전|만|째|이상|이내|내내|연속)))"
)
_RANGE_KO_YMD = re.compile(
    r"(?<!\d)(?P<y>[1-9]\d{3})\s*년\s*(?P<m1>\d{1,2})\s*월\s*(?P<d1>\d{1,2})\s*일"
    rf"{_KO_TO_DAY}",
)
_RANGE_KO_MD = re.compile(rf"(?<![\d년.])(?<!년 )(?P<m1>\d{{1,2}})\s*월\s*(?P<d1>\d{{1,2}})\s*일{_KO_TO_DAY}")
_DOTTED_DAY = re.compile(r"(?:\d{4}\.\s?|(?<![\d.\w])(?<!\d\.\s))(?:1[0-2]|0?[1-9])\.\s?(?:3[01]|[12]\d|0?[1-9])$")

MULTI_QUALIFIER = re.compile(
    r"\b(on\s+or\s+about|in\s+or\s+around|prior\s+to|on\s+or\s+before|no\s+later\s+than|"
    r"not\s+later\s+than|subsequent\s+to|on\s+or\s+after|as\s+of)\s+$",
    re.I,
)
_MULTI_QUALIFIER_MAP = {
    "on or about": "about",
    "in or around": "about",
    "prior to": "before",
    "on or before": "before",
    "no later than": "before",
    "not later than": "before",
    "subsequent to": "after",
    "on or after": "after",
    "as of": None,
}
DEADLINE_MULTI_QUALIFIERS = frozenset({"prior to", "on or before", "no later than", "not later than"})
QUALIFIER = re.compile(r"\b(about|around|before|after|by|between|until|since|from)\s+$", re.I)
KO_PREFIX_QUALIFIER = re.compile(r"(?:약|대략)\s*$")
KO_SUFFIX_QUALIFIER = re.compile(r"^\s*(이전|이후|전(?=에|까지|\s)|후(?=에|로|부터|\s)|뒤(?=에|로|부터|\s)|경|쯤|무렵|즈음|전후|까지)"
                                 r"(?:에는|에도|에|부터|로|까지)?(?![가-힣])")
_KO_SUFFIX_MAP = {
    "이전": "before",
    "이후": "after",
    "전": "before",
    "후": "after",
    "뒤": "after",
    "경": "about",
    "쯤": "about",
    "무렵": "about",
    "즈음": "about",
    "전후": "about",
}
_ORDINAL_STRIP = re.compile(r"^(\d{1,2})(?:st|nd|rd|th)$", re.I)

_ABBREVS = frozenset({
    "mr", "mrs", "ms", "dr", "prof", "sr", "jr", "st", "no", "inc", "ltd", "corp", "co",
    "ex", "ref", "fig", "art", "sec", "para", "vol", "jan", "feb", "mar", "apr", "jun",
    "jul", "aug", "sep", "sept", "oct", "nov", "dec", "vs", "cf", "p", "pp", "v", "e.g", "i.e",
})
SENTENCE_GAP = re.compile(
    r"(?<=[.!?。！？]) +(?=[A-Z가-힣\"“])|(?<=[다요]\.) +(?=\d)|(?<=[a-z]{3}\.) +(?=\d+ (?:days?|weeks?|months?|years?) (?:later|after|before|earlier)\b)"
)


def iso_date(written, display=None, *, known_offset=True):
    try:
        stamp = datetime.fromisoformat(written) if len(written) > 10 else date.fromisoformat(written)
    except ValueError:
        return None
    result = {"precision": "day", "date_start": stamp.isoformat()[:10], "date_text": display or written}
    if isinstance(stamp, datetime):
        result["time"] = stamp.strftime("%H:%M")
        if known_offset and stamp.strftime("%z") == "+0000" and not written.endswith("-00:00"):
            result["timezone"] = "UTC"
    return result


def ko_days_without_year(wording):
    """((month, day), (month, day)) for "4월 1일부터 3일까지", or None."""
    match = _RANGE_KO_MD.fullmatch(wording)
    if not match:
        return None
    month = int(match["m1"])
    return (month, int(match["d1"])), (int(match["m2"] or month), int(match["d2"]))


def _strip_ordinal(token: str) -> str:
    match = _ORDINAL_STRIP.match(token)
    return match[1] if match else token


def _valid_day_range(y1: int, m1: int, d1: int, y2: int, m2: int, d2: int, wording: str) -> dict | None:
    try:
        start, end = date(y1, m1, d1), date(y2, m2, d2)
    except ValueError:
        return None
    if start >= end:
        return None
    return {
        "precision": "day",
        "date_start": start.isoformat(),
        "date_end": end.isoformat(),
        "range_meaning": "lasted",
        "date_text": wording,
    }


def _date_ranges(passage: str) -> list[tuple[int, int, dict | None]]:
    """Match shorthand same-month/same-year and symbol-separated YMD date ranges, strictly validating start < end."""
    rows: list[tuple[int, int, dict | None]] = []

    def add(start: int, end: int, value: dict | None):
        if not any(a < end and start < b for a, b, _ in rows):
            rows.append((start, end, value))

    for match in NUMERIC_YMD_RANGE.finditer(passage):
        add(match.start(), match.end(), _valid_day_range(
            int(match["y1"]), int(match["m1"]), int(match["d1"]),
            int(match["y2"]), int(match["m2"]), int(match["d2"]),
            match[0],
        ))
    for match in _RANGE_KO_YMD.finditer(passage):
        year, m1 = int(match["y"]), int(match["m1"])
        m2 = int(match["m2"]) if match["m2"] else m1
        add(match.start(), match.end(), _valid_day_range(
            year, m1, int(match["d1"]), year, m2, int(match["d2"]), match[0],
        ))
    for match in _RANGE_KO_MD.finditer(passage):  # the year comes from the day the message was written
        add(match.start(), match.end(), {"precision": "unknown", "date_text": match[0]})
    for match in _RANGE_CROSS_MON.finditer(passage):
        year = int(match["y"])
        if match["m1"]:
            m1, d1 = MONTH_NUMBERS[match["m1"].casefold()], int(_strip_ordinal(match["d1"]))
            m2, d2 = MONTH_NUMBERS[match["m2"].casefold()], int(_strip_ordinal(match["d2"]))
        else:
            m1, d1 = MONTH_NUMBERS[match["m3"].casefold()], int(_strip_ordinal(match["d3"]))
            m2, d2 = MONTH_NUMBERS[match["m4"].casefold()], int(_strip_ordinal(match["d4"]))
        add(match.start(), match.end(), _valid_day_range(year, m1, d1, year, m2, d2, match[0]))
    for pattern in (_RANGE_MON_DAYS, _RANGE_DAYS_MON):
        for match in pattern.finditer(passage):
            year = int(match["y"])
            month = MONTH_NUMBERS[match["m1"].casefold()]
            d1, d2 = int(_strip_ordinal(match["d1"])), int(_strip_ordinal(match["d2"]))
            add(match.start(), match.end(), _valid_day_range(year, month, d1, year, month, d2, match[0]))
    return rows


def written_date(written):
    if re.fullmatch(r"\d{4}[ \t]*([./-])[ \t]*\d{1,2}[ \t]*\1[ \t]*\d{1,2}\.?", written):
        try:
            value = date(*map(int, re.split(r"[./-]", written.rstrip("."))))
        except ValueError:
            return None
        return {"precision": "day", "date_start": value.isoformat(), "date_text": written}
    if written[0].isdigit() and len(written) >= 10 and written[4] == "-":
        return iso_date(written)
    cleaned = re.sub(r"^\s*the\s+", "", written, flags=re.I)
    cleaned = re.sub(r"\s+(?:day\s+)?of\s+", " ", cleaned, flags=re.I)
    tokens = re.split(r"[ -]+", cleaned.replace(".", "").replace(",", "").strip())
    if len(tokens) != 3:
        return None
    a, b, year = _strip_ordinal(tokens[0]), _strip_ordinal(tokens[1]), tokens[2]
    day, month = (a, b) if a.isdigit() else (b, a)
    if not day.isdigit() or not year.isdigit() or month.casefold() not in MONTH_NUMBERS:
        return None
    try:
        value = date(int(year), MONTH_NUMBERS[month.casefold()], int(day))
    except ValueError:
        return None
    return {"precision": "day", "date_start": value.isoformat(), "date_text": written}


def dates_in(passage):
    passage = mask_identifiers(passage)
    rows: list[tuple[int, int, dict | None]] = _date_ranges(passage)
    for match in DATES.finditer(passage):
        start, end = match.span()
        if not any(a < end and start < b for a, b, _ in rows):
            rows.append((start, end, written_date(match[0])))
    for start, end, value in timeline_language.calendar_periods(passage):
        if not any(a < end and start < b for a, b, _ in rows):
            rows.append((start, end, value))
    for mention in find_dates(passage):
        if any(a < mention.end and mention.start < b for a, b, _ in rows):
            continue
        value = {"precision": "unknown", "date_text": mention.written}
        if len(mention.readings) == 1 and mention.precision in ("day", "month"):
            value["precision"] = mention.precision
            value["date_start"] = mention.readings[0] + ("-01" if mention.precision == "month" else "")
        rows.append((mention.start, mention.end, value))
    for match in re.finditer(r"(?P<year>[1-9]\d{3})년\s*(?P<month>1[0-2]|0?[1-9])월(?!\s*\d{1,2}일)", passage):
        start, end = match.span()
        if not any(a < end and start < b for a, b, _ in rows):
            rows.append((
                start, end,
                {"precision": "month", "date_start": f"{int(match['year']):04d}-{int(match['month']):02d}-01",
                 "date_text": match[0]},
            ))
    for match in re.finditer(
        r"(?P<year>[1-9]\d{3})년(?=\s*(?:에|중|이전|이후|경|쯤|무렵|즈음|전후|부터|까지))", passage,
    ):
        start, end = match.span()
        if not any(a < end and start < b for a, b, _ in rows):
            year = match["year"]
            rows.append((start, end, {"precision": "year", "date_start": f"{year}-01-01", "date_text": match[0]}))
    bare_month = "|".join(MONTHS)
    for match in re.finditer(rf"\b(?:in|before|after|since|during) +(?P<month>{bare_month})\b", passage):
        start, end = match.span("month")
        if not any(a < end and start < b for a, b, _ in rows):
            rows.append((start, end, {"precision": "unknown", "date_text": match["month"]}))
    for match in re.finditer(r"\b(?:in|before|after|since|during) +(?P<year>[1-9][0-9]{3})\b(?![-/.][0-9])", passage):
        start, end = match.span("year")
        if not any(a < end and start < b for a, b, _ in rows):
            year = match["year"]
            rows.append((start, end, {"precision": "year", "date_start": f"{year}-01-01", "date_text": year}))
    return sorted((start, end, value) for start, end, value in rows if value)


def qualify(passage, position, value, end=None):
    result = _qualified_date(passage, position, value, end)
    # "Before late November" can include November itself. Do not sort it
    # before the entire month, or "after early November" after the entire month.
    if (result.get("date_qualifier") in ("before", "after") and value["precision"] == "month"
            and timeline_language.approximate_month(value["date_text"])):
        return {"precision": "unknown", "date_text": result["date_text"]}
    return result


def _qualified_date(passage, position, value, end):
    multi = MULTI_QUALIFIER.search(passage[:position])
    if multi:
        phrase = " ".join(multi[1].lower().split())
        value = {**value, "date_text": f"{phrase} {value['date_text']}"}
        mapped = _MULTI_QUALIFIER_MAP[phrase]
        if mapped and value["precision"] != "unknown" and not value.get("date_end"):
            value["date_qualifier"] = mapped
        return value
    qualifier = QUALIFIER.search(passage[:position])
    if qualifier:
        word = qualifier[1].lower()
        value = {**value, "date_text": f"{word} {value['date_text']}"}
        if value.get("date_end") and word in ("from", "between"):
            return {**value, "range_meaning": "between" if word == "between" else "lasted"}
        if word in ("before", "after", "about", "around"):
            if value["precision"] != "unknown" and not value.get("date_end"):
                value["date_qualifier"] = "about" if word == "around" else word
            return value
        return {"precision": "unknown", "date_text": value["date_text"]}
    if ko_prefix := KO_PREFIX_QUALIFIER.search(passage[:position]):
        prefix = ko_prefix[0].strip()
        value = {**value, "date_text": f"{prefix} {value['date_text']}"}
        if value["precision"] != "unknown" and not value.get("date_end"):
            value["date_qualifier"] = "about"
        return value
    if end is not None and (ko_suffix := KO_SUFFIX_QUALIFIER.match(passage[end:])):
        word = ko_suffix[1]
        value = {**value, "date_text": f"{value['date_text']} {word}"}
        mapped = _KO_SUFFIX_MAP.get(word)
        if mapped:
            if value["precision"] != "unknown" and not value.get("date_end"):
                value["date_qualifier"] = mapped
            return value
        return {"precision": "unknown", "date_text": value["date_text"]}
    return value


def _sentence_gaps(passage):
    gaps = []
    for match in SENTENCE_GAP.finditer(passage):
        if passage[match.start() - 1] == ".":
            prefix = passage[:match.start() - 1]
            token = re.search(r"([A-Za-z.]+)$", prefix)
            if _DOTTED_DAY.search(prefix):  # "2026. 9. 1. 접수하였습니다"
                continue
            if token and (token[1].casefold() in _ABBREVS or len(token[1]) == 1):
                continue
        gaps.append((match.start(), match.end()))
    return gaps


def split_sentences(passage):
    parts = []
    local_start = 0
    for local_end, next_start in [*_sentence_gaps(passage), (len(passage), len(passage))]:
        part = passage[local_start:local_end]
        if part:
            parts.append((local_start, local_end, part))
        local_start = next_start
    return parts


def clauses(text, *, limit=PASSAGE_LIMIT):
    offset = 0
    for raw in text.splitlines(keepends=True):
        passage = raw.strip()
        start = offset + len(raw) - len(raw.lstrip())
        offset += len(raw)
        for local_start, local_end, part in split_sentences(passage):
            if 0 < len(part) <= limit:
                yield start + local_start, start + local_end, part
