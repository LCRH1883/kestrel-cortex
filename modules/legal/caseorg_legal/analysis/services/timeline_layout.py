"""Dates that stand in the layout of a document: a diary heading, the start of a list line, a table column, a labelled field.

The sentence readers need the day and the action in one sentence. In a log, a register or a form they are apart. This reads the
whole document once, finds which day governs which entry, and says so with two places in the source: the entry and its date.
Everything found is a suggestion for a person to accept. Nothing is filled in when the document does not settle the day.
"""

import re

from . import timeline_layout_days as days
from . import timeline_layout_tables as tables
from . import timeline_layout_words as words
from .timeline_dates import MONTH
from .timeline_layout_dates import clock, leading, settle, whole
from .timeline_layout_found import Found, ahead
from .timeline_layout_parts import Table, Text, items

TITLE_LINES = 3
_LABELLED = re.compile(r"\s*(?:[-–—•*·▪○※]\s+)?(?P<label>[^:：\d]{1,48}?(?:\([^)]{1,20}\))?)\s*[:：]\s*(?P<value>.*)", re.S)
_BARE_DATE_LABEL = re.compile(
    r"(?P<label>[^\d:：]{2,40}?)\s+(?:on\s+|the\s+)?(?=(?:[12]\d{3}\s*[-./년]|\d{1,2}(?:st|nd|rd|th)?[\s./-]))", re.I)
_MONTH_ALONE = re.compile(r"\W*(?:[12]\d{3}\s*년\s*\d{1,2}\s*월\s*분?|[A-Z][a-z]+\s+[12]\d{3})\W*")
_SENTENCE_WORD = re.compile(r"\b(?:the|a|an|he|she|i|we|they|it|you|was|were|not|never|no)\b", re.I)
_DELIVERED = re.compile(r"\W*(?:delivery\s+date|(?:배송|배달)일자?)\W*", re.I)
_PAYMENT = re.compile(r"\b(?:paid|payment|received|cash)\b|입금|지급|수령|결제|납부", re.I)
_ENDS_IN_MONTH = re.compile(rf"[-–—,(]\s*(?:{MONTH}\s+[12]\d{{3}}|[12]\d{{3}}\s*년\s*\d{{1,2}}\s*월)\W*$", re.I)
_NUMBERED = re.compile(r"\s*\(?\d{1,2}[.)]\s+(?=\S)")
_PLAIN_LABEL = re.compile(r"\W*(?:date|day|when|on|날짜|일자|일시|언제|date\s+and\s+time)\W*", re.I)


def _labelled(line):
    match = _LABELLED.fullmatch(line.text)
    return match if match and sum(c.isalpha() for c in match["label"]) >= 2 and len(match["label"].split()) <= 7 else None


# ------------------------------------------------------------------ labelled fields


def _date_field(line, settings):
    """(label, date) for "Inspected on: 26 March 2025", "정비일 2025.10.01" and "Work carried out 9 April 2025"."""
    match = _labelled(line)
    if match:
        got = whole(match["value"], settings) if match["value"].strip() else None
        if got:
            return match["label"], got[2]
        starts = leading(match["value"], settings)
        if starts and starts[2].get("date_end") and words.STAY.search(match["label"]):
            return match["label"], starts[2]  # "입원기간: 2025년 3월 19일 ~ 3월 26일 (8일간)"
        short = starts and words.day_label(match["label"]) == "not" and not words.happened(match["value"][starts[1]:], strict=True)
        return (match["label"], None) if short else None
    bare = _BARE_DATE_LABEL.match(line.text)
    if bare and (len(bare["label"].split()) > 4 or line.text.endswith(".") or _SENTENCE_WORD.search(bare["label"])):
        return None
    if bare and (got := leading(line.text[bare.end():], settings)):
        if words.day_label(bare["label"]) in ("event", "done") and not line.text[bare.end() + got[1]:].strip(" .,/()"):
            return bare["label"], got[2]
    return None


def _groups(lines, read, settings, found):
    """(date fields, other fields, tables) of a form. A date label that comes back, as in "Session 2, Held:", starts the next part."""
    fields = [(n, line, _labelled(line), _date_field(line, settings)) for n, line in enumerate(lines) if n not in read and isinstance(line, Text)]
    dated = {" ".join(got[0].casefold().split()) for _, _, _, got in fields if got and got[1]}
    groups, seen = [([], [], [])], set()
    for n, line, match, got in fields:
        label = " ".join((got[0] if got else match["label"] if match else "").casefold().split())
        if label in dated:
            if label in seen:
                groups.append(([], [], []))
                seen = set()
            seen.add(label)
        if got:
            read.add(n)
            found.claim(line)
            if got[1]:
                groups[-1][0].append((line, *got))
        elif match and match["value"].strip():
            groups[-1][1].append((match["label"].strip(" -•*"), line.part(match.start("value"), len(line.text))))
    groups[-1][2].extend(line for line in lines if isinstance(line, Table))
    return groups, sum(bool(match) for _, _, match, _ in fields)


