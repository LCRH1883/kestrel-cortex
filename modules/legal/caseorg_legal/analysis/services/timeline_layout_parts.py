"""The lines and the tables of a stored reading, in reading order, each with its place in the source."""

import re
from bisect import bisect_left
from collections import Counter
from dataclasses import dataclass
from itertools import pairwise

from caseorg_core.documents.workbooks import MAX_CELLS, MAX_COLUMNS, MAX_ROWS

_WORD = re.compile(r"(?P<table>(?:[a-z]+:\w+\.)?(?:t\d+\.r\d+\.c\d+/)*t\d+)\.r(?P<row>\d+)\.c(?P<col>\d+)")
_TEXT = re.compile(r"L(?P<row>\d+)\.c(?P<col>\d+)")
_WEB = re.compile(r"(?P<table>.*table(?:\[\d+\])?)(?:/(?P<part>thead|tbody|tfoot)(?:\[(?P<group>\d+)\])?)?/tr(?:\[(?P<row>\d+)\])?/(?P<tag>t[dh])(?:\[(?P<col>\d+)\])?")
_PARTS = {"thead": 0, None: 1, "tbody": 1, "tfoot": 9}


@dataclass
class Text:
    """One line, paragraph or cell, with its place. ``text`` has the length of the source span, so offsets stay true."""

    text: str
    pk: int
    page: int | None
    key: str | None
    start: int
    end: int

    def part(self, start, end):
        return Text(self.text[start:end], self.pk, self.page, self.key, self.start + start, self.start + end)

    @property
    def place(self):
        return self.page, self.key, self.start, self.end


@dataclass
class Table:
    rows: list  # rows of Text or None for an empty cell
    # Only where the source distinguishes a true vertical span from an empty cell.
    covered: dict[tuple[int, int], Text] | None = None


def page_lines(block):
    """[(start, end, words)] for the lines of a PDF page. A word is [start, end, left, top, right, bottom], as fractions of the page."""
    words = sorted((w for w in block.words if len(w) == 6), key=lambda w: w[0])
    starts, lines, at = [w[0] for w in words], [], 0
    for raw in block.text.split("\n"):
        lines.append((at, at + len(raw), words[bisect_left(starts, at):bisect_left(starts, at + len(raw))]))
        at += len(raw) + 1
    return lines


def spaced(line, block, times):
    """True when two words of a line stand further apart than ``times`` its height, as the columns of a table do."""
    left, top, right, bottom = (block.geometry or {}).get("cropbox") or (0, 0, 595, 842)
    height = max((word[5] - word[3] for word in line), default=0) * ((bottom - top) or 1) / ((right - left) or 1)
    return any(after[2] - before[4] > times * height for before, after in pairwise(line))


def _cell(key, table, rows, heads):
    """(table, row, column) of a cell from its key in a Word file, a text file or a web page. ``rows``: the open table so far.

    ``heads`` counts the heading cells of each web table row, which are numbered apart from its other cells.
    """
    if match := _WORD.fullmatch(key or ""):
        return match["table"], int(match["row"]), int(match["col"])
    if match := _TEXT.fullmatch(key or ""):
        row = int(match["row"])
        same = table and table.startswith("L") and rows and row - max(rows) <= 2  # a line of dashes stands under the headings
        return table if same else f"L{row}", row, int(match["col"])
    if match := _WEB.fullmatch(key or ""):
        row = (_PARTS[match["part"]] * 100 + int(match["group"] or 1)) * 100_000 + int(match["row"] or 1)
        col = int(match["col"] or 1)
        if match["tag"] == "th":
            heads[match["table"], row] += 1
        else:
            col += heads[match["table"], row]
        return match["table"], row, col
    return None


