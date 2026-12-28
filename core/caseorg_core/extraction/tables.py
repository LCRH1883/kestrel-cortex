"""Recover grid rows from pinned readings without altering page text or reindexing it."""

import json
import os
import re
import subprocess
import sys
from bisect import bisect_right
from itertools import pairwise
from math import isfinite
from pathlib import Path

from openpyxl.utils import get_column_letter

from caseorg_core.platform import processes

from . import pdf, table_grid


def worksheet_rows(block):
    g = block.geometry
    cells = []
    for index, (start, end) in enumerate(g["cells"], 1):
        column = get_column_letter(index)
        meta = g["attributes"].get(column, {})
        cells.append({"value": block.text[start:end], "start": start, "end": end,
                      "address": f"{column}{g['row']}", **meta})
    yield str(g["sheet"]), f"s{g['sheet']}:r{g['row']}", cells


_FULL_PAGE = (0, 0, 1, 1)
_MAX_CELLS = 2500
PDF_TIMEOUT_S = 90


def _coordinate(n):
    return type(n) in (int, float) and 0 <= n <= 1


def validate_pdf_options(options):
    """Coordinates are absolute fractions of the displayed cropbox, even inside a crop."""
    if not isinstance(options, dict):
        raise ValueError("Expected table options")
    crop = options.get("crop", list(_FULL_PAGE))
    if (not isinstance(crop, list) or len(crop) != 4 or not all(map(_coordinate, crop))
            or crop[0] >= crop[2] or crop[1] >= crop[3]):
        raise ValueError("Expected left, top, right and bottom between 0 and 1")
    columns = options.get("columns", [])
    if not isinstance(columns, list) or len(columns) > 63 or not all(map(_coordinate, columns)):
        raise ValueError("Expected up to 63 column boundaries between 0 and 1")
    edges = [crop[0], *columns, crop[2]]
    if any(a >= b for a, b in pairwise(edges)):
        raise ValueError("Column boundaries must increase strictly inside the crop")


def _inside(word, box):
    _, _, left, top, right, bottom = word
    return box[0] <= (left + right) / 2 < box[2] and box[1] <= (top + bottom) / 2 < box[3]


def _cell(box, block, words, row_span=1, column_span=1):
    cell = {"value": "", "box": list(box), "row_span": row_span, "column_span": column_span}
    if not words:
        return cell
    # Membership uses the centre of a word. Highlight a divider that cuts through
    # the word so a reviewer can move it without losing the original offsets.
    if any(left < box[0] or right > box[2] for _, _, left, _, right, _ in words):
        cell["crosses_boundary"] = True
    start, end = words[0][0], words[-1][1]
    # A wrapped cell can interleave another column. Never cite through that column.
    if all(not block.text[a[1]:b[0]].strip() for a, b in pairwise(words)):
        cell.update(start=start, end=end, value=block.text[start:end])
    else:
        cell.update(word_spans=[[a, b] for a, b, *_ in words],
                    value=" ".join(block.text[a:b] for a, b, *_ in words))
    return cell


def _ruled_rows(block, boxes, words, remaining):
    xs = sorted({x for box in boxes for x in (box[0], box[2])})
    ys = sorted({y for box in boxes for y in (box[1], box[3])})
    if (len(xs) - 1) * (len(ys) - 1) > remaining:
        raise ValueError("Too many cells")
    xi, yi = {x: i for i, x in enumerate(xs)}, {y: i for i, y in enumerate(ys)}
    # Index the elementary grid slots, including those covered by merged cells.
    # Each word goes to one owning cell without scanning every word per cell.
    owners = {}
    selected = {box: [] for box in boxes}
    for box in boxes:
        x, y, right, bottom = box
        for i in range(xi[x], xi[right]):
            for j in range(yi[y], yi[bottom]):
                if (i, j) in owners:
                    raise ValueError("Overlapping table cells")
                owners[i, j] = box
    outside = []
    for word in words:
        _, _, left, top, right, bottom = word
        slot = bisect_right(xs, (left + right) / 2) - 1, bisect_right(ys, (top + bottom) / 2) - 1
        box = owners.get(slot)
        if box is None:
            outside.append(word)
        else:
            selected[box].append(word)
    rows = [[{"value": ""} for _ in xs[1:]] for _ in ys[1:]]
    for box, contents in selected.items():
        x, y, right, bottom = box
        rows[yi[y]][xi[x]] = _cell(box, block, contents, yi[bottom] - yi[y], xi[right] - xi[x])
    return rows, outside


