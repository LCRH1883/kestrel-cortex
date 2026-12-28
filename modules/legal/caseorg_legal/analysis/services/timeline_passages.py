"""Read the dates in one passage and decide which of them report something that happened."""

import re
from datetime import date, timedelta

from . import (
    timeline_language, timeline_missed as missed, timeline_more_dates as more, timeline_occurrence as occurrence,
    timeline_notes as notes, timeline_relative as relative, timeline_states as states,
)
from .timeline_dates import (
    DEADLINE_MULTI_QUALIFIERS,
    MULTI_QUALIFIER,
    QUALIFIER,
    clauses,
    ko_days_without_year,
    qualify,
)
from .timeline_more_dates import written as dates_in
from .timeline_occurrence import EVENT, MISSED, STATEMENT

PROMISE = re.compile(r"\b(?:promised|pledged|undertook|committed)\b|약속했", re.I)
NON_OCCURRENCE = re.compile(
    r"\b(?:never|not(?!\s+later\s+than\b)|no(?!\s+later\s+than\b)|if|unless|hypothetical(?:ly)?|might|would|could|"
    r"suppose|assuming|example|den(?:y|ies|ied)|disput(?:e|es|ed)|unconfirmed|rumou?red|pending confirmation|"
    r"alleged(?:ly)?|will|shall|planned|scheduled|expected|intended|due(?!\s+to\b)|should|supposed to|subject to|"
    r"in the event)\b|n['’]t|지\s*않|적\s*없|예정|취소|부인",
    re.I,
)
DOC_DATE_HEADER = re.compile(r"^(?:date|dated|written|sent|작성일|일자|날짜)\s*[:：]\s*(.+)$", re.I)

MENTION, STATED, FUTURE = "Source mentions a date", "Source records a denial or condition", "Source reports a future date"
RELATIVE, UNRESOLVED = "Source reports a relative date", "Source mentions an unresolved relative date"
# "We met on ..." and "...에 만났다" are whole sentences. "Dated ..." is not.
_SHORT_EVENT = re.compile(r"\b(?:I|we|he|she|they|you) (?:met|left|paid|moved|sold|flew|spoke|quit)\b"
    r"|(?<![가-힣])받았(?:다|습니다|어|어요)\b"
    r"|[가-힣](?:났|갔|왔|냈|샀|팔았|했|됐)(?:다|습니다|어|어요)\b", re.I)
_SAME_DAY = re.compile(r"\bsame\s+day\b|같은\s*날|그\s*날", re.I)


def _deadline_qualifier(passage, position, written, end_pos):
    multi = MULTI_QUALIFIER.search(passage[:position])
    if multi and " ".join(multi[1].lower().split()) in DEADLINE_MULTI_QUALIFIERS:
        return qualify(passage, position, written, end_pos)
    marker = QUALIFIER.search(passage[:position])
    if marker and marker[1].lower() == "by":
        return {**written, "date_text": f"by {written['date_text']}"}
    if (written.get("date_text") or "").lower().startswith("by "):
        return written
    return None


def _range(passage, dates):
    """Two dates that are the ends of one period, as (date, label)."""
    (first, last, value), (start2, end2, other) = dates
    marker = QUALIFIER.search(passage[:first])
    junction = passage[last:start2].strip().lower()
    if marker and marker[1].lower() == "after" and junction == "and before":
        wording = passage[marker.start():end2]
        if value["precision"] == other["precision"] == "day":
            a, b = date.fromisoformat(value["date_start"]), date.fromisoformat(other["date_start"])
            if (b - a).days >= 3:
                return {
                    "precision": "day", "date_start": (a + timedelta(days=1)).isoformat(),
                    "date_end": (b - timedelta(days=1)).isoformat(), "range_meaning": "between",
                    "date_text": wording,
                }, "Source mentions a date range"
        return {"precision": "unknown", "date_text": wording}, "Source mentions an unresolved date range"
    if marker and marker[1].lower() in ("between", "from"):
        meaning = "between" if marker[1].lower() == "between" else "lasted"
        separators = ("and",) if meaning == "between" else ("to", "through", "until", "-", "–", "—")
        if (junction in separators and value["precision"] != "unknown"
                and value["precision"] == other["precision"] and value["date_start"] < other["date_start"]):
            return {
                "precision": value["precision"], "date_start": value["date_start"], "date_end": other["date_start"],
                "date_text": f"{marker[1]} {value['date_text']} {passage[last:start2].strip()} {other['date_text']}",
                "range_meaning": meaning,
            }, "Source mentions a date range"
    # Korean ranges: "2026년 5월 1일부터 2026년 5월 8일까지" or "2026년 5월 1일과 2026년 5월 8일 사이"
    if (junction == "부터" and passage[end2:].lstrip().startswith("까지")
            and value["precision"] != "unknown" and value["precision"] == other["precision"]
            and value["date_start"] < other["date_start"]):
        return {
            "precision": value["precision"], "date_start": value["date_start"], "date_end": other["date_start"],
            "date_text": f"{value['date_text']}부터 {other['date_text']}까지",
            "range_meaning": "lasted",
        }, "Source mentions a date range"
    if (junction in ("과", "와", "~") and re.match(r"^\s*사이", passage[end2:])
            and value["precision"] != "unknown" and value["precision"] == other["precision"]
            and value["date_start"] < other["date_start"]):
        return {
            "precision": value["precision"], "date_start": value["date_start"], "date_end": other["date_start"],
            "date_text": f"{value['date_text']}{junction} {other['date_text']} 사이",
            "range_meaning": "between",
        }, "Source mentions a date range"
    return None


