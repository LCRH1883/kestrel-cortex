"""Earlier messages quoted inside a message, outermost first, from its text alone.

Reads "On … wrote:" lines (also Korean "…님이 작성:"), "-----Original Message-----" and "원본 메일" lines, and
From/Sent/To/Subject blocks in English and Korean, with or without ``>`` marks. A quote inside a quote is its own
segment, so each part is only ever compared with the email it names. Pure functions.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from .origin_text import Line, norm

MARKS = re.compile(r"^[ \t]*((?:[>|][ \t]?)+)")
WROTE = re.compile(
    r"^\W*(?:On\s.{4,300}\swrote|Le\s.{4,300}\sa écrit|.{2,200}\swrote|.{2,300}(?:님이|님께서|이|가)\s*(?:작성|썼습니다|쓴 글|보낸 메시지))"
    r"\s*:?\s*$", re.I | re.S)
DIVIDER = re.compile(
    r"^\W*[-_*]{2,}\s*(?:original (?:message|appointment)|forwarded message|forwarded by.*|begin forwarded message"
    r"|원본\s*(?:메일|메시지|메세지|이메일)|전달된\s*(?:메일|메시지|메세지)|원문\s*메일)\s*[-_*]*\s*:?\s*$"
    r"|^\s*(?:begin forwarded message|전달된 메시지 시작)\s*:?\s*$", re.I)
FIELDS = {
    "from": r"from|보낸\s*사람|보낸\s*이|발신인?|발신자",
    "date": r"sent|date|보낸\s*(?:날짜|시간|일시)|발신\s*(?:일시|날짜)|날짜|일시",
    "to": r"to|받는\s*사람|받는\s*이|수신인?|수신자",
    "cc": r"cc|bcc|참조|숨은\s*참조",
    "subject": r"subject|제목",
}
FIELD = re.compile("|".join(rf"(?P<{k}>^\W{{0,4}}(?:{v})\W{{0,3}}[:：])" for k, v in FIELDS.items()), re.I)
SNIP = re.compile(r"^\W*(?:\[?(?:\.{3}|…|snip|trimmed|중략|생략|이하 생략)\]?)\W*$", re.I)
ADDRESS = re.compile(r"[\w.+'-]+@[\w-]+(?:\.[\w-]+)+")
MONTHS = {m: i for i, m in enumerate(
    ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1)}
YMD = re.compile(r"(\d{4})\s*[년./-]\s*(\d{1,2})\s*[월./-]\s*(\d{1,2})")
MDY_WORD = re.compile(r"\b([A-Za-z]{3})[a-z]*\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})")
DMY_WORD = re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)?[\s-]+([A-Za-z]{3})[a-z]*\.?,?[\s-]+(\d{4})")
NUMERIC = re.compile(r"\b(\d{1,2})[/.-](\d{1,2})[/.-](\d{4}|\d{2})\b")
CLOCK = re.compile(r"(오전|오후)?\s*\b(\d{1,2})\s*(?::|시)\s*(\d{2})(?:\s*분)?(?::\d{2})?\s*([ap])?\.?(?:m\b)?", re.I)


@dataclass
class Quote:
    depth: int
    marks: int  # ``>`` marks its lines carry
    header: str = ""
    sender: str = ""
    when: list[tuple[datetime, bool]] = field(default_factory=list)  # possible readings; False = no time of day
    lines: list[Line] = field(default_factory=list)

    @property
    def addresses(self) -> set[str]:
        return {a.casefold() for a in ADDRESS.findall(self.sender)}


def parse_when(text: str) -> list[tuple[datetime, bool]]:
    """Every date the wording allows ("3/4/2026" is two), in the writer's own clock."""
    days, end = [], 0
    if m := YMD.search(text):
        days, end = [(int(m[1]), int(m[2]), int(m[3]))], m.end()
    elif (m := MDY_WORD.search(text)) and m[1].lower() in MONTHS:
        days, end = [(int(m[3]), MONTHS[m[1].lower()], int(m[2]))], m.end()
    elif (m := DMY_WORD.search(text)) and m[2].lower() in MONTHS:
        days, end = [(int(m[3]), MONTHS[m[2].lower()], int(m[1]))], m.end()
    elif m := NUMERIC.search(text):
        year = int(m[3]) + (2000 if len(m[3]) == 2 else 0)
        days, end = [(year, int(m[1]), int(m[2])), (year, int(m[2]), int(m[1]))], m.end()
    clock = CLOCK.search(text, end)
    hour = minute = 0
    if clock:
        hour, minute = int(clock[2]), int(clock[3])
        half = {"오전": "a", "오후": "p"}.get(clock[1] or "", (clock[4] or "").lower())
        if half and hour <= 12:
            hour = hour % 12 + (12 if half == "p" else 0)
    out = []
    for y, mo, d in dict.fromkeys(days):
        try:
            out.append((datetime(y, mo, d, hour, minute), bool(clock)))
        except ValueError:
            continue
    return out


