"""Dictionary-only mention candidates in one source text: recorded names and bounded date wording.

Pure functions with no database, model or network. The caller passes text it has already read through the scope
and policy layer (``SourceBlock.text``) and the current proceeding's approved names
(``case_people.approved_name_terms``). Nothing here writes a record, merges people, changes a case role or picks
one of two people who share a recorded name: every result is a candidate for human review.

- Offsets are Python code-point offsets into the exact text given, and ``text[start:end] == written`` always.
  Text that is not in NFC is refused rather than matched against a normalized copy, because offsets into a
  normalized copy would not point at the source.
- Names are only those recorded for the proceeding, compared as in ``cases.name_forms``. A name recorded for two
  people yields one mention with both candidates. A rejected (party, name) pair is left out of the candidates.
- Dates keep their wording and every calendar reading the wording allows. ``03/04/2025`` has two readings,
  ``4 March`` has a month and day but no year, and a two-digit year keeps both centuries. Nothing is inferred
  from context.
"""

from __future__ import annotations

import re
import unicodedata
from calendar import monthrange
from collections.abc import Iterable
from dataclasses import dataclass

from caseorg_core.cases.name_forms import compared, long_enough, term_pattern

from .calendar_forms import full_dates, mask_identifiers
from .english_dates import MONTHS

ENGINE = "dictionary-v1"
MAX_TEXT = 200_000  # code points per call; callers pass one block or message at a time
# English month names count only as written in title or upper case, so "you may 4" is not a date.
_MONTH = "|".join(form for name in sorted(MONTHS, key=len, reverse=True) for form in (name.title(), name.upper()))
_NO_DIGIT_BEFORE, _NO_DIGIT_AFTER = r"(?<![\d.,/-])", r"(?![\d/-]|[.,]\d)"
_NO_WORD_BEFORE = r"(?<![\w.,/-])"
_SPACE = r"[ \t\u00a0]*"  # spaces around separators, not a jump to a different row
_YMD_END = rf"{_NO_DIGIT_AFTER}(?!(?!T\d\d:)[A-Za-z_])"
DATE_PATTERNS = (  # (pattern, order); earlier patterns win where two overlap
    (rf"{_NO_DIGIT_BEFORE}(?P<y>\d{{4}})\s*년\s*(?P<m>\d{{1,2}})\s*월\s*(?P<d>\d{{1,2}})\s*일", "ymd"),
    (rf"{_NO_DIGIT_BEFORE}(?P<y>\d{{4}})\s*년\s*(?P<m>\d{{1,2}})\s*월(?!\s*\d)", "ym"),
    (rf"{_NO_DIGIT_BEFORE}(?P<m>\d{{1,2}})\s*월\s*(?P<d>\d{{1,2}})\s*일", "md"),
    (rf"{_NO_WORD_BEFORE}(?P<y>\d{{4}}){_SPACE}(?P<sep>[-/]){_SPACE}(?P<m>\d{{1,2}})"
     rf"{_SPACE}(?P=sep){_SPACE}(?P<d>\d{{1,2}}){_YMD_END}", "ymd"),
    (rf"{_NO_WORD_BEFORE}(?P<y>\d{{4}}){_SPACE}\.{_SPACE}(?P<m>\d{{1,2}})"
     rf"{_SPACE}\.{_SPACE}(?P<d>\d{{1,2}})\.?{_YMD_END}", "ymd"),
    (rf"{_NO_WORD_BEFORE}(?P<a>\d{{1,2}})(?P<sep>[/.-])(?P<b>\d{{1,2}})(?P=sep)(?P<y>\d{{4}}|\d{{2}}){_NO_DIGIT_AFTER}",
     "numeric"),
    (rf"{_NO_WORD_BEFORE}(?P<d>\d{{1,2}})-(?P<mn>{_MONTH})-(?P<y>\d{{4}}){_YMD_END}", "d_mon"),
    (rf"{_NO_WORD_BEFORE}(?P<mn>{_MONTH})-(?P<d>\d{{1,2}})-(?P<y>\d{{4}}){_YMD_END}", "mon_d"),
    (rf"{_NO_WORD_BEFORE}(?P<d>\d{{1,2}})(?:st|nd|rd|th)?\s+(?:(?:day\s+)?of\s+)?(?P<mn>{_MONTH})"
     rf"(?:\.?,?\s+(?P<y>\d{{4}}))?(?![\w])", "d_mon"),
    (rf"(?<![\w])(?P<mn>{_MONTH})\.?\s+(?P<d>\d{{1,2}})(?:st|nd|rd|th)?(?:,?\s+(?P<y>\d{{4}}))?(?![\w])", "mon_d"),
    (rf"(?<![\w])(?P<mn>{_MONTH})\.?\s+(?P<y>\d{{4}})(?![\w])", "mon_y"),
)
_DATES = tuple((re.compile(p), order) for p, order in DATE_PATTERNS)


@dataclass(frozen=True)
class NameTerm:
    """A name the proceeding has approved for one person, as recorded."""

    party_id: int
    value: str