_PAID = re.compile(r"(?:payment date|paid on|결제일|납부일)\s*[:：]\s*(.+)", re.I)
_AMOUNT = re.compile(r"(?:amount paid|결제\s*금액|납부\s*금액)\s*[:：]\s*[$£€₩]?\s*[\d,]+(?:\.\d{1,2})?\s*(?:원|CAD|USD)?", re.I)


def _receipt(lines, read, settings, limit, found):
    """Keep the payment amount as the quote and the immediately preceding date as its source."""
    for n, (heading, amount) in enumerate(zip(lines, lines[1:])):
        if n in read or n + 1 in read or not isinstance(heading, Text) or not isinstance(amount, Text):
            continue
        if not (match := _PAID.fullmatch(heading.text)) or not _AMOUNT.fullmatch(amount.text):
            continue
        got = whole(match[1], settings)
        if got and got[2]["precision"] == "day" and not got[2].get("date_end") and not ahead(got[2], limit):
            found.offer(amount, got[2], amount.text, heading.place)
            found.claim(heading)
            read.update((n, n + 1))


_MEETING_DATE = re.compile(r"^(?:meeting held on\s+|회의\s*일자\s*[:：]\s*)(.+)$", re.I)
_DECISION = re.compile(
    r"^(?:the )?(?:board|committee|council|members|chair|secretary|treasurer) "
    r"(?:approved|rejected|adopted|voted|resigned|appointed|elected|resolved)\b"
    r"|^(?:이사회|위원회|총무|의장|회장|회원들)(?:은|는|이|가)\s+.*(?:의결|승인|가결|부결|사임|선출|결의)했(?:다|습니다)[.!]?$", re.I)


def _meeting_decisions(lines, read, settings, limit, found):
    """Only contiguous decisions directly below an explicit meeting date."""
    for n, heading in enumerate(lines):
        if n in read or not isinstance(heading, Text) or not (match := _MEETING_DATE.fullmatch(heading.text)):
            continue
        got = whole(match[1], settings)
        if not got or got[2]["precision"] != "day" or got[2].get("date_end") or ahead(got[2], limit):
            continue
        for i in range(n + 1, len(lines)):
            line = lines[i]
            if i in read or not isinstance(line, Text) or not _DECISION.search(line.text):
                break
            if re.search(r"\b(?:previously|yesterday|last|earlier)\b|전날|어제|지난|이전", line.text, re.I):
                break
            if days.names_another_day(line.text, settings, got[2]) or not words.happened(line.text, strict=True):
                break
            found.offer(line, got[2], line.text, heading.place)
            found.claim(heading)
            read.update((n, i))


def _minutes(lines, dates, limit, found):
    """The numbered points under the date of a meeting."""
    held = [(line, value) for line, label, value in dates if words.day_label(label) == "event" and value["precision"] == "day"]
    points = [(line, match) for line in lines if isinstance(line, Text) and (match := _NUMBERED.match(line.text))]
    if len(held) != 1 or len(points) < 2 or ahead(held[0][1], limit):
        return
    for line, match in points:
        entry = line.part(match.end(), len(line.text))
        if words.happened(entry.text, strict=True) and not days.names_another_day(entry.text, None, held[0][1]):
            found.offer(entry, held[0][1], entry.text, held[0][0].place)


def _form(lines, titles, read, settings, limit, found):
    """Fields of a form, a receipt or an invoice. The day comes from one field and what happened from another.

    Returns True when the document is made of fields, filled in or not.
    """
    groups, fields = _groups(lines, read, settings, found)
    form = fields >= 3 and not any(isinstance(line, Text) and days.LETTER.search(line.text) for line in lines)
    found.record |= form and any(dates for dates, _, _ in groups)
    if form and len(groups) == 1 and words.MINUTES.search(" ".join(titles)):
        _minutes(lines, groups[0][0], limit, found)
    for dates, others, grids in groups:
        _part(dates, others, grids, settings, limit, found)
    return form


