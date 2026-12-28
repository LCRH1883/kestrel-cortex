"""Read one date, amount, currency or debit/credit word exactly as a statement writes it.

Each reader accepts only spellings with a single meaning and returns "" for the rest, so an unclear value is left for a
person. Deliberately refused: two-digit years, a day and month without a chosen order, and decimal commas (a file that
writes "1.234,56" also writes "1.234", which would be read a thousand times too small).
"""

import re
from datetime import date
from decimal import Decimal

_MARKS = {"CA$": "CAD", "C$": "CAD", "US$": "USD", "AU$": "AUD", "A$": "AUD", "NZ$": "NZD", "HK$": "HKD", "S$": "SGD",
          "£": "GBP", "€": "EUR", "₩": "KRW", "￦": "KRW", "원": "KRW", "$": "", "¥": ""}
_CODES = ("CAD", "USD", "KRW", "GBP", "EUR", "JPY", "AUD", "NZD", "HKD", "SGD", "CHF", "CNY")
_MARK = "|".join(re.escape(m) for m in sorted((*_MARKS, *_CODES), key=len, reverse=True))
_NUMBER = r"(?:[0-9]+|[0-9]{1,3}(?:,[0-9]{3})+)(?:\.[0-9]{1,4})?"
_MONEY = re.compile(
    rf"(?P<open>\()?\s?(?P<lead>[-+−])?\s?(?P<before>{_MARK})?\s?(?P<inner>[-+−])?(?P<number>{_NUMBER})\s?"
    rf"(?P<after>{_MARK})?(?P<tail>[-−])?(?P<close>\))?(?:\s?(?P<word>CR|DR))?", re.IGNORECASE)
_WORDS = {"debit": ("debit", "dr", "d", "withdrawal", "out", "출금"),
          "credit": ("credit", "cr", "c", "deposit", "in", "입금")}
_HEADING_UNIT = re.compile(rf"(?:\(\s*({_MARK})\s*\)|(?<![A-Za-z])((?:{'|'.join(_CODES)}))\s?\$?)\s*$", re.IGNORECASE)

_MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")
_FULL_MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
                "november", "december")
_TIME = re.compile(r"(?:\s+|T)[0-9]{1,2}:[0-9]{2}(?::[0-9]{2}(?:\.[0-9]+)?)?$")
_PARTS = re.compile(r"([0-9]{1,4})([/.-])([0-9]{1,2})\2([0-9]{1,4})")


def _money(value):
    """(match, negative) for a value with one clear reading, else (None, False)."""
    raw = value.strip()
    match = _MONEY.fullmatch(raw) if len(raw) <= 40 else None
    if not match or bool(match["open"]) != bool(match["close"]) or (match["before"] and match["after"]):
        return None, False
    signs = [match["lead"], match["inner"], match["tail"], match["open"]]
    if sum(map(bool, signs)) > 1:
        return None, False
    return match, any(s and s != "+" for s in signs)


def parse_money(value, *, signed=False):
    match, negative = _money(value)
    if not match:
        return ""
    number = Decimal(match["number"].replace(",", ""))
    if number >= 10**16:
        return ""
    return str(-number if signed and negative else number)


def is_negative(value):
    return _money(value)[1]


def money_word(value):
    """"debit" or "credit" when the amount itself ends in DR or CR."""
    match, _ = _money(value)
    return {"DR": "debit", "CR": "credit"}.get((match["word"] or "").upper(), "") if match else ""


def money_currency(value):
    match, _ = _money(value)
    return _currency(match["before"] or match["after"] or "") if match else ""


def _currency(mark):
    mark = mark.upper()
    return mark if mark in _CODES else _MARKS.get(mark, "")


def heading_currency(heading):
    """The currency a column heading states: "출금(원)", "Amount (GBP)", "CAD$"."""
    match = _HEADING_UNIT.search(heading.strip())
    return _currency(match[1] or match[2]) if match else ""


def heading_name(heading):
    """The heading without its unit, spacing and underscores, for looking up its kind."""
    text = " ".join(heading.replace("_", " ").casefold().split())
    return re.sub(rf"\s?\((?:{_MARK})\)$", "", text, flags=re.IGNORECASE)


def direction_word(value):
    word = value.strip().casefold()
    return next((side for side, words in _WORDS.items() if word in words), "")


def _iso(year, month, day):
    try:
        return date(int(year), int(month), int(day)).isoformat()
    except ValueError:
        return ""


def _month(name):
    name = name.rstrip(".").lower()
    if name in _FULL_MONTHS:
        return _FULL_MONTHS.index(name) + 1
    name = "sep" if name == "sept" else name
    return _MONTHS.index(name) + 1 if name in _MONTHS else 0


def parse_date(value, order):
    text = _TIME.sub("", value.strip())
    if re.fullmatch(r"(?:19|20)[0-9]{6}", text):
        return _iso(text[:4], text[4:6], text[6:])
    if korean := re.fullmatch(r"([0-9]{4})년\s?([0-9]{1,2})월\s?([0-9]{1,2})일", text):
        return _iso(*korean.groups())
    if named := re.fullmatch(r"([0-9]{1,2})[ -]([A-Za-z]{3,9}\.?)[ -]([0-9]{4})", text):
        return _iso(named[3], _month(named[2]), named[1])
    if named := re.fullmatch(r"([A-Za-z]{3,9}\.?) ([0-9]{1,2}),? ([0-9]{4})", text):
        return _iso(named[3], _month(named[1]), named[2])
    match = _PARTS.fullmatch(text)
    if not match:
        return ""
    parts = [match[1], match[3], match[4]]
    if len(parts[0]) == 4:
        order = "ymd"  # A year written first is always followed by the month.
    if order == "iso":
        return ""
    values = dict(zip(order, parts))
    return _iso(values["y"], values["m"], values["d"]) if len(values["y"]) == 4 else ""


def date_problem(value):
    """Why a date was not understood, without repeating it."""
    text = _TIME.sub("", value.strip())
    if not text:
        return "missing"
    match = _PARTS.fullmatch(text)
    if match and len(match[4]) == 4 and (parse_date(text, "dmy") or parse_date(text, "mdy")):
        return "day_month_unclear"
    if (match and len(match[1]) <= 2 and len(match[4]) == 2) or re.fullmatch(r"[0-9]{1,2}[ -][A-Za-z]{3}[ -][0-9]{2}", text):
        return "two_digit_year"
    return "not_a_date"


def amount_problem(value):
    text = value.strip()
    if not text:
        return "missing"
    if re.search(r"[0-9],[0-9]{1,2}(?![0-9])", text):
        return "decimal_comma"
    return "not_a_number"
