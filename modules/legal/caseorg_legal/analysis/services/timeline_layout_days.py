"""Entries that take their day from a line above them, or that carry it at one end of the line.

A heading can be a whole date, "Entries for 11 October 2025", or "Friday 11th" when the title names the month. Below it stand
timed lines, paragraphs, labelled parts of the day or a table. A year alone can stand above lines that start with a month.
"""

import re
from calendar import monthrange
from dataclasses import replace
from itertools import pairwise

from . import timeline_layout_words as words
from .timeline_layout_dates import clock, leading, whole
from .timeline_layout_found import ahead, names_another_day
from .timeline_layout_parts import Table, Text

DAY_LINES = 25  # more paragraphs than this under one date are a statement, not a diary entry
_DATE_LABEL = re.compile(r"(?:date|day|entry|log|shift|날짜|일자|일시|근무일|작업일|기록일|수업일)\s*[:：]\s*", re.I)
PLACE = "place"  # a date with a place after it: a heading only when a timed line follows
JOINT = re.compile(r"\s*(?:[-–—:：·|/)\]】>]+|\.(?=\s)|,(?=\s))*\s*")
_PARTICLE = re.compile(
    r"(?:에는|에서|에도|에|부터|까지도|까지|이후|이래|현재|당시|전후|전|무렵|자로|자|부로|의|은|는|이|가|을|를|로|과|와)(?![가-힣])"
    r"|(?:and|to|until|or|the|is|was|when|at\s+\d|by|onwards?|since)\b", re.I)
_FULL_SENTENCE = re.compile(r"^[a-z]|[가-힣](?:다|요)\W*$|(?:니다|다)[.]\s")
_HAS_YEAR = re.compile(r"[12]\d{3}")
LETTER = re.compile(r"^\W*(?:dear|sir|madam|yours|sincerely|regards|to\s+whom)\b|귀하|귀중|올림|드림\W*$|안녕하", re.I)
_SERIAL = re.compile(r"\W*(?:(?:serial|no\.?|entry|item|#)\s*)?\d{1,5}\s*[-–.:)]\s+(?=(?:오[전후]\s*)?\d{1,2}\s*[:.h시]\s*\d)", re.I)
_PART_OF_DAY = re.compile(r"\W*(?:morning|afternoon|evening|night|overnight|am|pm|noon|lunch|breakfast|오전|오후|아침|점심|저녁|밤|새벽|낮|야간|주간)\s*[:：]\s*", re.I)
_YEAR_ALONE = re.compile(r"\W*(?P<y>(?:19[5-9]|20\d)\d)\s*년?\W*")
_MONTH_START = re.compile(r"\W*(?P<m>0?[1-9]|1[0-2])(?:\s*월|\.)?\s+(?=\D)")
_DAY_START = re.compile(
    r"\W*(?:(?P<d>\d{1,2})(?:st|nd|rd|th)\b\s*[-–—:.,]?\s*|(?P<k>\d{1,2})일(?:에는|에)?(?:\s*\([월화수목금토일]\))?\s*[-–—:.,]?\s+)(?=\S)", re.I)
_BEFORE_DATE = re.compile(r"\b(?:on|by|until|till|before|after|from|since|to|of|in|dated|and|for|at|the)\s*$|(?:부터|까지|및|와|과)\s*$", re.I)


def dated_start(line, settings):
    """(date, entry) for "3 March 2025 – Boiler failed". None for a sentence that only begins with a date."""
    found = leading(line.text, settings)
    if not found:
        return None
    start, end, value = found
    rest = line.text[end:]
    if time := clock(rest.lstrip(" ,(")) if value["precision"] == "day" and not value.get("date_end") else None:
        skipped = len(rest) - len(rest.lstrip(" ,("))
        after = rest[skipped + time[0]:]
        if after[:1] in ("", " ", ":", ",", ")", "-", "–", "—") and not re.match(r"\s*(?:to|until|~|부터|[-–—]\s*\d)", after):
            value, end, rest = {**value, "time": time[1]}, end + skipped + time[0], after
    if _PARTICLE.match(rest.lstrip()) and not re.match(r"\s*[-–—:：]", rest):
        return None
    joint = JOINT.match(rest)
    entry = line.part(end + joint.end(), len(line.text))
    if not entry.text or (not joint[0].strip() and not start and _HAS_YEAR.search(line.text[:end])
                          and _FULL_SENTENCE.search(entry.text)):
        return None  # "On 6 May 2026 we met." is prose, which the sentence readers know better
    return value, entry, line.part(start, end)


