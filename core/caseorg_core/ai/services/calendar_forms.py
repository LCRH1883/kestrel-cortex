"""Exact full dates shared by mention discovery, the timeline and the check of a proposed day."""

import re
from collections.abc import Iterator

from .english_dates import spelled_dates

# Keep a labelled date separate from a file number, account, amount or bare eight-digit string.
_EIGHT = r"(?:8|여덟)[ \t]*자리"
_DATE_FIELD = (
    r"(?<![가-힣])(?:[가-힣]{0,10}(?:일자|날짜)|생년월일|"
    r"(?:가입|신고|접수|지급|발행|제출|납부|발급|거래|계약|등록|작성|결제|신청|퇴사|입사)일)"
)
_ORDER = r"(?:yyyymmdd|year[ \t]*,[ \t]*month[ \t]*,[ \t]*day|연[ \t]*,[ \t]*월[ \t]*,[ \t]*일)"
# Keep the optional delimiters together with their padding. Otherwise a blank
# fixed-width field can divide the same spaces between three repetitions.
_COMPACT = re.compile(
    rf"(?<![A-Za-z0-9_])(?:yyyymmdd|연월일[ \t]*{_EIGHT}|"
    rf"{_DATE_FIELD}(?:[ \t]*[(\[])?[ \t]*{_EIGHT}(?:[ \t]*(?:숫자|값))?(?:는|은|가|이)?)"
    r"(?:[ \t]*[)\]])?(?:[ \t]*[:：=])?[ \t]*"
    r"(?:(?:칸|항목|입력란|필드|란)(?:에(?:는)?|의)?[ \t]+)?"
    r"(?P<ymd>(?:19|20)\d{6})(?:(?=(?:이|가|을|를|은|는|에|로|으로|까지|부터|이다|입니다|이었다|였다)(?!\w))"
    r"|(?![\w/-]|[.,]\d))",
    re.I,
)
_FORMAT_AFTER = re.compile(
    r"(?<![\w#./-])(?P<ymd>(?:19|20)\d{6})"
    rf"(?:[ \t]+in[ \t]+(?:the[ \t]+)?{_ORDER}\b|[ \t]*\([ \t]*{_ORDER}[ \t]*\))",
    re.I,
)
_DOCUMENT_NUMBER = re.compile(
    r"제[ \t]*[1-9]\d{3}[ \t]*([./-])[ \t]*\d{1,2}[ \t]*\1[ \t]*\d{1,2}[ \t]*호"
)


def mask_identifiers(text: str) -> str:
    """Keep Korean document numbers out of date patterns without moving source offsets."""
    return _DOCUMENT_NUMBER.sub(lambda m: "X" * len(m[0]), text) if "제" in text else text


NUMERIC_YMD_RANGE = re.compile(
    r"(?<![\w/.-])(?P<y1>[1-9]\d{3})[ \t]*(?P<sep>[./-])[ \t]*(?P<m1>\d{1,2})[ \t]*(?P=sep)[ \t]*(?P<d1>\d{1,2})\.?"
    r"[ \t]*(?:~|–|—|-)[ \t]*"
    r"(?P<y2>[1-9]\d{3})[ \t]*(?P=sep)[ \t]*(?P<m2>\d{1,2})[ \t]*(?P=sep)[ \t]*(?P<d2>\d{1,2})\.?"
    r"(?:(?=까지)|(?![\w/:+\-]|\.\d))",
)

# Only accept complete conventional spellings. A free-form number reader can turn a
# repeated or misplaced syllable into a different, perfectly valid date.
_DIGIT = " 일 이 삼 사 오 육 칠 팔 구".split(" ")


def _under_hundred(value: int) -> str:
    tens, units = divmod(value, 10)
    return (_DIGIT[tens] if tens > 1 else "") + ("십" if tens else "") + _DIGIT[units]


_YEARS = {prefix + _under_hundred(y): base + y
          for prefix, base in (("천구백", 1900), ("일천구백", 1900), ("이천", 2000)) for y in range(100)}
_MONTHS = {_under_hundred(i): i for i in range(1, 13)} | {"유": 6, "시": 10}
_DAYS = {_under_hundred(i): i for i in range(1, 32)}
_KOREAN = re.compile(
    r"(?<![\w])(?P<y>[일이삼사오육칠팔구십백천]{2,7})[ \t]*년[ \t]*"
    r"(?P<m>[일이삼사오육칠팔구십유시]{1,2})[ \t]*월[ \t]*"
    r"(?P<d>[일이삼사오육칠팔구십]{1,3})[ \t]*일(?![일이삼사오육칠팔구십]*일|간|째|동안)"
)


def korean_forms(year: int, month: int, day: int) -> tuple[tuple[str, ...], ...]:
    """Possible words for one complete date, for looking up a day in stored search text."""
    return tuple(tuple(word for word, n in table.items() if n == value)
                 for table, value in ((_YEARS, year), (_MONTHS, month), (_DAYS, day)))


def full_dates(text: str) -> Iterator[tuple[int, int, tuple[int, int, int], bool]]:
    """Yield exact offsets, (year, month, day) and whether written in figures. Callers validate the day."""
    yield from spelled_dates(text)
    seen = set()
    for label in (_COMPACT, _FORMAT_AFTER):
        for match in label.finditer(text):
            span = match.span("ymd")
            if span not in seen:
                seen.add(span)
                raw = match["ymd"]
                yield *span, (int(raw[:4]), int(raw[4:6]), int(raw[6:])), True
    for match in _KOREAN.finditer(text):
        if match["y"] in _YEARS and match["m"] in _MONTHS and match["d"] in _DAYS:
            yield *match.span(), (_YEARS[match["y"]], _MONTHS[match["m"]], _DAYS[match["d"]]), False
    for match in NUMERIC_YMD_RANGE.finditer(text):
        for i in ("1", "2"):
            day = int(match["y" + i]), int(match["m" + i]), int(match["d" + i])
            yield match.start("y" + i), match.end("d" + i), day, True