def _lines(block, words):
    """Retain the reading's line breaks, including for OCR words."""
    lines = []
    previous = 0
    for word in words:
        if not lines or "\n" in block.text[previous:word[0]]:
            lines.append([])
        lines[-1].append(word)
        previous = word[1]
    return lines


def _bounds(line):
    return min(w[3] for w in line), max(w[5] for w in line)


def _statement_header(block, line):
    words = [block.text[word[0]:word[1]].casefold() for word in line]
    if len(words) == 4 and words[:2] == ["date", "description"] and {w.rstrip("s") for w in words[2:]} == {
        "debit", "credit",
    }:
        return line
    return None


def _statement_continues(block, line, header):
    if header is None or len(line) < 3 or abs(line[0][2] - header[0][2]) > 0.015:
        return False
    date = block.text[line[0][0]:line[0][1]]
    if not re.fullmatch(r"[0-9]{1,4}[-/][0-9]{1,2}(?:[-/][0-9]{1,4})?", date):
        return False
    last = line[-1]
    amount = block.text[last[0]:last[1]]
    return re.fullmatch(r"[+−-]?[$€£₩]?[0-9][0-9.,]*", amount) is not None and any(
        min(abs(last[2] - column[2]), abs(last[4] - column[4])) <= 0.015 for column in header[2:]
    )


def _regions(block, lines):
    """Split text tables at vertical gaps such as titles, footers and ruled tables."""
    region = []
    header = None
    for line in lines:
        new_header = _statement_header(block, line)
        if region:
            top, bottom = _bounds(line)
            prev = region[-1]
            prev_top, prev_bottom = _bounds(prev)
            # Removing a neighbouring ruled table can leave vertical gaps in
            # a second grid. Bridge those only with corresponding outer columns.
            aligned = (min(len(prev), len(line)) >= 2 and abs(prev[0][2] - line[0][2]) <= 0.015
                       and abs(prev[-1][2] - line[-1][2]) <= 0.015)
            # A separately labelled debit/credit grid can follow a tighter
            # check register, and its dated rows may be spaced around memos.
            # Extend across a larger gap only when the next row aligns to it.
            gap_ratio = 8 if _statement_continues(block, line, header) else (4 if aligned else 2)
            if new_header or top - prev_bottom > gap_ratio * max(bottom - top, prev_bottom - prev_top):
                yield region
                region = []
                header = None
        if new_header:
            header = new_header
        region.append(line)
    if region:
        yield region


def _columns(lines, aspect):
    """Find repeated groups of aligned text, preserving sparse and right-aligned columns."""
    groups = []
    aligned_starts = set()
    for line in lines:
        top, bottom = _bounds(line)
        height = (bottom - top) * aspect
        cells = []
        for _, _, x0, _, x1, _ in line:
            # A right-aligned amount and the following currency can be closer
            # than two millimetres. A repeated column start justifies a smaller
            # gap here without splitting ordinary multi-word headings.
            gap = height * (0.35 if round(x0, 4) in aligned_starts else 0.65)
            if cells and x0 - cells[-1][1] <= gap:
                cells[-1][1] = max(x1, cells[-1][1])
            else:
                cells.append([x0, x1])
        if len(cells) > 1:
            groups.append(cells)
            aligned_starts.update(round(x, 4) for x, _ in cells)
    # Compare early candidates by the number of later cells supporting
    # their layout. A banner with no support must not suppress a heading
    # of the same width. Bound the search even on dense, irregular pages.
    width, best, columns = 1, 0, []
    for i, row in enumerate(groups[:-1][:64]):
        if len(row) <= width:
            continue
        if len(row) > 64:
            raise ValueError("Too many columns")
        score, candidate = _fit_columns(groups, i)
        if score > best:
            width, best, columns = len(row), score, candidate
    return columns