def _heading(line, settings):
    """The date when a line is only a date, perhaps after "Date:" or before a second field on the same line."""
    label = _DATE_LABEL.match(line.text)
    text = line.text[label.end():] if label else line.text
    text = re.split(r"\s+/\s+", text)[0] if label else text
    found = whole(text, settings) or label and _with_shift(text, settings)
    if not found or found[2]["precision"] != "day" or found[2].get("date_end"):
        return None
    return found[2]


def _with_shift(text, settings):
    """"Date: 6 May 2025 night shift": a word or two after the date says which shift it was."""
    found = leading(text, settings)
    rest = text[found[1]:].strip(" ,()-–") if found else ""
    return found if rest and len(rest.split()) <= 2 and rest.replace(" ", "").isalpha() and not _PARTICLE.match(rest) else None


def _loose_heading(line, settings):
    """(date, words around it) for "Entries for 11 October 2025" and "5월 10일 토요일 물때 9물". It needs others like it, or timed lines."""
    if len(line.text) > 60 or words.happened(line.text, strict=True):
        return None
    if found := leading(line.text, settings):
        rest = line.text[found[1]:]
        if found[2]["precision"] != "day" or found[2].get("date_end") or _PARTICLE.match(rest.lstrip()):
            return None
        if re.match(r"\s*[-–—:：|/,]\s*[^\W\d]", rest):
            return found[2], PLACE  # "Saturday 25 January 2025 - Kiln Street Studios"
        return (found[2], "") if len(rest) <= 22 and not re.match(r"\s*[-–—:：]", rest) else None
    for match in re.finditer(r"\s(?=\S)", line.text):
        before = line.text[:match.start()]
        if len(before.split()) > 3 or re.search(r"[:：,]", before):
            return None
        found = whole(line.text[match.end():], settings)
        if found and found[2]["precision"] == "day" and not found[2].get("date_end"):
            return (found[2], before.casefold()) if words.day_label(before) != "not" else None
    return None


def _repeated_fields(lines, settings, labelled):
    """{index: date} for "Visited on: 3 December" that comes back several times, each time above lines without a label."""
    fields = {}
    for n, line in enumerate(lines[:-1]):
        field = labelled(line) if isinstance(line, Text) else None
        if field and isinstance(lines[n + 1], Text) and not labelled(lines[n + 1]) and words.day_label(field["label"]) in ("event", "done"):
            got = whole(field["value"], settings) if field["value"].strip() else None
            if got and got[2]["precision"] == "day" and not got[2].get("date_end"):
                fields.setdefault(field["label"].casefold(), {})[n] = got[2]
    return {n: value for found in fields.values() if len(found) > 1 for n, value in found.items()}


def _headings(lines, settings, ship, labelled):
    """{index: date} of the lines that say which day the lines below them belong to."""
    sure = {n: value for n, line in enumerate(lines) if isinstance(line, Text) and (value := _heading(line, settings))}
    sure |= _repeated_fields(lines, settings, labelled)
    loose = {n: got for n, line in enumerate(lines) if n not in sure and isinstance(line, Text) and (got := _loose_heading(line, settings))}
    for n, (value, before) in loose.items():
        after = lines[n + 1] if n + 1 < len(lines) else None
        if after is None or n + 1 in loose or n + 1 in sure:
            continue
        if before == PLACE:
            if isinstance(after, Text) and _timed(after, ship) :
                sure[n] = value
            continue
        like = sum(other == before for _, other in loose.values()) + (len(sure) if not before else 0)
        if like >= 2 or (not before or words.DIARY_TITLE.search(before)) and isinstance(after, Text) and _timed(after, ship):
            sure[n] = value
    return sure