def _lines(block):
    """The lines of a page, or a whole paragraph. ``block``: (pk, page, key, type, text)."""
    pk, page, key, _, text = block
    offset = 0
    for raw in text.splitlines(keepends=True):
        line = raw.strip()
        start = offset + len(raw) - len(raw.lstrip())
        offset += len(raw)
        if line:
            yield Text(line, pk, page, key, start, start + len(line))


def _html_position(place):
    if not isinstance(place, list) or len(place) != 4 or any(type(i) is not int or i < 1 for i in place):
        return None
    number, row, col, last = place
    if not row <= last <= MAX_ROWS or col > MAX_COLUMNS:
        return None
    return f"html:{number}", row, col, last


def _table(rows, spans):
    width = max(col for row in rows.values() for col in row)
    # Sparse and merged cells can be far apart. Never shift their columns to fill a gap.
    if width > MAX_COLUMNS or len(rows) * width > MAX_CELLS:
        return None
    covered = {} if spans is not None else None
    active = {}
    grid = []
    for r in sorted(rows):
        row = [rows[r].get(c) for c in range(1, width + 1)]
        if covered is not None:
            for col, cell in enumerate(row):
                if col in active and active[col][0] >= r:
                    if cell:
                        return None  # conflicting geometry
                    covered[len(grid), col] = active[col][1]
                if cell and (end := spans.get((r, col + 1), 0)) > r:
                    active[col] = (end, cell)
        grid.append(row)
    return Table(grid, covered)


def items(blocks, grids, html_cells=None):
    """Lines and tables in reading order. ``grids``: {block pk: [Table]} for pages whose tables were recovered."""
    out, name, rows, heads = [], None, {}, Counter()
    spans, conflict = None, False
    html_cells = html_cells or {}

    def close():
        nonlocal name, rows, spans, conflict
        if rows and not conflict and (grid := _table(rows, spans)):
            out.append(grid)
        name, rows, spans, conflict = None, {}, None, False

    for block in blocks:
        pk, page, key, kind, text = block
        cell = position = None
        if page is None and kind == "table_cell":
            if pk in html_cells:
                position = _html_position(html_cells[pk])
                if not position:
                    close()
                    continue  # text is searchable, but the source did not establish a column
                cell = position[:3]
            else:
                cell = _cell(key, name, rows, heads)
        if cell:
            table, row, col = cell
            if table != name:
                close()
                name = table
                spans = {} if position else None
            if col in rows.get(row, {}) or row < 1 or col < 1:
                conflict = True
                continue
            if position and position[3] > row:
                spans[row, col] = position[3]
            stripped = text.strip()
            start = len(text) - len(text.lstrip())
            rows.setdefault(row, {})[col] = Text(
                stripped.replace("\n", " "), pk, None, key, start, start + len(stripped))
            continue
        close()
        if kind in ("header", "footer", "footnote", "endnote", "comment"):
            continue
        tables = sorted(grids.get(pk, ()), key=_first)
        spans = [[(cell.start, cell.end) for row in table.rows for cell in row if cell] for table in tables]
        for line in _lines(block):
            while tables and spans[0] and min(a for a, _ in spans[0]) < line.end:
                out.append(tables.pop(0))
                spans.append(spans.pop(0))
            if not any(a < line.end and line.start < b for group in spans for a, b in group):
                out.append(line)
        out.extend(tables)
    close()
    return out


def heading_rows(keys):
    """How the keys of the first three rows start, for each table with a cell among ``keys``. Text files keep tables short."""
    starts = set()
    for key in keys:
        if match := _WORD.fullmatch(key or ""):
            starts |= {f"{match['table']}.r{row}.c" for row in (1, 2, 3)}
        elif match := _WEB.fullmatch(key or ""):
            starts |= {f"{match['table']}{part}/tr[{row}]/" for part in ("", "/thead", "/tbody") for row in (1, 2, 3)}
            starts |= {f"{match['table']}/thead/tr/"}
    return starts


def _first(table):
    return min((cell.start for row in table.rows for cell in row if cell), default=0)
