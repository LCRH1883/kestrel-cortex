"""Tables with a date column in Word files and PDFs: visit logs, registers, delivery sheets, order lists."""

import logging
import re
from dataclasses import replace
from itertools import pairwise

from . import timeline_layout_words as words
from . import timeline_states
from .timeline_layout_dates import clock, leading, settle, whole
from .timeline_layout_found import ahead
from .timeline_layout_parts import Table, Text, page_lines, spaced

logger = logging.getLogger(__name__)
PAGES_AT_ONCE = 5
_TWO_WAYS = re.compile(r"\d{1,2}[/.-]\d{1,2}[/.-]\d{4}")
_TOTAL = re.compile(
    r"\W*(?:sub-?|grand\s+|page\s+)?total\b|\W*(?:opening\s+|closing\s+)?balance(?:\s+(?:brought|carried)|\W*$)|\W*(?:합계|소계|총계|이월|전월\s*이월)|.{0,12}잔액\W*$", re.I)
_SHORT_DAY = re.compile(r"\s*\d{1,2}[./]\s?\d{1,2}\.?(?:\s*\(?[월화수목금토일]\)?)?\s*")
_TOPIC = re.compile(r"\b(?:topic|theme|route|class|session|subject)\b|주제|노선|과목", re.I)  # what is on, not what happened
_TO_DO = re.compile(r"\s*(?:할\s*일|to\s*do|planned\s+work|tasks?\s+to\s+do)\s*", re.I)
_TBC = re.compile(r"\W*(?:tb[ac]|(?:still\s+)?to\s+be\s+\w+|미정)\b", re.I)
_ANY_DATE = re.compile(
    r"\d{4}|\d{1,2}[./-]\d{1,2}|\d{1,2}\s*월|\d{1,2}(?:st|nd|rd|th)?\s+[A-Z][a-z]{2}|[A-Z][a-z]{2,8}\s+\d{1,2}\b")


def _day(text, settings):
    """The date of a cell. "03/04/2025" that the document does not settle stays open, and the user is asked which day it is."""
    if found := whole(text, settings):
        return found
    open_day = {"precision": "unknown", "date_text": text.strip()}
    return (0, len(text), open_day) if _TWO_WAYS.fullmatch(text.strip()) and timeline_states.two_readings(open_day) else None


def _head(table, settings):
    """(headings, title, first data row). A first row with a date has no headings above it."""
    title = ""
    for index, row in enumerate(table.rows[:3]):
        cells = [cell for cell in row if cell]
        if any(_day(cell.text, settings) for cell in cells):
            return [""] * len(row), title, index
        if len(cells) == 1 and len(row) > 1:
            title += " " + cells[0].text
            continue
        if len(cells) >= 2:
            return [cell.text if cell else "" for cell in row], title, index + 1
    return None


def _short_columns(headings, rows, settings):
    """The columns of days written "4.3", which would be a number anywhere else."""
    return {col for col, heading in enumerate(headings) if settings.year and words.day_label(heading) in ("event", "done")
            and (cells := [row[col].text for row in rows if row[col]]) and all(_SHORT_DAY.fullmatch(text) for text in cells)}


def _date_columns(headings, rows, day):
    """{column: "event" or "done"} for the columns whose dates say when something happened."""
    columns, unknown = {}, []
    for col, heading in enumerate(headings):
        if not any(day(row, col) for row in rows):
            continue
        kind = words.day_label(heading)
        if re.search(r"반납\s*일자?$", heading) and any(re.search(r"반납.*(?:예정|약속|기한)", other) for other in headings):
            kind = "done"  # the day it was due back has its own column
        if kind in ("event", "done"):
            columns[col] = kind
        elif kind is None:
            unknown.append(col)
    if not columns and len(unknown) == 1:
        columns[unknown[0]] = "event"
    return columns


def _main_column(headings, rows, skip):
    """(column, is it named) of the column that says what happened: by its heading, or the one with the most to say."""
    def weight(col):
        return sum(len(row[col].text) for row in rows if row[col])

    def filled(col):
        return sum(row[col] is not None for row in rows)

    columns = [col for col, heading in enumerate(headings) if col not in skip and weight(col) and not words.NUMBERING.search(heading.strip())]
    most = max(map(filled, columns), default=0)
    for share, wanted in ((.75, words.TOLD_FIRST), (.75, words.TOLD), (0, words.TOLD_FIRST), (0, words.TOLD)):
        named = [col for col in columns if wanted.search(headings[col]) and not words.STATUS.search(headings[col]) and filled(col) >= share * most]
        if named:
            return max(named, key=weight), True
    others = [col for col in columns if not words.WHO.search(headings[col])
              and sum(any(c.isalpha() for c in row[col].text) for row in rows if row[col]) * 2 >= filled(col)]
    return (max(others, key=weight), len(others) == 1 and bool(headings[others[0]].strip()) and not _TOPIC.search(headings[others[0]])) if others else (None, False)


