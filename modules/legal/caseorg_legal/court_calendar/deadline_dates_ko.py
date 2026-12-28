"""How Korean mail writes a day, a time and a line: plain reading, used by ``deadline_words_ko``. No AI, no database."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

from caseorg_core.ai.services.mention_candidates import find_dates

HANGUL = re.compile(r"[가-힣]")
_HOUR_WORDS = {w: n for n, w in enumerate(("한", "두", "세", "네", "다섯", "여섯", "일곱", "여덟", "아홉", "열", "열한", "열두"), 1)}

_FULL = re.compile(
    r"(?<![\d.,/-])(?:(?P<y>\d{4})|['’‘](?P<yy>\d{2}))(?:\s*년\s*(?P<m>\d{1,2})\s*월\s*(?P<d>\d{1,2})\s*일"
    r"|\s*(?P<sep>[.\-/])\s*(?P<m2>\d{1,2})\s*(?P=sep)\s*(?P<d2>\d{1,2})(?!\d)\.?)")
_NO_YEAR = re.compile(r"(?<![\d.,/-])(?:\d{1,2}\s*월\s*\d{1,2}\s*일|\d{1,2}\s*[./]\s*\d{1,2}(?![\d:])\.?(?=\s*(?:\([월화수목금토일]|까지|부터|에|자)))")
_TIME = re.compile(
    r"(?P<mark>오전|오후|새벽|아침|저녁|밤|낮|\b[AaPp]\.?[Mm]\.?)?\s*(?<![\d:.])(?P<h>\d{1,2})\s*(?::\s*(?P<c>[0-5]\d)(?!\d)|시(?![간장청민설스작])(?:\s*(?P<half>반)|\s*(?P<min>\d{1,2})\s*분)?)"
    r"(?:\s*(?P<after>[AaPp]\.?[Mm]\.?)(?![A-Za-z]))?|(?P<word>정오|자정)|(?P<mark2>오전|오후|새벽|아침|저녁|밤|낮)?\s*(?<![가-힣])(?P<kh>" + "|".join(sorted(_HOUR_WORDS, key=len, reverse=True))
    + r")\s?시(?:\s*(?P<half2>반))?(?=에|까지|부터|쯤|경|,|\s|$)")
_CLOCK = re.sub(r"\?P<\w+>", "?:", _TIME.pattern)
HOURS = re.compile(rf"^[\s,(]*(?:{_CLOCK})(?:\s*(?:경|쯤|께))?(?:\s*(?:부터|에서|~|∼|〜|-|–)\s*(?:{_CLOCK})(?:\s*까지)?)?")
_RANGE = re.compile(r"^\s*(?:부터|에서)?\s*(?:~|∼|〜|-|–|부터|에서|사이)\s*$")


@dataclass(frozen=True)
class Written:
    start: int
    end: int
    day: str  # "" when the year is not written or the figures can mean two days


def mostly(text: str) -> bool:
    """Korean rather than English with a Korean word in it."""
    return len(HANGUL.findall(text)) * 2 > len(re.findall(r"[A-Za-z]", text))


def _real(year: int, month: int, day: int) -> str:
    try:
        return date(year, month, day).isoformat()
    except ValueError:
        return ""


def dates(text: str) -> list[Written]:
    out: list[Written] = []

    def add(start, end, day):
        if not any(d.start < end and start < d.end for d in out):
            out.append(Written(start, end, day))

    for m in _FULL.finditer(text):
        add(m.start(), m.end(), _real(int(m["y"] or f"20{m['yy']}"), int(m["m"] or m["m2"]), int(m["d"] or m["d2"])))
    # "March 12, 2031까지": the same reader as for English, with the Korean letters blanked so that a date still ends there.
    for f in find_dates(HANGUL.sub(" ", text)):
        if f.precision != "month":
            add(f.start, f.end, f.readings[0] if f.precision == "day" and len(f.readings) == 1 else "")
    for m in _NO_YEAR.finditer(text):
        add(m.start(), m.end(), "")
    return sorted(out, key=lambda d: d.start)


def _clock(m: re.Match) -> str:
    """HH:MM, or "" when the words leave the hour open."""
    if m["word"]:
        return "12:00" if m["word"] == "정오" else ""
    if m["kh"]:
        hour, minute, mark = _HOUR_WORDS[m["kh"]], 30 if m["half2"] else 0, m["mark2"]
    else:
        hour, minute, mark = int(m["h"]), int(m["c"] or m["min"] or (30 if m["half"] else 0)), m["mark"] or m["after"]
    mark = (mark or "").lower().replace(".", "")
    if hour > 23 or minute > 59:
        return ""
    if hour > 12 or (hour == 0 and m["c"]):
        return f"{hour:02}:{minute:02}"
    if mark in ("오전", "새벽", "아침", "am"):
        return "" if hour == 12 else f"{hour:02}:{minute:02}"
    if mark in ("오후", "저녁", "pm", "낮"):
        if mark == "낮" and 6 < hour < 12:
            return f"{hour:02}:{minute:02}"
        return f"{hour % 12 + 12:02}:{minute:02}"
    if mark == "밤":
        return f"{hour + 12:02}:{minute:02}" if 6 <= hour < 12 else ""
    if m["c"] and (hour >= 7 or m["h"].startswith("0")) or 9 <= hour <= 11:  # "10시" alone is the morning, "2시" may be either
        return f"{hour:02}:{minute:02}"
    return ""


def time_of(after: str, due: bool) -> tuple[str, bool]:
    """The time given with a date, and whether one is written that cannot be told for certain."""
    found = list(_TIME.finditer(after))
    if len(found) == 2 and _RANGE.match(after[found[0].end():found[1].start()]):
        first, last = found
        if not due and not (last["mark"] and not first["mark"]):
            found = [first]
    times = {_clock(m) for m in found}
    if not times:
        return "", False
    time = times.pop() if len(times) == 1 else ""
    return time, not time


# ------------------------------------------------------------------ lines

_LETTERHEAD = re.compile(r"^\W*(?:보낸\s*사람|받는\s*사람|보낸\s*(?:날짜|시간)|받은\s*날짜|보냄|수신일?|발신일?|발송일자?|작성일자?|시행일자?|"
                         r"from|to|sent|date|cc|received)\s*[::]|(?:님이|<[^>]+>\s*이?가?)\s*(?:작성|썼|보낸)|\bwrote\s*:\s*$", re.I)
_STARTS_NEW = re.compile(r"^\s*(?:[-–•·*▶■□○●◦※☞>|]|\(?(?:\d{1,2}|[①-⑳]|[가나라마바사아자차카타파하])\s*[.)](?!\s*\d)|제\s*\d+\s*[조항]|[^:\s]{1,8}(?:\s[^:\s]{1,6})?\s*[::]\s)")
_ENDS = re.compile(r"[.!?:;。|]\s*[)\"'”’]*\s*$|(?:다|요|음|함|임|귀하|드림|올림|배상)\s*$")
_CUT_DATE = re.compile(r"\d{4}\s*(?:년|\.)(?:\s*\d{1,2}\s*(?:월|\.))?\s*$")
_WRAPPED, _FULL_WIDTH = 24, 0.75  # a line shorter than this was ended by its writer, not by the width of the page
_LABEL = 16  # a short line without a full stop is a label ("일시"), not the end of a sentence
_WORDS = 6  # Korean letters in a line of text, rather than a date or a figure on its own
_BREAK = re.compile(r"(?<=[가-힣)\]\"”’][.!?])\s+")


def header(sentence: str) -> bool:
    return bool(_LETTERHEAD.search(sentence))


def _width(line: str) -> int:
    return len(line.strip()) + len(HANGUL.findall(line))


def unwrap(text: str) -> list[str]:
    """The lines of a text, with Korean lines cut by the width of a page kept together (the break stays inside)."""
    out: list[str] = []
    page = max((_width(line) for line in text.split("\n")), default=0)
    for line in text.split("\n"):
        last = out[-1] if out else ""
        cut_date = _CUT_DATE.search(last) or re.search(r"\d$", last) and re.match(r"[\d.]", line)
        if (last and line.strip() and len(HANGUL.findall(last)) >= _WORDS and (HANGUL.search(line) or cut_date)
                and "|" not in last + line and "\t" not in last + line
                and _width(last.rsplit("\n", 1)[-1]) >= max(_WRAPPED, page * (_FULL_WIDTH if not cut_date else 0.5)) and (cut_date or not _ENDS.search(last))
                and not header(last) and not header(line)
                and (cut_date or not _STARTS_NEW.match(line) and (_width(line) > _LABEL or _ENDS.search(line))) and not (_FULL.match(last) and _FULL.match(line))):
            out[-1] = f"{last}\n{line}"
        else:
            out.append(line)
    return out


def lines(text: str) -> list[tuple[str, str]]:
    """The sentences of a text, each with the short lines above it, nearest last."""
    out: list[tuple[str, str]] = []
    above: list[str] = []  # the end of each line is enough: "변론기일이 다음과 같이 지정되었습니다."
    for line in unwrap(text):
        if not line.strip():
            continue
        heading = "\n".join(above[-6:])
        out += [(part.strip(), heading if len(part) < 60 else "") for part in _BREAK.split(line) if part.strip()]
        above.append(re.sub(r"\s+", " ", line).strip()[-60:])
    return out