@dataclass(frozen=True)
class Mention:
    kind: str  # "name" or "date"
    start: int
    end: int
    written: str
    term: str = ""  # names: the compared form that matched
    candidates: tuple[int, ...] = ()  # names: party ids; more than one means undecided
    readings: tuple[str, ...] = ()  # dates: YYYY-MM-DD, YYYY-MM or --MM-DD
    precision: str = ""  # dates: "day", "month" or "day without year"

    @property
    def ambiguous(self) -> bool:
        return len(self.candidates) > 1 or len(self.readings) > 1


@dataclass(frozen=True)
class Scan:
    engine: str
    mentions: tuple[Mention, ...]
    refused: str = ""  # a reason code when the text was not matched at all


def name_index(terms: Iterable[NameTerm], rejected: Iterable[tuple[int, str]] = (),
               rejected_terms: Iterable[tuple[int, str]] = ()) -> dict[str, tuple[int, ...]]:
    """Compared name -> the people it was recorded for, without rejected pairs.

    ``rejected`` holds (party id, name as recorded) and is compared here. ``rejected_terms`` holds (party id, name as
    matched), as stored by ``cases.name_rejections``, and is used as given: ``compared`` takes off one title or
    honorific per call, so comparing a stored form again could rule out a different name.
    """
    refused = {(party_id, compared(value)) for party_id, value in rejected} | set(rejected_terms)
    out: dict[str, set[int]] = {}
    for t in terms:
        term = compared(t.value)
        if term and long_enough(term) and (t.party_id, term) not in refused:
            out.setdefault(term, set()).add(t.party_id)
    return {term: tuple(sorted(ids)) for term, ids in out.items()}


def find_names(text: str, index: dict[str, tuple[int, ...]]) -> list[Mention]:
    pattern = term_pattern(index)
    if pattern is None:
        return []
    out = []
    for m in pattern.finditer(text):
        written = m.group(0)
        term = " ".join(written.casefold().split())
        if ids := index.get(term):  # a match whose case-folding differs from the recorded form is left out
            out.append(Mention("name", m.start(), m.end(), written, term=term, candidates=ids))
    return out


def _valid(year: int, month: int, day: int) -> bool:
    return 1 <= year <= 9999 and 1 <= month <= 12 and 1 <= day <= monthrange(year, month)[1]


def year_options(raw: str) -> tuple[int, ...]:
    """Keep both centuries when only the last two digits were written."""
    return (int(raw),) if len(raw) == 4 else (1900 + int(raw), 2000 + int(raw))


def _readings(m: re.Match, order: str) -> tuple[tuple[str, ...], str]:
    g = m.groupdict()
    month = MONTHS[g["mn"].casefold()] if g.get("mn") else None
    if order == "ym" or order == "mon_y":
        month = month or int(g["m"])
        year = int(g["y"])
        return ((f"{year:04d}-{month:02d}",) if _valid(year, month, 1) else ()), "month"
    if order == "numeric":
        a, b = int(g["a"]), int(g["b"])
        found = {(y, mo, d) for y in year_options(g["y"]) for mo, d in ((a, b), (b, a)) if _valid(y, mo, d)}
        return tuple(sorted(f"{y:04d}-{mo:02d}-{d:02d}" for y, mo, d in found)), "day"
    month, day = month or int(g["m"]), int(g["d"])
    if not g.get("y"):
        return ((f"--{month:02d}-{day:02d}",) if _valid(2000, month, day) else ()), "day without year"
    year = int(g["y"])
    return ((f"{year:04d}-{month:02d}-{day:02d}",) if _valid(year, month, day) else ()), "day"


def find_dates(text: str) -> list[Mention]:
    text = mask_identifiers(text)
    # Mark occupied code points once instead of comparing each timestamp with every
    # earlier timestamp. An impossible full date must not reappear as a partial date.
    taken = bytearray(len(text))
    out = []
    for start, end, (y, m, d), _ in full_dates(text):
        taken[start:end] = b"\x01" * (end - start)
        if _valid(y, m, d):
            out.append(Mention("date", start, end, text[start:end], readings=(f"{y:04d}-{m:02d}-{d:02d}",), precision="day"))
    for pattern, order in _DATES:
        for m in pattern.finditer(text):
            if taken.find(b"\x01", m.start(), m.end()) >= 0:
                continue
            taken[m.start():m.end()] = b"\x01" * (m.end() - m.start())
            readings, precision = _readings(m, order)
            if readings:
                out.append(Mention("date", m.start(), m.end(), m.group(0), readings=readings, precision=precision))
    return sorted(out, key=lambda mention: mention.start)


def scan(text: str, index: dict[str, tuple[int, ...]]) -> Scan:
    """Name and date candidates in one text, in source order. Never raises on ordinary text."""
    if len(text) > MAX_TEXT:
        return Scan(ENGINE, (), refused="too_long")
    if not unicodedata.is_normalized("NFC", text):
        return Scan(ENGINE, (), refused="not_nfc")
    found = find_names(text, index) + find_dates(text)
    return Scan(ENGINE, tuple(sorted(found, key=lambda x: (x.start, x.end, x.kind))))