def _leaning(passage, dates, written_on):
    """Give "April 3" its year from the day the message was written. The date is then marked as leaning on that day."""
    rows = []
    for start, end, value in dates:
        named = relative.named_year(passage, start, end, written_on) if value["precision"] == "unknown" else None
        # "2024년 8월 14일 계약하고 9월 2일 인도받았다": the second day is in the year of the first.
        if value["precision"] == "unknown" and rows and more.on(passage) and "_leans" not in rows[-1][2] and (
                later := more.after(value, rows[-1][2])) and later["date_start"] <= written_on:
            rows.append((start, end, later))
            continue
        found = value["precision"] == "unknown" and (more.without_year(value, written_on, named) or relative.without_year(
            value, written_on, ko_days_without_year(value.get("date_text", "")), named))
        if found:
            value = {**found, "_leans": True}
        rows.append((start, end, value))
    return rows


def _missed(passage, rows, written_on):
    """For each (start, end, date), what kind of expected thing did not happen on that exact day, or None."""
    return [notes.missed_kind(passage, start, end) if value["precision"] == "day" and not value.get("date_end")
            and value.get("date_qualifier") in (None, "about") and not (written_on and value["date_start"] > written_on) else None
            for start, end, value in rows]


def dated_line(passage, written_on=None):
    """Yield (date, description) for each written date that may be offered from one sentence."""
    dates = dates_in(passage)
    if not dates:
        return
    first, last, value = dates[0]
    header = DOC_DATE_HEADER.match(passage)
    if header and len(dates) == 1 and sum(char.isalpha() for char in passage[header.start(1):first] + passage[last:]) < 4:
        return  # "작성일: 2026-04-14" is the document's own date.
    rest = passage[:first] + passage[last:]
    brief = sum(char.isalpha() for char in rest) < 8 and not (
        timeline_language.is_procedural_passage(rest) or _SHORT_EVENT.search(rest) or notes.is_note(rest))
    leaning = _leaning(passage, dates, written_on) if written_on else dates
    leaning = [(start, end, more.plain(value)) for start, end, value in leaning]
    dates = [(start, end, more.plain(value)) for start, end, value in dates]
    # A day that only names a document, starts a situation or is a day of checking stands on its own.
    said = notes.stated(passage, dates[-1][1])
    marks = states.marks(said, leaning, written_on)
    if brief and not any(marks):
        return
    if any(marks):
        for row, kind in zip(leaning, marks):
            if kind:
                yield {**states.day(kind, passage, row), **({"_leans": True} if "_leans" in row[2] else {})}, states.describe(kind, passage)
        dates = [row for row, kind in zip(dates, marks) if not kind]
        leaning = [row for row, kind in zip(leaning, marks) if not kind]
        if not dates:
            return
        first, last, value = dates[0]
    not_done = _missed(said, leaning, written_on)
    if PROMISE.search(passage) and not any(not_done):
        if NON_OCCURRENCE.search(passage):
            yield qualify(passage, first, value, last), f"{STATED}: {passage}"
            return
        for position, end_pos, written in dates:
            deadline = _deadline_qualifier(passage, position, written, end_pos)
            if deadline is not None:
                yield deadline, f"Source states a promised deadline: {passage}"
            elif position == first:
                yield qualify(passage, position, written, end_pos), f"Source reports making a promise: {passage}"
        return
    dates = leaning
    judged = [MISSED if kind else notes.verdict(said, start, end, occurrence.judge(
        said, start, end, loose="_leans" in value, year_only=value["precision"] == "year"))
              for (start, end, value), kind in zip(dates, not_done)]
    period = _range(passage, dates) if len(dates) == 2 else None
    if period or len(dates) == 1:
        first, last, value = dates[0]
        if period:
            written, label = period
        else:
            beside = relative.beside_date(passage, first, last, value)
            written = beside[2] if beside else notes.boundary(passage, last, value) or (
                timeline_language.explicit_offset(passage, first, last, value) or qualify(passage, first, value, last))
            label = "Source mentions a date range" if written.get("date_end") else MENTION
        if value.get("_leans"):
            written = {**written, "_leans": True}
        if judged[0] == MISSED:
            yield dict(value), missed.describe(not_done[0], passage)
        elif judged[0] == STATEMENT:
            yield written, f"{STATED}: {passage}"
        elif judged[0] == EVENT:
            yield written, f"{FUTURE if _ahead(passage, written, written_on) else label}: {passage}"
        return
    if EVENT not in judged and MISSED not in judged:
        if STATEMENT in judged:
            yield qualify(passage, *_place(dates[judged.index(STATEMENT)])), f"{STATED}: {passage}"
        return
    # Two dates in one clause may be one event and the letter that mentions it, so neither is offered.
    several = judged.count(EVENT) + judged.count(MISSED) > 1
    if all(notes.separate(passage, a[1], b[0], verb=several) for a, b in zip(dates, dates[1:])):
        for row, verdict, kind in zip(dates, judged, not_done):
            if verdict == MISSED:
                yield dict(row[2]), missed.describe(kind, passage)
            elif verdict == EVENT:
                written = qualify(passage, *_place(row))
                label = "Source mentions a date range" if written.get("date_end") else MENTION
                yield written, f"{FUTURE if _ahead(passage, written, written_on) else label}: {passage}"


