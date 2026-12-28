"""Amounts, identifiers, names and dates as they are written in a passage."""

import re
from datetime import date

from caseorg_core.extraction.pdf import normalize_for_search

from .link_ai_direction_checks import korean_amounts
from .link_combination_words import KO_PARTICLE, SURNAMES

_MONTHS = {name: number for number, names in enumerate((
    ("january", "jan"), ("february", "feb"), ("march", "mar"), ("april", "apr"), ("may",), ("june", "jun"),
    ("july", "jul"), ("august", "aug"), ("september", "sep", "sept"), ("october", "oct"), ("november", "nov"),
    ("december", "dec")), 1) for name in names}
_MONTH = "|".join(sorted(_MONTHS, key=len, reverse=True))
_DATE = re.compile(
    rf"(?P<iso>\d{{4}})-(?P<im>\d{{2}})-(?P<id>\d{{2}})"
    rf"|\b(?P<mon>{_MONTH})\.? (?P<md>\d{{1,2}})(?:st|nd|rd|th)?,? (?P<my>\d{{4}})"
    rf"|\b(?P<dd>\d{{1,2}})(?:st|nd|rd|th)? (?P<dm>{_MONTH})\.?,? (?P<dy>\d{{4}})"
    r"|(?:(?P<ky>\d{4})년 ?)(?P<km>\d{1,2})월 ?(?P<kd>\d{1,2})일"
    r"|(?P<sm>\d{1,2})월 ?(?P<sd>\d{1,2})일"
    r"|(?<![\d,.])(?P<od>\d{1,2})일(?=까지)")
NOT_NAMES = frozenset("고객님 임차인 임대인 담당자 신청인 주문서 이용자 사용자 구매자 판매자 책임자 배송지 연락처 전화번 계약서 영수증 안내문".split())
_BETWEEN = re.compile(r"^ ?(?:to|until|through|till|and|-|~|부터) ?$")
_MONEY = re.compile(r"(?<![\w.,-])[$€£₩]?(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d{2}))?(?![\d-])")
_PLATE = re.compile(r"(?:plates?|registration)(?: number| no\.?)?(?::| is| was)? ([a-z0-9]{2,4}[ -]?[a-z0-9]{2,4})\b|(?<!\d)(\d{2,3}[가-힣]\d{4})(?!\d)")
_LONG = re.compile(r"(?<![\w.,-])(?=[a-z0-9]*\d{4})[a-z0-9]{7,24}(?![\w-])")
_NAME = re.compile(r"\b([A-Z][a-z]+(?:[-'][A-Z][a-z]+)?) ([A-Z][a-z]+(?:[-'][A-Z][a-z]+)?)\b")
_REFERENCE = re.compile(r"(?<![\w-])[a-z][a-z0-9]{0,23}-\d{2,24}(?![a-z0-9-])")  # a Korean particle may follow
_CODE = re.compile(r"(?<![\w-])(?:[a-z]{1,3}\d{3,}|\d{2,}-\d{3,})(?![\d-])")
_LABELLED = re.compile(
    r"\b(?:no\.?|number|nr\.?|case|claim|ticket|invoice|policy|file|serial|ref(?:erence)?\.?|order|permit|licen[cs]e|account|tag|model|chassis|receipt|contract|parcel|tracking)"
    r"(?: (?:no\.?|number))?[:#]? ?#?((?=[a-z-]*\d)[a-z0-9][a-z0-9-]{1,24})(?![\w,]|\.\d)"
    r"|(?:번호|코드|제)(?:는|은|가|:)? ?((?=[a-z-]*\d)[a-z0-9][a-z0-9-]{1,24})|(?<![\d,.-])(\d{3,})번(?!째)")