def _fit_columns(groups, first):
    anchors = groups[first]
    starts = [a for a, _ in anchors]
    limits = [cell.copy() for cell in anchors]
    score = 0
    for row in groups[first + 1:]:
        if len(row) > len(anchors):
            continue
        occupied = set()
        matched = False
        assignments = []
        for x0, x1 in row:
            # A short right-aligned value can sit immediately before the next
            # left-aligned heading. Never give it to that nearer blank column.
            i = max(0, bisect_right(starts, x1) - 1)
            a, b = anchors[i]
            matched |= min(abs(x0 - a), abs(x1 - b)) <= 0.015
            occupied.add(i)
            assignments.append((i, x0, x1))
        if matched and len(occupied) >= 2:
            score += len(occupied)
            for i, x0, x1 in assignments:
                limits[i][0] = min(limits[i][0], x0)
                limits[i][1] = max(limits[i][1], x1)
    columns = []
    for i, (a, b) in enumerate(pairwise(limits)):
        if a[1] >= b[0]:
            a, b = anchors[i:i+2]
        columns.append((a[1] + b[0]) / 2)
    return score, columns


def _text_rows(block, lines, crop, columns, remaining):
    edges = [crop[0], *columns, crop[2]]
    if len(lines) * (len(edges) - 1) > remaining:
        raise ValueError("Too many cells")
    rows = []
    for line in lines:
        top, bottom = _bounds(line)
        row = []
        for left, right in pairwise(edges):
            box = (left, max(top, crop[1]), right, min(bottom, crop[3]))
            row.append(_cell(box, block, [w for w in line if _inside(w, box)]))
        rows.append(row)
    return rows


def _check_reading(cropbox, rotation, block):
    if len(block.words) > 5000:
        raise ValueError("Page too complex")
    if (cropbox != block.geometry.get("cropbox") or rotation != block.rotation
            or cropbox[0] >= cropbox[2] or cropbox[1] >= cropbox[3]):
        raise ValueError("Reading geometry does not match the displayed page")
    previous = 0
    for start, end, left, top, right, bottom in block.words:
        if type(start) is not int or type(end) is not int or not previous <= start < end <= len(block.text):
            raise ValueError("Invalid word offsets")
        # Text outside the cropbox may legitimately have coordinates outside 0..1.
        if not all(map(isfinite, (left, top, right, bottom))) or left > right or top > bottom:
            raise ValueError("Invalid word box")
        previous = end


def _grids(block, options, ruled, unassigned=None):
    crop = options.get("crop", _FULL_PAGE)
    columns = options.get("columns")
    words = [w for w in block.words if _inside(w, crop)]
    remaining = _MAX_CELLS
    if columns:
        yield _text_rows(block, _lines(block, words), crop, columns, remaining)
        return
    # Detect whitespace tables only in the remaining text. A single page-wide
    # text grid would overlap every ruled table and hide adjacent tables.
    for boxes in ruled:
        rows, words = _ruled_rows(block, [tuple(box) for box in boxes], words, remaining)
        remaining -= len(rows) * len(rows[0])
        yield rows
    left, top, right, bottom = block.geometry["cropbox"]
    for region in _regions(block, _lines(block, words)):
        columns = _columns(region, (bottom - top) / (right - left))
        if columns:
            rows = _text_rows(block, region, crop, columns, remaining)
            remaining -= len(rows) * len(rows[0])
            yield rows
        elif unassigned is not None:
            unassigned.extend(region)