def _place(row):
    start, end, value = row
    return start, value, end


def _ahead(passage, written, written_on):
    """A day after the document's own date, with no past verb: a plan stated in the present tense."""
    return bool(written_on and written.get("date_start", "") > written_on and not occurrence.reports_past(passage)
                and not timeline_language.is_procedural_passage(passage))


def passages(text, written_on=None, context=None):
    for start, end, part in notes.joined(clauses(text), text):
        for written, description in dated_line(part, written_on):
            if written.pop("_leans", None) and context:
                written["_context"] = context
            yield start, end, written, description


class Earlier:
    """The days already read in this document, so that "two weeks later" can point at the only one that fits."""

    def __init__(self, complete=True):
        self.complete = complete  # False when an earlier part of the document was read in another pass
        self.events = []  # (day, passage, place, block)
        self.relative = set()

    def add(self, day, passage, place, block):
        self.events.append((day, passage, place, block))

    def only(self, block=None):
        """The single written day, in one block or in the whole document. None when there are none or several."""
        rows = [row for row in self.events if block is None or row[3] == block]
        days = {row[0] for row in rows}
        if len(days) != 1 or self.relative - days or (block is None and not self.complete):
            return None
        return rows[0]

    def named(self, passage):
        if not self.complete:
            return None
        found = relative.after_named(passage, [(day, text) for day, text, _, _ in self.events])
        return found and (*found[:3], next(row for row in self.events if row[0] == found[3]))


def _legacy(passage, value):
    """Give a date from ``timeline_language`` the place of its wording in the passage."""
    match = timeline_language.DEICTIC.search(passage) or timeline_language.ANAPHORIC.search(passage)
    return (match.start(), match.end(), value) if match and value else None