_MIXED = re.compile(r"(?<![\w-])(?!\d+(?:st|nd|rd|th|am|pm|km|kg|cm|mm|m|g|l|ml|ft|h|hrs?|mins?|k|p|x|s)?(?![\w-]))(?=[a-z0-9-]*[a-z])(?=[a-z0-9-]*\d)[a-z0-9]{2,}(?:-[a-z0-9]+)*(?![\w-])")
_PLACE = re.compile(
    r"\b\d{1,5} [a-z]+ (?:[a-z]+ )?(?:street|st|road|rd|avenue|ave|court|close|lane|drive|way|place|crescent|terrace|square|row|gardens|boulevard|blvd)\b"
    r"|\b(?:flat|unit|suite|room|apartment|apt|lot|batch|press no\.|locker|bay) \d+[a-z]?\b"
    r"|[가-힣]+(?:(?<!으)로|길) ?\d{1,4}(?:-\d+)?(?![\d,]| ?[만억원개명월년일시%])|(?<!\d)\d+(?:호|번지)(?!기)")
_KO_NAME = re.compile(r"(?<![가-힣])([가-힣]{3})(?=$|[^가-힣]|(?:은|는|이|가|을|를|의|에게|한테|와|과|도|씨|님)(?![가-힣]))")


def _day(year, month, day):
    try:
        return date(int(year), int(month), int(day))
    except ValueError:
        return None


_SHARED_YEAR = re.compile(rf"\b({_MONTH})\.? (\d{{1,2}})(?=(?: ?- ?| to | and | until | through )(?:({_MONTH})\.? )?\d{{1,2}},? (\d{{4}}))")
_END_ONLY = re.compile(rf"\b({_MONTH})\.? (\d{{1,2}}, \d{{4}})((?: ?- ?| to | until | through ))(\d{{1,2}}),? (\d{{4}})")
_NO_YEAR = re.compile(rf"\b(?P<m>{_MONTH})\.? (?P<d>\d{{1,2}})(?:st|nd|rd|th)?(?!,? ?\d)|(?<!년 )(?<!\d)(?P<km>\d{{1,2}})월 ?(?P<kd>\d{{1,2}})일")


_DAY_ONLY = re.compile(r"(?:\bon |\bby |\bfrom |\bto |\buntil )?\bthe (\d{1,2})(?:st|nd|rd|th)\b|(?<![\d월,.-])(?<!월 )(?<!\d)(\d{1,2})일(?=까지|에|날|부터|자로| ?저녁| ?아침| ?오)")