def _wording(row, main, headings, skip, done):
    """The entry first, then what the date column says about it, then the other cells of its row."""
    others = [f"{headings[col]}: {cell.text}" if headings[col] else cell.text for col, cell in enumerate(row)
              if cell and col != main and col not in skip and not words.NUMBERING.search(headings[col].strip())
              and any(c.isalnum() for c in cell.text) and len(cell.text) <= 80]
    return row[main].text + (f": {done}" if done else "") + (f" ({'; '.join(others)})" if others else "")


def _merge_wrapped(rows, date_columns):
    """A row with one cell that goes on in lower case is the rest of the row above it."""
    out = []
    for row in rows:
        filled = [col for col, cell in enumerate(row) if cell]
        if out and len(filled) == 1 and filled[0] not in date_columns and len(row) > 2:
            above, cell = out[-1][filled[0]], row[filled[0]]
            if above and re.match(r"[a-z]", cell.text):
                out[-1][filled[0]] = replace(above, text=f"{above.text} {cell.text}")
                continue
        out.append(list(row))
    return out


def _says(row, main, headings, skip, named, *, done=False):
    """True when the row reports something: it is not empty, not a total, not planned, and not called off in another cell."""
    if main is None or row[main] is None or any(cell and _TOTAL.match(cell.text) for cell in row):
        return False
    finished = False
    for col, cell in enumerate(row):
        if cell and col != main and col not in skip:
            if _TBC.match(cell.text) or not words.WHO.search(headings[col]) and words.called_off(cell.text, done=done):
                return False
            finished |= bool(words.STATUS.search(headings[col]) and words.finished(cell.text))
    text = row[main].text
    if finished:
        return True
    return words.happened(text) and (named or words.happened(text, strict=True) or len(text.split()) >= 3)


def _time(row, times):
    return next((got[1] for col in times if row[col] and (got := clock(row[col].text))), None)


def read(table, titles, settings, limit, found):
    """Offer the dated rows of one table. Returns True when it is a table with dates, whatever was offered."""
    head = _head(table, settings)
    if head is None or len(table.rows) < 2:
        return False
    headings, own_title, first = head
    texts = [cell.text for row in table.rows for cell in row if cell]
    if own_title and settings.year is None:
        settings = replace(settings, year=settle(texts, [own_title]).year)
    body = table.rows[first:]
    if table.covered:
        # A spanned date belongs to each covered row. Keep the original Text for its citation.
        # A merged description must not manufacture a second event.
        body = [list(row) for row in body]
        for (index, col), origin in table.covered.items():
            if index >= first and _day(origin.text, settings):
                body[index - first][col] = origin
    short = _short_columns(headings, body, settings)
    in_short = replace(settings, short=True)

    def day(row, col):
        return _day(row[col].text, in_short if col in short else settings) if row[col] else None

    all_dates = {col for col in range(len(headings)) if any(day(row, col) for row in body)}
    if not all_dates and not any(leading(text, settings) for text in texts):
        return False
    found.record = True
    for row in table.rows:
        for col, cell in enumerate(row):
            if cell and (day(row, col) or not words.happened(cell.text, strict=True)):
                found.claim(cell, weak=not day(row, col))
    columns = _date_columns(headings, body, day)
    if not columns or words.to_come(" ".join([*titles, own_title])) or any(_TO_DO.fullmatch(heading) for heading in headings):
        return True
    if table.covered is None:
        body = _merge_wrapped(body, columns)
    times = [col for col, heading in enumerate(headings) if words.TIME_HEADING.search(heading) and col not in all_dates]
    skip = all_dates | set(times)
    main, named = _main_column(headings, [row for row in body if any(day(row, col) for col in columns)], skip)
    # Intake and closure bound a job. Neither establishes when the work was done.
    if main is not None and re.fullmatch(r"action taken|work performed|조치\s*내용|작업\s*내용", headings[main].strip(), re.I):
        columns = {col: kind for col, kind in columns.items()
                   if not re.fullmatch(r"(?:date )?(?:received|closed)|접수일|종결일", headings[col].strip(), re.I)}
    leads = next((col for col, heading in enumerate(headings) if not words.NUMBERING.search(heading.strip())), 0)
    last = None
    for row in body:
        for col, kind in columns.items():
            got = day(row, col)
            if got:
                last = got[2], row[col].place
            elif table.covered is not None or row[col] or len(columns) > 1 or col != leads or last is None:
                last = None if row[col] else last  # only a day written first in its row holds for the rows below it
                continue
            value, place = last
            if main is not None and row[main] is None and kind == "done" and len(columns) == 1:
                # "Rent for May | 4 May | (no note)": the row is told by its other named cell.
                other = next((n for n, cell in enumerate(row) if cell and n not in skip and not words.WHO.search(headings[n])
                              and not words.NUMBERING.search(headings[n].strip()) and words.happened(cell.text)), None)
                if other is not None and _says(row, other, headings, skip, True, done=True):
                    found.offer(row[other], value, _wording(row, other, headings, skip, headings[col]), place)
                continue
            if ahead(value, limit) or not _says(row, main, headings, skip, named or kind == "done", done=kind == "done"):
                continue
            time = _time(row, times)
            written = {**value, "time": time} if time and value["precision"] == "day" and not value.get("date_end") else value
            done = headings[col] if kind == "done" else ""
            found.offer(row[main], written, _wording(row, main, headings, skip, done.lower() if done.isascii() else done), place)
    return True