def _timed(line, ship):
    """(time, entry) for "09:12 Arrived" and "Serial 201 - 21:15 - Barrier hit"."""
    serial = _SERIAL.match(line.text)
    at = serial.end() if serial else 0
    time = clock(line.text[at:], ship=ship)
    if not time or not re.match(r"\s|[-–—:)]", line.text[at + time[0]:at + time[0] + 1] or "x"):
        return None
    at += time[0]
    return time[1], line.part(at + JOINT.match(line.text[at:]).end(), len(line.text))


def _reports(lines, settings, value):
    """True when one of the lines under a date heading says that something happened."""
    return any(isinstance(line, Text) and words.happened(line.text, strict=True) and not names_another_day(line.text, settings, value)
               for line in lines[:DAY_LINES])


def diary(lines, titles, settings, limit, found, *, labelled, read_table):
    """Lines and tables under a date heading. One heading alone is a letter, unless timed lines or a title show that it is a log."""
    ship = sum(bool(re.match(r"[012]\d[0-5]\d\s+\D", line.text)) for line in lines if isinstance(line, Text)) >= 2
    headings = _headings(lines, settings, ship, labelled)
    read = set()
    if not headings or len(headings) < 2 and any(isinstance(line, Text) and LETTER.search(line.text) and not _timed(line, ship) for line in lines):
        return read
    log = words.DIARY_TITLE.search(" ".join(titles))
    order = sorted(headings)
    spans = list(pairwise([*order, len(lines)]))
    reported = sum(_reports(lines[index + 1:stop], settings, headings[index]) for index, stop in spans)
    for index, stop in spans:
        value = headings[index]
        tables = [n for n in range(index + 1, stop) if isinstance(lines[n], Table)]
        body = [(n, lines[n]) for n in range(index + 1, tables[0] if tables else stop)]
        timed = {n: got for n, line in body if (got := _timed(line, ship))}
        parts = {n: match for n, line in body if (match := _PART_OF_DAY.match(line.text))}
        used = [n for n in tables if not ahead(value, limit) and read_table(lines[n], (value, lines[index].place), alone=not log and len(headings) < 2)]
        read.update(used)
        if not (timed or parts or used) and (reported < 2 and not log or len(body) > DAY_LINES):
            continue  # the date at the head or the foot of a letter or a statement
        found.record = True
        found.claim(lines[index])
        read.add(index)
        for n, line in body:
            time, entry = timed.get(n, (value.get("time"), line))
            if n in parts and n not in timed:
                entry = line.part(parts[n].end(), len(line.text))
            if timed and n not in timed and n > max(timed):
                break  # what follows the last timed line is a note at the foot of the page
            other = leading(line.text, settings) if n not in timed else None
            if other and other[2]["date_start"] != value["date_start"]:
                break  # another day starts here, so what follows may belong to it
            if not entry.text or names_another_day(entry.text, settings, value) or dated_start(line, settings) or (
                    n not in timed and n not in parts and labelled(entry)):
                continue
            read.add(n)
            found.claim(line, weak=True)
            loose = n in timed or n in parts or reported >= 2 and len(entry.text.split()) >= 4
            if not ahead(value, limit) and words.happened(entry.text, strict=not loose):
                found.offer(entry, {**value, **({"time": time} if time else {})}, entry.text, lines[index].place)
    return read