def _with_year(text: str, near: date) -> str:
    """Give a day written without a year, or without a month, the one that puts it nearest to the day of the message."""
    def write(m):
        month, day = _MONTHS[m["m"]] if m["m"] else m["km"], m["d"] or m["kd"]
        found = [value for year in (near.year - 1, near.year, near.year + 1) if (value := _day(year, month, day))]
        return min(found, key=lambda value: abs(value - near)).isoformat() if found else m[0]
    def write_day(m):
        months = [(near.year + (near.month - 1 + step) // 12, (near.month - 1 + step) % 12 + 1) for step in (-1, 0, 1)]
        found = [value for year, month in months if (value := _day(year, month, m[1] or m[2]))]
        return " " + min(found, key=lambda value: abs(value - near)).isoformat() if found else m[0]
    return _DAY_ONLY.sub(write_day, _NO_YEAR.sub(write, text))


def dates(text: str, near: date | None = None) -> list[tuple[date, date]]:
    """Every written day as (start, end). A written range is one entry. A missing year is left out, or taken from ``near``."""
    text = _SHARED_YEAR.sub(r"\1 \2, \4", normalize_for_search(text))
    text = _END_ONLY.sub(r"\1 \2\3\1 \4, \5", text)
    if near is not None:
        text = _with_year(text, near)
    found = []
    for m in _DATE.finditer(text):
        last = found[-1][1] if found else None
        if m["iso"]:
            value = _day(m["iso"], m["im"], m["id"])
        elif m["mon"]:
            value = _day(m["my"], _MONTHS[m["mon"]], m["md"])
        elif m["dm"]:
            value = _day(m["dy"], _MONTHS[m["dm"]], m["dd"])
        elif m["ky"]:
            value = _day(m["ky"], m["km"], m["kd"])
        elif last is None:
            continue
        elif m["sm"]:
            value = _day(last.year, m["sm"], m["sd"])
        else:
            value = _day(last.year, last.month, m["od"])
        if value is None:
            continue
        if found and _BETWEEN.match(text[found[-1][2]:m.start()]) and found[-1][0] <= value:
            found[-1] = (found[-1][0], value, m.end())
        else:
            found.append((value, value, m.end()))
    return [(start, end) for start, end, _ in found]


def without_dates(text: str) -> str:
    return _DATE.sub(" ", normalize_for_search(text))


def amounts(text: str) -> frozenset[int]:
    """Whole amounts of 100 or more, with Korean units worked out. Cents other than .00 are kept out."""
    text = without_dates(text)
    text = _MIXED.sub(" ", _LABELLED.sub(" ", _PLACE.sub(" ", _CODE.sub(" ", _REFERENCE.sub(" ", text)))))
    values = set()
    for start, end, worth in reversed(korean_amounts(text)):
        values.update(int(value) for value in worth if value == int(value))
        text = f"{text[:start]} {text[end:]}"
    for m in _MONEY.finditer(text):
        if m[2] in (None, "00"):
            values.add(int(m[1].replace(",", "")))
    return frozenset(v for v in values if v >= 100)


def says_amount(value: int, text: str) -> bool:
    found = amounts(text)
    if value in found:
        return True
    # "마지막 가격 300이요" for 300만 원: only beside a price word, and only when no unit is written.
    return bool(value % 10_000 == 0 and value // 10_000 in found and re.search(r"가격|금액|얼마", text)
                and not re.search(rf"{value // 10_000:,}\s*원|{value // 10_000}\s*원", text))


def identifiers(text: str) -> frozenset[str]:
    """Numbers that name one thing: references, plates, serials. Never an amount or a date."""
    plain = without_dates(text)
    found = {m[0].upper() for m in _REFERENCE.finditer(plain)}
    found.update((m[1] or m[2]).upper().replace(" ", "").replace("-", "") for m in _PLATE.finditer(plain)
                 if re.search(r"\d", m[0]))
    found.update(m[0].upper() for pattern in (_LONG, _CODE, _MIXED, _PLACE) for m in pattern.finditer(plain))
    found.update((m[1] or m[2] or m[3]).upper() for m in _LABELLED.finditer(_PLACE.sub(" ", plain)))
    return frozenset(found)


def references(text: str) -> frozenset[str]:
    """Identifiers without places, for telling two different orders or lots apart."""
    return frozenset(ref for ref in identifiers(text) if re.search(r"\d", ref) and not _PLACE.search(ref.casefold()))


def people(text: str) -> frozenset[str]:
    """Full names written in the text. English needs two capitalised words, Korean a surname and three syllables."""
    found = {m[0] for m in _NAME.finditer(text) if not {m[1].lower(), m[2].lower()} & set(_MONTHS)}
    found.update(m[1] for m in _KO_NAME.finditer(text) if m[1][0] in SURNAMES)
    return frozenset(found)


def given_name(name: str) -> str:
    if re.fullmatch(r"[가-힣]{3}", name):
        return name[1:]
    return name.split()[0].casefold() if name.split() else ""


def mentions(name: str, text: str) -> bool:
    """The full name, or the given name as a separate word."""
    lowered, short = normalize_for_search(text), given_name(name)
    if normalize_for_search(name) in lowered:
        return True
    if re.search("[가-힣]", short):
        return bool(re.search(rf"(?<![가-힣]){re.escape(short)}(?: ?(?:씨|님)|[이아야은는가의]?(?![가-힣]))", lowered))
    return len(short) >= 3 and bool(re.search(rf"(?<!\w){re.escape(short)}(?!\w)", lowered))


def bare(token: str) -> str:
    """A Korean word without one trailing particle."""
    stem = KO_PARTICLE.sub("", token)
    return stem if len(stem) >= 2 else token
