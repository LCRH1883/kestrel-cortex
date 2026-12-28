"""What an English or Korean number counts, for ``number_wording``: the unit beside it, and units that can be converted."""

from __future__ import annotations

import re
from decimal import Decimal

Meaning = tuple[Decimal, str]  # a value and its unit; "" when the unit is not known
CLOCK, YEAR_NO, MONTH_NO, DAY_NO = "clock", "calendar year", "calendar month", "day of month"

HOURS = {"second": Decimal(1) / 3600, "minute": Decimal(1) / 60, "hour": Decimal(1), "day": Decimal(24), "week": Decimal(168),
         "month": Decimal("730.5"), "year": Decimal(8766)}
SIZES = {  # the same amount in another unit: (kind, how many of the smallest)
    "mg": ("weight", Decimal(1)), "g": ("weight", Decimal(1000)), "kg": ("weight", Decimal(10**6)), "t": ("weight", Decimal(10**9)),
    "mm": ("length", Decimal(1)), "cm": ("length", Decimal(10)), "m": ("length", Decimal(1000)), "km": ("length", Decimal(10**6)),
    "ml": ("volume", Decimal(1)), "l": ("volume", Decimal(1000)), "m2": ("area", Decimal(1)), "평": ("area", Decimal("3.3058"))}

_UNITS = {  # after the number; the longer form first where one begins with the other
    "en": (
        ("percent", r"%|per\s?cent\b|percent\b"), ("age", r"(?:years?|yrs?)(?:[\s-]olds?|\sof\sage)\b"),
        ("day", r"(?:(?:working|business|calendar|clear|full|consecutive)\s)?days?\b"), ("week", r"weeks?\b|wks?\b"),
        ("month", r"months?\b"), ("year", r"years?\b|yrs?\b"), ("hour", r"hours?\b|hrs?\b"),
        ("minute", r"min(?:ute)?s?\b"), ("second", r"sec(?:ond)?s?\b"),
        ("won", r"won\b|krw\b"), ("dollar", r"(?:us |canadian )?dollars?\b|usd\b|cad\b|bucks\b"), ("euro", r"euros?\b|eur\b"),
        ("yen", r"yen\b|jpy\b"), ("pound", r"pounds?\b|gbp\b"), ("times", r"times\b"), ("page", r"pages?\b"),
        ("floor", r"(?:storeys?|stories|floors?)\b")),
    "ko": (
        ("percent", r"%|퍼센트|프로(?![가-힣])"), ("age", r"세(?![가-힣]*[대기트])|살"), ("hour", r"시간"), ("month", r"개월|달(?!러)"),
        ("day", r"영업일|일(?=\s?(?:간|이내|내|안|동안|후|뒤|전|이상|이하|만에|치|째))"), ("week", r"주(?:일|간)?(?![가-힣])|주(?=간|일|의|에|를|이|동안|\s)"),
        ("day or date", r"일(?!시|부|정|반)"), ("minute", r"분(?!의|기|할|양|야|류|실|쟁)"), ("second", r"초(?!과|기|등)"),
        ("year", r"년(?!식|형|산|도)"), ("won", r"원(?!고|칙|인|본|심|래)"), ("dollar", r"(?:미국\s?|미\s?|캐나다\s?)?달러|불(?![가-힣])"),
        ("euro", r"유로"), ("yen", r"엔(?![가-힣])"), ("pound", r"파운드"), ("times", r"회(?!사|의|원)|차례|번(?!째|지|호|길|방)"),
        ("page", r"쪽|페이지|면(?![가-힣])"), ("floor", r"층"), ("article", r"조(?![사건정직치])"), ("paragraph", r"항(?!소|공|목)"),
        ("room", r"호(?!선)"), ("", r"명|개(?!월|발|정)|건|장(?!소|비)|대(?!지|리)|병|채|권|마리|가지|곳|군데|잔|쌍|칸|단위|정(?![가-힣])|알|통|상자|필지|주식|동(?!안|의)|배(?!상)|인(?!용|정)|사람|분")),
}
_SCALES = {"mg": "밀리그램", "kg": "킬로그램|킬로(?!미터)", "g": "그램", "ml": "밀리리터", "l": "리터", "mm": "밀리미터", "cm": "센티미터|센티",
           "km": "킬로미터", "m": "미터", "db": "데시벨", "mpa": "메가파스칼", "bar": "바(?![가-힣])", "t": "톤", "°c": "도씨|도(?![가-힣])",
           "kwh": "킬로와트시", "m2": "제곱미터|㎡", "평": "평"}
_ENGLISH_SCALES = {"kg": "kilograms?|kilos?", "g": "grams?", "mg": "milligrams?", "ml": "millilit(?:re|er)s?", "l": "lit(?:re|er)s?",
                   "mm": "millimet(?:re|er)s?", "cm": "centimet(?:re|er)s?", "km": "kilomet(?:re|er)s?", "m": "met(?:re|er)s?",
                   "db": "decibels?", "t": "ton(?:ne)?s?", "°c": "degrees(?: celsius)?", "m2": "square met(?:re|er)s?"}
_AFTER = {lang: [(name, re.compile(rf"[\s-]?(?:{form})", re.I)) for name, form in (
    *((unit, "|".join(filter(None, (rf"{unit}(?![a-z0-9])", _ENGLISH_SCALES.get(unit), names)))) for unit, names in _SCALES.items()),
    *forms)] for lang, forms in _UNITS.items()}
_BEFORE = tuple((name, re.compile(form + r"\s?$", re.I)) for name, form in (
    ("dollar", r"(?:\$|\busd|\bcad)"), ("won", r"(?:₩|\bkrw|\bwon)"), ("euro", r"(?:€|\beur)"), ("yen", r"(?:¥|\bjpy)"),
    ("pound", r"(?:£|\bgbp)"), ("article", r"\b(?:articles?|sections?|clauses?|rules?|s\.)"), ("paragraph", r"\bpara(?:graph)?s?\.?"),
    ("page", r"\b(?:pages?|pp?\.)"), ("floor", r"\b(?:floors?|levels?|basement)"), ("room", r"\b(?:rooms?|units?|suites?|apt\.?)"),
    ("age", r"\b(?:aged?(?:\sof)?:?)")))


def unit_of(text: str, start: int, end: int, korean: bool) -> str:
    after = re.sub(r"^(?:st|nd|rd|th)\b", "", text[end:end + 20])
    if not korean or re.match(r"\s?[A-Za-z%°]", after):
        for name, form in _BEFORE:
            if form.search(text[max(0, start - 12):start]):
                return name
    return next((name for name, form in _AFTER["ko" if korean else "en"] if form.match(after)), "")


def with_unit(value: Decimal, unit: str) -> tuple[Meaning, ...]:
    if unit == "day or date":
        return (value, DAY_NO), (value, "day")
    if unit == "year" and 10 <= value < 100 and value == int(value):
        return (value, unit), (value + 2000, YEAR_NO)
    return ((value, unit),)