def years(lines, read, limit, found):
    """"2016" alone on a line, with "04 Opened the shop" under it."""
    heads = [n for n, line in enumerate(lines) if n not in read and isinstance(line, Text) and _YEAR_ALONE.fullmatch(line.text)]
    if len(heads) < 2:
        return
    for index, stop in pairwise([*heads, len(lines)]):
        year = _YEAR_ALONE.fullmatch(lines[index].text)["y"]
        for n in range(index + 1, stop):
            line = lines[n]
            month = _MONTH_START.match(line.text) if isinstance(line, Text) and n not in read else None
            if not month:
                break
            entry = line.part(month.end(), len(line.text))
            value = {"precision": "month", "date_start": f"{year}-{int(month['m']):02d}-01", "date_text": f"{year} {month[0].strip()}"}
            read.update((index, n))
            found.record = True
            found.claim(line, weak=True)
            if not ahead(value, limit) and words.happened(entry.text):
                found.offer(entry, value, entry.text, lines[index].place)


def months(lines, read, settings, limit, found):
    """"October 2025" alone on a line, with "31st: last day at work" or "31일에 마지막 출근" under it."""
    heads = [n for n, line in enumerate(lines) if n not in read and isinstance(line, Text) and (got := whole(line.text, settings))
             and got[2]["precision"] == "month"]
    if len(heads) < 2:
        return
    for index, stop in pairwise([*heads, len(lines)]):
        month = whole(lines[index].text, settings)[2]
        for n in range(index + 1, stop):
            line = lines[n]
            day = _DAY_START.match(line.text) if isinstance(line, Text) and n not in read else None
            if not day:
                continue
            number = int(day["d"] or day["k"])
            if not 1 <= number <= monthrange(*map(int, month["date_start"].split("-")[:2]))[1]:
                continue
            entry = line.part(day.end(), len(line.text))
            value = {"precision": "day", "date_start": f"{month['date_start'][:8]}{number:02d}", "date_text": f"{month['date_text']} {day[0].strip()}"}
            read.update((index, n))
            found.record = True
            found.claim(line, weak=True)
            if not ahead(value, limit) and not names_another_day(entry.text, settings, value) and words.happened(entry.text):
                found.offer(entry, value, entry.text, lines[index].place)


def _dated_end(line, settings):
    """(date, entry, place of the date) for "Skip hired (18 May 2024)" and, under a title with the year, "감자 심음 3.29"."""
    text = line.text.rstrip(" .")
    if len(text) > 200:
        return None
    if text.endswith((")", "]")):
        start = max(text.rfind("("), text.rfind("["))
        got = whole(text[start + 1:-1], settings) if start > 0 else None
        end = start
    elif settings.year:
        for at in [match.end() for match in re.finditer(r"\s+", text)][-4:]:
            got, start, end = whole(text[at:], replace(settings, short=True)), at, at
            if got:
                break
        else:
            return None
        if _HAS_YEAR.search(text[start:]):
            return None
    else:
        return None
    entry = text[:end].rstrip(" ,-–—:")
    if not got or not entry or _BEFORE_DATE.search(entry):
        return None
    first = re.match(r"\W*", entry).end()
    return got[2], line.part(first, len(entry)), line.part(start, len(text))


def listed(lines, titles, read, settings, limit, found):
    """List lines that carry their date at the start or the end. Two of them make a list. A single one must have a verb."""
    planned = words.to_come(" ".join(titles))
    rows = [(index, got) for index, line in enumerate(lines) if index not in read and isinstance(line, Text)
            and (got := dated_start(line, settings))]
    ends = [(index, got) for index, line in enumerate(lines) if index not in read and isinstance(line, Text)
            and not dated_start(line, settings) and (got := _dated_end(line, settings))]
    found.record |= len(rows) >= 2 or len(ends) >= 2
    for index, (value, entry, date_place) in rows + (ends if len(ends) >= 2 else []):
        if len(rows) < 2 and len(ends) < 2 and (value["precision"] != "day" or not words.happened(entry.text, strict=True)):
            continue
        if names_another_day(entry.text, settings, value):
            continue
        read.add(index)
        found.claim(lines[index], weak=True)  # what is planned or did not happen stays with the sentence readers
        if not planned and not ahead(value, limit) and words.happened(entry.text) and not words.signs(entry.text):
            found.offer(entry, value, entry.text, date_place.place)
            found.own.setdefault(entry.pk, set()).add(entry.start)
