"""Complete dates with a spelled-out day in declarations and letters."""

import re
from collections.abc import Iterator
from functools import lru_cache

from .english_numbers import ONES, ORDINALS, TENS

MONTHS = {name: i for i, names in enumerate((
    (), ("january", "jan"), ("february", "feb"), ("march", "mar"), ("april", "apr"), ("may",), ("june", "jun"),
    ("july", "jul"), ("august", "aug"), ("september", "sep", "sept"), ("october", "oct"), ("november", "nov"),
    ("december", "dec"),
)) for name in names}

# An ordinal, month and full year must all be present. Keep a finite set of
# conventional names instead of guessing a value for an arbitrary string of numbers.
_DAYS = ORDINALS | {"twenty " + w: 20 + n for w, n in ORDINALS.items() if n < 10} | {
    "thirtieth": 30, "thirty first": 31,
}
_SMALL = ONES | TENS | {t + " " + u: n + v for t, n in TENS.items() for u, v in ONES.items() if 0 < v < 10}


def _years():
    for name, century, base in (("nineteen hundred", "nineteen", 1900), ("two thousand", "twenty", 2000)):
        yield name, base
        for word, value in _SMALL.items():
            if value:
                yield f"{name} {word}", base + value
                yield f"{name} and {word}", base + value
            if value >= 10:
                yield f"{century} {word}", base + value


_YEARS = dict(_years())
_BETWEEN = r"[ \t\u00a0]"
_SEP = r"[ \t\u00a0‐‑‒–—−-]"
_NUMBER = "|".join((*ONES, *TENS, "hundred", "thousand", "million", "billion"))
_AFTER = rf"(?![\w-]|{_SEP}+(?:and{_BETWEEN}+)?(?:{_NUMBER}|dollars?|pounds?|euros?|won|원)\b)"
_POSSIBLE_DAY = re.compile(r"(?:first|second|third|th)\b", re.I)
_BEFORE_NUMBER = re.compile(rf"\b(?:{_NUMBER}){_SEP}+$", re.I)


def _forms(day: str, month: str, year: str) -> tuple[str, str]:
    """Same word order and punctuation for detection and day-specific lookup."""
    space = _BETWEEN + "+"
    tail = rf",?{space}{year}"
    return (rf"{day}{space}(?:day{space})?of{space}{month}{tail}",
            rf"{month}{space}(?:the{space})?{day}{tail}")


def _one_of(terms):
    return "(?:" + "|".join(sorted(terms, key=len, reverse=True)).replace(" ", _SEP + "+") + ")"


# Keep year matching small. Look up the complete spelling to reject fragments.
_LAST_TWO = _one_of(w for w, value in _SMALL.items() if value)
_YEAR = (rf"(?:(?:nineteen{_BETWEEN}+hundred|two{_BETWEEN}+thousand)"
         rf"(?:{_BETWEEN}+(?:and{_BETWEEN}+)?{_LAST_TWO})?|"
         rf"(?:nineteen|twenty){_BETWEEN}+{_LAST_TWO}|(?:19|20)\d\d)")
_PATTERNS = tuple(re.compile(rf"(?<![\w‐‑–—-]){form}{_AFTER}", re.I) for form in _forms(
    f"(?P<d>{_one_of(_DAYS)})", rf"(?P<m>{_one_of(MONTHS)})\.?", f"(?P<y>{_YEAR})",
))


def _plain(word: str) -> str:
    return re.sub(_SEP + "+", " ", word.casefold())


def spelled_dates(text: str) -> Iterator[tuple[int, int, tuple[int, int, int], bool]]:
    if not _POSSIBLE_DAY.search(text):
        return
    for pattern in _PATTERNS:
        for m in pattern.finditer(text):
            if _BEFORE_NUMBER.search(text[max(0, m.start() - 24):m.start()]):
                continue
            year = int(m["y"]) if m["y"].isdigit() else _YEARS.get(_plain(m["y"]))
            if year is not None:
                yield *m.span(), (year, MONTHS[m["m"].casefold()], _DAYS[_plain(m["d"])]), False


@lru_cache(maxsize=256)
def spellings(year: int, month: int, day: int) -> tuple[str, str]:
    """A required word and a narrow regex. Confirm matches against the original text."""
    if not 1900 <= year <= 2099:
        return "", ""
    ordinal = next(name for name, n in _DAYS.items() if n == day)
    months = _one_of(name for name, n in MONTHS.items() if n == month)
    years = _one_of([str(year), *(name for name, n in _YEARS.items() if n == year)])
    choices = _forms(_one_of([ordinal]), months + r"\.?", years)
    return ordinal.split()[-1], "(?:" + "|".join(choices) + ")"