def read_under(table, under, settings, limit, found, *, alone):
    """Offer the rows of a table without dates that stands under a date heading. ``alone``: then its rows must have a time."""
    head = _head(table, settings)
    if head is None or len(table.rows) < 2 or any(leading(cell.text, settings) for row in table.rows for cell in row if cell):
        return False
    headings, _, first = head
    body, (value, place) = table.rows[first:], under
    times = [col for col, heading in enumerate(headings) if words.TIME_HEADING.search(heading)]
    if alone and not any(_time(row, times) for row in body):
        return False
    main, named = _main_column(headings, body, set(times))
    for row in body:
        if _says(row, main, headings, set(times), named):
            time = _time(row, times)
            found.offer(row[main], {**value, "time": time} if time else value, _wording(row, main, headings, set(times), ""), place)
    return True


# ------------------------------------------------------------------ PDF pages


def looks_tabular(block):
    """True when lines of the page have wide gaps between their words, and some hold a date. Only then is the page opened."""
    wide = sum(spaced(line, block, 1.1) for _, _, line in page_lines(block))
    return wide >= 2 and bool(_ANY_DATE.search(block.text))


def _cell(block, cell):
    text = " ".join((cell.get("value") or "").split())
    if not text:
        return None
    if "start" in cell:
        start, end = cell["start"], cell["end"]
    else:
        # The cell is wrapped beside another one. Cite its first line, which stands alone in the page text.
        spans = cell.get("word_spans") or []
        if not spans:
            return None
        start, end = spans[0]
        for before, after in pairwise(spans):
            if block.text[before[1]:after[0]].strip() or "\n" in block.text[before[1]:after[0]]:
                break
            end = after[1]
    return Text(text, block.pk, block.page, None, start, end)


def grids(reading, blocks):
    """{block pk: [Table]} for the PDF pages that hold a table with dates. A page that cannot be read has none."""
    from caseorg_core.extraction.tables import timed_pdf_rows

    pages = [block for block in blocks if block.page is not None and block.words and looks_tabular(block)]
    out = {}
    for at in range(0, len(pages), PAGES_AT_ONCE):
        batch = pages[at:at + PAGES_AT_ONCE]
        try:
            rows = list(timed_pdf_rows(reading, batch))
        except Exception as error:  # noqa: BLE001 - the page is then read line by line
            logger.warning("No tables were read from %d pages (%s).", len(batch), type(error).__name__)
            continue
        tables = {}
        for block, key, _, cells in rows:
            tables.setdefault((block.pk, key), []).append([_cell(block, cell) for cell in cells])
        for (pk, _), found in tables.items():
            width = max(map(len, found))
            if width > 1 and len(found) > 1:
                out.setdefault(pk, []).append(Table([row + [None] * (width - len(row)) for row in found]))
    return out
