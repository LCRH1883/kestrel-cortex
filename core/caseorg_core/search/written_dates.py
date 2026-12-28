"""One date, however it is written: ``2026-03-14`` in the search box also finds "14 March 2026" and "2026년 3월 14일".

Only a search that is nothing but a date is read this way, and only when it means one day. ``03/04/2026`` can be
3 April or 4 March, so it is searched as typed, and such a form in a file is not offered for either day.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

from django.db.models import Q

from caseorg_core.ai.services.calendar_forms import full_dates, korean_forms, mask_identifiers
from caseorg_core.ai.services.english_dates import spellings

MONTHS = ("jan(?:uary)?", "feb(?:ruary)?", "mar(?:ch)?", "apr(?:il)?", "may", "june?", "july?", "aug(?:ust)?",
          "sept?(?:ember)?", "oct(?:ober)?", "nov(?:ember)?", "dec(?:ember)?")
_MONTH = "(?P<name>" + "|".join(MONTHS) + r")\.?"
_DAY = r"(?P<d>\d{1,2})(?:st|nd|rd|th)?"
_YEAR = r"(?:,?\s*(?P<y>\d{4}))?"
_READ = [re.compile(p, re.IGNORECASE) for p in (
    r"(?P<y>\d{4})\s*(?P<sep>[-./])\s*(?P<m>\d{1,2})\s*(?P=sep)\s*(?P<d>\d{1,2})\.?",
    r"(?:(?P<y>\d{4})\s*년\s*)?(?P<m>\d{1,2})\s*월\s*(?P<d>\d{1,2})\s*일",
    rf"{_DAY}\s*(?:(?:day\s+)?of\s+)?{_MONTH}{_YEAR}",
    rf"{_MONTH}\s*{_DAY}{_YEAR}",
    rf"{_DAY}-{_MONTH}-(?P<y>\d{{4}})",
    rf"{_MONTH}-{_DAY}-(?P<y>\d{{4}})",
)]
_NUMBERS = re.compile(r"(?P<a>\d{1,2})(?P<sep>[-./])(?P<b>\d{1,2})(?P=sep)(?P<y>\d{4})")
_DASH = "[-‐‑‒–—−]"
_SEPARATORS = (_DASH, r"\.", "/")
_END = r"(?![0-9A-Za-z_]|[.,][0-9])"


def _joined_number(match: re.Match) -> bool:
    """An adjacent identifier separator needs a complete date range to justify it."""
    if not match[0][0].isdigit() or not match[0][-1].isdigit() or any(c.isalpha() for c in match[0]):
        return False
    text, a, b = match.string, match.start(), match.end()
    return ((a > 1 and text[a - 1] in "-/." and text[a - 2].isalnum())
            or (b + 1 < len(text) and text[b] in "-/" and text[b + 1].isalnum()))


@dataclass(frozen=True)
class DatePattern:
    """Same span interface as a literal query, with the calendar reader checking ambiguous forms."""

    regex: re.Pattern
    day: tuple[int | None, int, int]

    def finditer(self, text):
        scan = mask_identifiers(text)
        checked = None
        for match in self.regex.finditer(scan):
            if match.lastgroup == "check" or _joined_number(match):
                if checked is None:
                    checked = {(a, b) for a, b, day, _ in full_dates(scan) if day == self.day}
                if match.span() not in checked:
                    continue
            yield match

    def search(self, text):
        return next(self.finditer(text), None)


@dataclass(frozen=True)
class WrittenDate:
    month: int
    day: int
    year: int | None = None

    @property
    def _forms(self) -> str:
        m, d, name = f"0?{self.month}", f"0?{self.day}", MONTHS[self.month - 1] + r"\.?"
        nth = rf"{d}(?:st|nd|rd|th)?"
        if self.year is None:
            forms = [rf"{nth}\s+(?:day\s+)?(?:of\s+)?{name}", rf"{name}\s+{nth}", rf"{m}\s*월\s*{d}\s*일"]
        else:
            y = f"{self.year:04d}"
            forms = [
                rf"{nth}\s+(?:day\s+)?(?:of\s+)?{name},?\s+{y}", rf"{name}\s+{nth},?\s+{y}",
                rf"{y}\s*년\s*{m}\s*월\s*{d}\s*일",
                rf"{nth}{_DASH}{name}{_DASH}{y}", rf"{name}{_DASH}{nth}{_DASH}{y}",
            ]
            forms += [rf"{y}\s*{sep}\s*{m}\s*{sep}\s*{d}" for sep in _SEPARATORS]
            if self.day > 12 or self.day == self.month:  # otherwise the numbers can mean two days
                forms += [rf"{a}{sep}{b}{sep}{y}" for sep in _SEPARATORS for a, b in ((d, m), (m, d))]
        return "|".join(forms)

    def _expression(self, *, database: bool) -> str:
        forms = rf"(?:{self._forms}){_END}"
        if self.year is not None:
            iso = f"{self.year:04d}-{self.month:02d}-{self.day:02d}"
            forms += rf"|{iso}(?=[Tt][0-9]{{2}}:[0-9]{{2}})"
            years, months, days = korean_forms(self.year, self.month, self.day)
            extra = iso.replace("-", "")
            if years:
                extra += rf"|(?:{'|'.join(years)})\s*년\s*(?:{'|'.join(months)})\s*월\s*(?:{'|'.join(days)})\s*일"
            _, english = spellings(self.year, self.month, self.day)
            if english:
                extra += "|" + english
            forms += f"|(?:{extra})" if database else f"|(?P<check>{extra})"
        return rf"(?<![0-9A-Za-z_])(?:{forms})"

    @property
    def pattern(self) -> DatePattern:
        """Verbatim text of a file, with its own offsets."""
        return DatePattern(re.compile(self._expression(database=False), re.I), (self.year, self.month, self.day))

    def where(self, field: str, *, normalized=True) -> Q:
        """Narrow candidates in the database. Verify labels and offsets against the original."""
        near = Q()
        if self.year is not None:
            near = Q(**{f"{field}__contains": f"{self.year:04d}"})
            for word in korean_forms(self.year, self.month, self.day)[0]:
                near |= Q(**{f"{field}__contains": word})
            ordinal, _ = spellings(self.year, self.month, self.day)
            if ordinal:
                near |= Q(**{f"{field}__icontains": ordinal})
        lookup = "regex" if normalized else "iregex"
        return near & Q(**{f"{field}__{lookup}": self._expression(database=True)})


def read(q: str) -> WrittenDate | None:
    """The day ``q`` means, or None when it is not a date, is no real day or can mean two days."""
    q = re.sub(_DASH, "-", " ".join(q.split()).strip(","))
    for start, end, (y, m, d), _ in full_dates(q):
        if start == 0 and end == len(q):
            return _real(y, m, d)
    if m := _NUMBERS.fullmatch(q):
        a, b, year = int(m["a"]), int(m["b"]), int(m["y"])
        if a != b and a <= 12 and b <= 12:
            return None
        return _real(year, min(a, b), max(a, b))
    for form in _READ:
        if m := form.fullmatch(q):
            named = m.groupdict()
            month = int(named["m"]) if named.get("m") else next(
                i for i, name in enumerate(MONTHS, 1) if re.fullmatch(name, named["name"], re.IGNORECASE))
            return _real(int(m["y"]) if m["y"] else None, month, int(m["d"]))
    return None


def _real(year: int | None, month: int, day: int) -> WrittenDate | None:
    try:
        date(2000 if year is None else year, month, day)
    except ValueError:
        return None
    return WrittenDate(month, day, year)