def _relative_dates(line, previous, earlier, block, written_on):
    """(rows, context): the relative dates of a line with no written date, and what they are read against."""
    if written_on and (rows := more.wordings(line, written_on)):
        return rows, "message"
    if previous:
        found = relative.after_event(line, previous[2]) or _legacy(
            line, timeline_language.relative_to_preceding_day(line, previous[2]))
        if found:
            return [found], previous[:2]
    if found := earlier.named(line):
        return [found[:3]], found[3][2]
    event = earlier.only(block)
    # "The same day" in a dated letter may be the letter's own day, so it is not carried across paragraphs.
    if event is None and not (written_on and _SAME_DAY.search(line)):
        event = earlier.only()
    if event and (found := relative.after_event(line, event[0])):
        return [found], event[2]
    if written_on:
        found = _legacy(line, timeline_language.relative_to_message(line, {"date_start": written_on}))
        if found:
            if found[2].get("date_start", "") > written_on and occurrence.reports_past(line):
                found = (*found[:2], {"precision": "unknown", "date_text": line[found[0]:found[1]]})
            return [found], "message"
    found = _legacy(line, {}) or relative.after_event(line, "2000-01-01")
    match = timeline_language.DEICTIC.search(line) or timeline_language.ANAPHORIC.search(line)
    if match:
        found = match.start(), match.end(), {}
    return ([(*found[:2], {"precision": "unknown", "date_text": line[found[0]:found[1]]})] if found else []), None


def relative_line(line, *, previous, earlier, block, written_on):
    """Yield (date, description, context) for the relative dates of a line that has no written date."""
    rows, context = _relative_dates(line, previous, earlier, block, written_on)
    said = notes.stated(line, max((end for _, end, _ in rows), default=0))
    marks = states.marks(said, rows, written_on)
    if any(marks):
        for row, kind in zip(rows, marks):
            if kind:
                yield states.day(kind, line, row), states.describe(kind, line), context
        rows = [row for row, kind in zip(rows, marks) if not kind]
    not_done = _missed(said, rows, written_on)
    judged = [(value, MISSED if kind else notes.verdict(said, start, end, occurrence.judge(said, start, end, loose=True)), start, end)
              for (start, end, value), kind in zip(rows, not_done)]
    events = [row for row in judged if row[1] in (EVENT, MISSED)]
    if not events:
        for value, verdict, _, _ in judged:
            if verdict == STATEMENT:
                ahead = written_on and value.get("date_start", "") > written_on
                yield value, f"{FUTURE if ahead else STATED}: {line}", context
                return
        return
    if len(events) > 1 and not all(notes.separate(line, a[3], b[2]) for a, b in zip(events, events[1:])):
        wording = line[events[0][2]:events[-1][3]]
        yield {"precision": "unknown", "date_text": wording[:200]}, f"{UNRESOLVED}: {line}", None
        return
    kinds = {(start, end): kind for (start, end, _), kind in zip(rows, not_done)}
    for value, verdict, start, end in events:
        if verdict == MISSED:
            yield value, missed.describe(kinds[start, end], line), context
        elif value["precision"] == "unknown":
            yield value, f"{UNRESOLVED}: {line}", None
        else:
            yield value, f"{RELATIVE}: {line}", context


def next_clause(line, day):
    """Yield (date, description) for "... on May 6, 2026 and we met the next day", read against the one written day."""
    dates, found = dates_in(line), relative.after_event(line, day)
    if len(dates) != 1 or not found or found[0] < dates[0][1] or not found[2].get("date_start"):
        return
    if re.fullmatch(r"\W*(?:에|경|쯤)?\W*", line[dates[0][1]:found[0]]):
        return  # "May 6, 2026, the same day": one day named twice
    if occurrence.separate(line, dates[0][1], found[0]) and occurrence.judge(
            line, found[0], found[1], loose=True) == EVENT and not missed.missed(line, *found[:2]):
        yield found[2], f"{RELATIVE}: {line}"


def document_date_header(block):
    offset = 0
    for raw in block.text.splitlines(keepends=True):
        line = raw.strip()
        start = offset + len(raw) - len(raw.lstrip())
        offset += len(raw)
        if not line or len(line) > 120:
            continue
        match = DOC_DATE_HEADER.match(line)
        if not match:
            continue
        found = dates_in(match[1])
        if len(found) == 1:
            d_start, d_end, value = found[0]
            if value.get("precision") == "day" and not value.get("date_qualifier"):
                rem = match[1][:d_start] + match[1][d_end:]
                if sum(ch.isalpha() for ch in rem) < 4:
                    return (block.page, None if block.page is not None else block.block_key,
                            start, start + len(line), value)
    return None