def _page_rows(block, options, ruled, include_context):
    """Keep table identities stable when adding nearby text to the review sample."""
    unassigned = [] if include_context else None
    rows = []
    for i, grid in enumerate(_grids(block, options, ruled, unassigned), 1):
        key = f"p{block.page}:t{i}"
        for n, cells in enumerate(grid, 1):
            if any(c["value"] for c in cells):
                rows.append((block, key, f"{key}:r{n}", cells))
    if include_context:
        bottom = max((c["box"][3] for *_, cells in rows for c in cells if "box" in c), default=None)
        key = f"p{block.page}:text"
        for n, line in enumerate(unassigned, 1):
            top, base = _bounds(line)
            box = (min(w[2] for w in line), top, max(w[4] for w in line), base)
            cell = _cell(box, block, line)
            cell["page_context"] = "below" if bottom is not None and top >= bottom else "outside"
            rows.append((block, key, f"{key}:r{n}", [cell]))
        rows.sort(key=lambda row: min(c["box"][1] for c in row[3] if "box" in c))
    yield from rows


def _local_grids(blob, pages, crop, manual):
    pdf.verify_original(blob.path, blob.sha256)
    yield from table_grid.grids(blob.path, pages, crop, manual)
    pdf.verify_original(blob.path, blob.sha256, "after")


def _timed_grids(blob, pages, crop, manual):
    if len(pages) > 5:
        raise ValueError("Expected at most five pages in a batch")
    # No database credentials, case identifiers, source text or file paths in argv.
    request = [str(blob.path), blob.sha256, pages, crop, manual]
    try:
        proc = processes.run(
            [sys.executable, "-I", "-B", str(Path(table_grid.__file__).resolve())],
            input=json.dumps(request).encode(), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            timeout=PDF_TIMEOUT_S, env={k: os.environ[k] for k in ("SYSTEMROOT", "WINDIR") if k in os.environ},
        )
    except subprocess.TimeoutExpired:
        raise TimeoutError("Table extraction timed out") from None
    if proc.returncode:
        raise ValueError("Table extraction failed")
    result = json.loads(proc.stdout)
    if result == "missing":
        raise FileNotFoundError("Source unavailable")
    if result == "io":
        raise OSError("Source unreadable")
    if result in ("before", "after"):
        raise pdf.StepFailed("verify", "Displayed file does not match its recorded hash", needs_review=True)
    if not isinstance(result, list):
        raise ValueError("Table extraction failed")
    return result


def _pdf_rows(run, blocks, options, inspect, include_context=False):
    options = {} if options is None else options
    validate_pdf_options(options)
    by_page = {}
    for block in blocks:
        if getattr(block, "run_id", None) != getattr(run, "pk", None):
            raise ValueError("Page belongs to a different reading")
        if type(block.page) is not int or block.page < 1 or block.page in by_page:
            raise ValueError("Duplicate or invalid page")
        by_page[block.page] = block
    if not by_page:
        return
    blob = run.rendition.blob if run.rendition_id else run.version.blob
    crop = options.get("crop", _FULL_PAGE)
    for number, cropbox, rotation, ruled in inspect(blob, list(by_page), crop, bool(options.get("columns"))):
        block = by_page.pop(number)
        _check_reading(cropbox, rotation, block)
        yield from _page_rows(block, options, ruled, include_context)
    if by_page:
        raise ValueError("Missing page")


def pdf_rows(run, blocks, *, options=None):
    yield from _pdf_rows(run, blocks, options, _local_grids)


def timed_pdf_rows(run, blocks, *, options=None, include_context=False):
    """Process a worker batch with a hard timeout covering PDF parsing and both hash checks."""
    yield from _pdf_rows(run, blocks, options, _timed_grids, include_context)