def time_matches(when: list[tuple[datetime, bool]], sent_utc: datetime | None) -> str:
    """"exact" (same minute in some time zone), "day", "no" or "" when either side has no date."""
    if not when or sent_utc is None:
        return ""
    sent = sent_utc.replace(tzinfo=None, second=0, microsecond=0)
    best = "no"
    for moment, timed in when:
        minutes = (moment - sent) / timedelta(minutes=1)
        if timed:
            if -12 * 60 <= minutes <= 14 * 60 and minutes % 15 == 0:
                return "exact"
        elif abs(moment.date() - sent.date()) <= timedelta(days=1):
            best = "day"
    return best


def _strip(line: Line) -> tuple[int, Line]:
    m = MARKS.match(line.text)
    if not m:
        return 0, line
    return (m[1].count(">") + m[1].count("|"),
            Line(line.text[m.end():], line.block, line.start + m.end(), line.page))


def _marker(rows: list[tuple[int, Line]], i: int) -> tuple[int, str, str, str] | None:
    """(lines used, header text, sender, date wording) when an earlier message starts at row ``i``."""
    text = rows[i][1].text
    if not text.strip():
        return None
    used = 0
    if DIVIDER.match(text):
        used = 1
        while i + used < len(rows) and not rows[i + used][1].text.strip() and used < 4:
            used += 1
    found: dict[str, str] = {}
    j, last = i + used, None
    while j < len(rows) and j - i < 16:
        line = rows[j][1].text
        m = FIELD.match(line)
        if m:
            last = m.lastgroup
            found.setdefault(last, line[m.end():].strip(" *\t"))
        elif last in ("to", "cc", "subject") and line.strip() and line[:1] in " \t":
            pass  # a folded header line
        else:
            break
        j += 1
    if "from" in found and len(found) >= 2 and ("date" in found or "to" in found or used):
        header = "\n".join(rows[k][1].text for k in range(i, j))
        return j - i, header, found["from"], found.get("date", "")
    if used:
        return used, text, "", ""
    # "On … wrote:" may wrap over up to three lines.
    joined = ""
    for n in range(3):
        if i + n >= len(rows) or not rows[i + n][1].text.strip():
            break
        joined = f"{joined} {rows[i + n][1].text.strip()}".strip()
        if n and not (parse_when(joined) or ADDRESS.search(joined)):
            break
        if WROTE.match(joined):
            marked = next((g for g, nxt in rows[i + n + 1:] if nxt.text.strip()), 0) > rows[i][0]
            if marked or parse_when(joined) or ADDRESS.search(joined):
                return n + 1, joined, joined, joined
    return None


def split(lines: list[Line]) -> tuple[list[Line], list[Quote]]:
    """The message's own lines, and each earlier message it quotes."""
    rows = [_strip(line) for line in lines]
    own = Quote(0, 0)
    stack, quotes = [own], []
    closed: dict[int, list[Quote]] = {}
    i = 0
    while i < len(rows):
        marks, line = rows[i]
        if not line.text.strip() and marks == 0 and stack[-1].marks:
            i += 1  # a blank line does not end a marked quote
            continue
        gone = []
        while stack[-1].marks > marks:
            gone.insert(0, stack.pop())
        if gone:
            closed[gone[0].marks] = gone
        head = _marker(rows, i)
        if head:
            used, header, sender, date = head
            after = next((g for g, nxt in rows[i + used:] if nxt.text.strip()), marks)
            quote = Quote(len(stack), max(marks, after) if after > marks else marks, header, sender, parse_when(date))
            stack.append(quote)
            quotes.append(quote)
            closed.clear()
            i += used
            continue
        if marks > stack[-1].marks:
            # Back in the quote after a reply between the lines, or a quote with no heading.
            resumed = closed.pop(marks, None)
            if resumed:
                stack += resumed
            else:
                stack.append(Quote(len(stack), marks))
                quotes.append(stack[-1])
        if not SNIP.match(line.text):
            stack[-1].lines.append(line)
        i += 1
    return own.lines, [q for q in quotes if any(line.text.strip() for line in q.lines)]


def names_match(quote: Quote, people: list[tuple[str, str]]) -> bool | None:
    """Whether the quote's heading names one of ``people`` (display name, address); None when it names nobody."""
    if not quote.sender.strip():
        return None
    addresses = {a.casefold() for _, a in people if a}
    if quote.addresses & addresses:
        return True
    text = "".join(re.findall(r"\w+", norm(ADDRESS.sub(" ", quote.sender))))
    words = set(re.findall(r"\w+", norm(ADDRESS.sub(" ", quote.sender))))
    for name, _ in people:
        parts = re.findall(r"\w+", norm(ADDRESS.sub(" ", name)))
        if parts and len("".join(parts)) >= 2 and ("".join(parts) in text or set(parts) <= words):
            return True
    return False