def _part(dates, others, grids, settings, limit, found):
    at = next((time[1] for label, value in others if words.TIME_HEADING.search(label) and (time := clock(value.text))), None)
    told = next((value for label, value in others if words.FORM_TOLD.search(label)), None)
    more = [value for label, value in others if words.FORM_ALSO.search(label) and sum(c.isalpha() for c in value.text) >= 2]
    also = next((value for value in more if words.happened(value.text, strict=True)), more[0] if more else None)
    fault = next((value for label, value in others if words.FAULT.search(label)), None)
    known = [(line, value) for line, label, value in dates if words.day_label(label) == "event" and value["precision"] == "day"]
    for _, value in others:
        if len(known) == 1 and words.SAME_DAY.match(value.text) and words.happened(value.text, strict=True) and not ahead(known[0][1], limit):
            found.offer(value, known[0][1], value.text, known[0][0].place)
    from_also = told is None
    if told is None:
        told = next((cell for table in grids if (cell := _only_told(table, settings))), None)
        from_also = told is None
    if told is None and also is not None and words.happened(also.text, strict=True) and len(also.text.split()) >= 3:
        told = also
    for line, label, value in dates:
        kind = words.day_label(label)
        if words.STAY.search(label) and value.get("date_end") and not ahead(value, limit):
            found.offer(line, value, line.text)
            continue
        if fault is not None and words.FAULT_DAY.search(label) and kind in ("event", "done") and value["precision"] == "day" and not ahead(value, limit):
            found.offer(fault, value, f"{fault.text} ({' '.join(label.split())})", line.place)
            fault = None
            continue
        if kind not in ("event", "done") or ahead(value, limit) or value["precision"] != "day" or value.get("date_end"):
            continue
        stem = re.sub(r"\b(?:date|day|on|of|the|when)\b|일자?$|날짜$|일시$", " ", label, flags=re.I).strip().casefold()
        same = next((value for name, value in others if len(stem) >= 2 and stem in name.casefold()
                     and words.TOLD_ABOUT.search(name) and words.happened(value.text)), None)
        if same is not None:
            found.offer(same, value, same.text, line.place)
            told = None if told is same else told
            continue
        plain = _PLAIN_LABEL.fullmatch(label) and told is also and told is not None  # "For: deposit paid on a blue car"
        about = None if _PAYMENT.search(label) or from_also and not plain and not words.EVENT_NOUN.search(label) and not _DELIVERED.fullmatch(label) else told
        more = [also.text] if also is not None and also is not about and len(also.text) <= 80 else []
        if about is not None:
            told = None  # the next date of this part is another event
            value = {**value, "time": at} if at and "time" not in value else value
            more = [*([" ".join(label.split())] if kind == "done" else []), *more]
            found.offer(about, value, about.text + (f" ({'; '.join(more)})" if more else ""), line.place)
        elif kind == "done" or not _PLAIN_LABEL.fullmatch(label):
            found.offer(line, value, line.text + (f" ({'; '.join(more)})" if more else ""))


def _titles(everything, settings):
    """The lines above the first table, date, entry or field."""
    titles = []
    for item in everything[:TITLE_LINES]:
        if isinstance(item, Table) or not _MONTH_ALONE.fullmatch(item.text) and not _ENDS_IN_MONTH.search(item.text) and (
                leading(item.text, settings) or _labelled(item) and (titles or _date_field(item, settings))):
            break
        titles.append(item.text)
    return titles + [item.text for item in everything if isinstance(item, Text) and _MONTH_ALONE.fullmatch(item.text)]


def _only_told(table, settings):
    """The first described item of a small table without dates, as on an invoice."""
    head = table.rows[0]
    if any(cell and leading(cell.text, settings) for row in table.rows for cell in row):
        return None
    column = next((n for n, cell in enumerate(head) if cell and words.TOLD.search(cell.text)), None)
    if column is None or not 2 <= len(table.rows) <= 12:
        return None
    return next((row[column] for row in table.rows[1:] if row[column] and words.happened(row[column].text)
                 and not re.match(r"\W*(?:sub-?)?total\b|\W*합계|\W*소계", row[column].text, re.I)), None)


def read(blocks, grids=None, *, limit=None, html_cells=None):
    """Read one document. ``blocks``: (pk, page, key, type, text) in order. ``limit``: no event is later than this day."""
    everything = items(blocks, grids or {}, html_cells)
    texts = [block[4] for block in blocks]
    titles = _titles(everything, settle(texts, ()))
    settings = settle(texts, titles)
    found, done, before = Found(), set(), []
    for index, item in enumerate(everything):
        if isinstance(item, Table):
            if tables.read(item, titles + before[-2:], settings, limit, found):
                done.add(index)
            before = []
        else:
            before.append(item.text)

    def under(table, day, *, alone):
        return tables.read_under(table, day, settings, limit, found, alone=alone)

    done |= days.diary(everything, titles, settings, limit, found, labelled=_labelled, read_table=under)
    days.years(everything, done, limit, found)
    days.months(everything, done, settings, limit, found)
    days.listed(everything, titles, done, settings, limit, found)
    _receipt(everything, done, settings, limit, found)
    _meeting_decisions(everything, done, settings, limit, found)
    form = _form(everything, titles, done, settings, limit, found)
    for item in everything:
        if isinstance(item, Text) and words.only_a_paper(item.text):
            found.claim(item, weak=True)
    if found.record or found.offers or form:
        for index, item in enumerate(everything):
            field = _labelled(item) if isinstance(item, Text) else None
            if field and leading(field["value"], settings) and words.day_label(field["label"]) in ("event", "done"):
                continue  # "Site visit: 6 May 2026. Weather dry."
            for text in [item] if isinstance(item, Text) else [cell for row in item.rows for cell in row if cell]:
                if index not in done and (words.names_a_paper(text.text, record=found.record or form) or found.record and not words.happened(text.text, strict=True)):
                    found.claim(text, weak=True)
    return found
