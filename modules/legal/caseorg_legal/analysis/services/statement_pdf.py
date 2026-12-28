"""Recover labelled columns from statement tables with only horizontal rules."""

import re
from bisect import bisect_left, bisect_right
from itertools import pairwise


_ISO_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_HEADER_END = ("date", "account", "amount", "balance")


def _lines(block, cell):
    """Read only the original word offsets within one pinned, contiguous cell."""
    if "start" not in cell or "end" not in cell or "page_context" in cell:
        return []
    first = bisect_left(block.words, cell["start"], key=lambda word: word[0])
    stop = bisect_left(block.words, cell["end"], key=lambda word: word[0])
    lines = []
    previous = cell["start"]
    for word in block.words[first:stop]:
        if not lines or "\n" in block.text[previous:word[0]]:
            lines.append([])
        lines[-1].append(word)
        previous = word[1]
    return lines


def _text(block, words):
    return [block.text[a:b].casefold() for a, b, *_ in words]


def _cell(block, words):
    if not words:
        return {"value": ""}
    start, end = words[0][0], words[-1][1]
    return {
        "value": block.text[start:end], "start": start, "end": end,
        "box": [min(w[2] for w in words), min(w[3] for w in words),
                max(w[4] for w in words), max(w[5] for w in words)],
    }


def _headers(block, lines, left, right):
    if not lines:
        return None
    last = lines[-1]
    words = _text(block, last)
    if len(words) != 5 or tuple(words[:1] + words[2:]) != _HEADER_END or words[1] not in {"details", "description"}:
        return None
    cuts = [word[2] for word in last[1:]]
    if not all(start < end for start, end in pairwise((left, *cuts, right))):
        return None
    # Both dates share the same x coordinate and are stacked above the column labels.
    date_words = [word for line in lines for word in line if word[4] <= cuts[0]][-4:]
    date_names = _text(block, date_words)
    if (len(date_names) != 4 or date_names[0] not in {"operation", "transaction"} or date_names[1] != "date"
            or date_names[2] not in {"booked", "posting"} or date_names[3] != "date"
            or date_words[-1] != last[0]):
        return None
    headings = [
        {**_cell(block, date_words[:2]), "statement_heading": "Transaction date"},
        {**_cell(block, date_words[2:]), "statement_heading": "Posting date"},
        *(_cell(block, [word]) for word in last[1:]),
    ]
    return cuts, headings


def _details(block, lines, cuts):
    if not lines:
        return None
    start, end, *_ = lines[0][0]
    if not _ISO_DATE.fullmatch(block.text[start:end]):
        return None
    groups = [[] for _ in range(len(cuts) + 1)]
    for word in lines[0]:
        left, right = word[2], word[4]
        column = bisect_right(cuts, (left + right) / 2)
        if bisect_right(cuts, left) != bisect_left(cuts, right):
            return None  # A divider intersects a word, so its amount column is uncertain.
        groups[column].append(word)
    dates, _, _, amount, balance = groups
    if len(dates) != 1 or len(amount) != 1 or len(balance) != 1:
        return None
    booked = []
    if len(lines) > 1:
        word = lines[1][0]
        if word[4] <= cuts[0] and _ISO_DATE.fullmatch(block.text[word[0]:word[1]]):
            booked.append(word)
    return [_cell(block, words) for words in (dates, booked, *groups[1:])]


def signed_statement_rows(rows):
    """Split stacked-date statement rows while preserving their page/table/row identity."""
    columns = {}
    for block, table, locator, cells in rows:
        if len(cells) == 1 and len(cells[0].get("box", [])) == 4:
            cell = cells[0]
            lines = _lines(block, cell)
            left, _, right, _ = cell["box"]
            heading = _headers(block, lines, left, right)
            if heading:
                columns[table], cells = heading
            elif table in columns:
                cells = _details(block, lines, columns[table]) or cells
        yield block, table, locator, cells
