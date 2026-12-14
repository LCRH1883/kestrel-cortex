"""Read visible spreadsheet rows as citable blocks. No formula evaluation or file writes."""

import codecs
import csv
import io
import re
from contextlib import ExitStack
from datetime import datetime
from time import monotonic
from typing import NamedTuple

import openpyxl
from openpyxl.utils import get_column_letter, range_boundaries

from caseorg_core.documents.detect import MAX_CSV_BYTES, UnsupportedFile
from caseorg_core.documents.workbooks import MAX_CELLS, MAX_COLUMNS, MAX_ROWS, inspect_parts

from . import markdown, pdf

PIPELINE = "sheets-v3"
TIME_LIMIT = 120
MAX_ROW_CHARS = 32_768
DELIMITERS = (",", ";", "\t", "|")
ENCODINGS = ("utf-8", "utf-16", "cp949", "cp1252")
QUOTES = {"double": '"', "single": "'", "none": None}
HIDDEN_GROUPS = frozenset(("rows", "columns", "sheets", "very_hidden"))
DAY_MONTH = re.compile(r"([0-9]{1,2})([/.-])([0-9]{1,2})\2([0-9]{2}|[0-9]{4})")


def _add(result, sheet, title, number, values, *, lines=(None, None), metadata=None):
    if not any(values):
        return
    if len(values) > MAX_COLUMNS or len(result.sections) >= MAX_ROWS:
        raise UnsupportedFile("Spreadsheet exceeds the row or column limit.")
    text = "\t".join(values)
    if len(text) > MAX_ROW_CHARS or "\0" in text:
        raise UnsupportedFile("Invalid or oversized spreadsheet row.")
    details = result.details
    details["characters"] += len(text)
    details["cells"] += len(values)
    if details["characters"] > 4_000_000 or details["cells"] > MAX_CELLS:
        raise UnsupportedFile("Spreadsheet exceeds the character or cell limit.")
    spans, offset = [], 0
    for value in values:
        spans.append([offset, offset + len(value)])
        offset += len(value) + 1
    result.sections.append(pdf.SectionText(
        key=f"s{sheet}:r{number}", type="sheet_row", text=text, heading_path=[title, f"Row {number}"],
        line_start=lines[0], line_end=lines[1],
        geometry={"sheet": sheet, "row": number, "cells": spans, "attributes": metadata or {}},
    ))


def csv_options(value=None):
    """Accept only known encodings, single separators and quoting conventions."""
    if value is None:
        value = {}
    if not isinstance(value, dict) or set(value) - {"encoding", "delimiter", "quoting"}:
        raise ValueError("Unsupported CSV options.")
    encoding = value.get("encoding", "auto")
    delimiter = value.get("delimiter", "auto")
    if encoding not in ("auto", *ENCODINGS) or delimiter not in ("auto", *DELIMITERS):
        raise ValueError("Select a supported CSV encoding and delimiter.")
    quoting = value.get("quoting", "double")
    if not isinstance(quoting, str) or quoting not in QUOTES:
        raise ValueError("Select a supported CSV quoting style.")
    # Keep the canonical default unchanged for earlier readings and signed previews.
    options = {"encoding": encoding, "delimiter": delimiter}
    if quoting != "double":
        options["quoting"] = quoting
    return options


def _csv_source(path, options):
    options = csv_options(options)
    with path.open("rb") as stream:
        raw = stream.read(MAX_CSV_BYTES + 1)
    if len(raw) > MAX_CSV_BYTES:
        raise ValueError("CSV exceeds the 8 MiB limit.")
    encoding = options["encoding"]
    bom = raw.startswith((codecs.BOM_UTF8, codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE))
    try:
        if encoding == "auto":
            text, facts = markdown.decode(raw)
            # The shared decoder substitutes undecodable bytes for prose. Require
            # strict decoding for evidence, allowing genuine U+FFFD in the source.
            if "\ufffd" in text:
                raw.decode(facts["encoding"])
        else:
            if encoding == "utf-16" and not raw.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
                raise ValueError("UTF-16 CSV files require a byte order mark.")
            text = raw.decode("utf-8-sig" if encoding == "utf-8" else encoding)
            facts = {"encoding": encoding}
    except UnicodeError as exc:
        raise ValueError("Cannot decode this CSV. Check the selected encoding.") from exc
    if "\0" in text:
        raise ValueError("Cannot decode this CSV reliably. Check the selected encoding.")
    delimiter = options["delimiter"]
    if delimiter == "auto":
        try:
            delimiter = csv.Sniffer().sniff(text[:8192], delimiters="".join(DELIMITERS)).delimiter
        except csv.Error:
            # Ragged rows may defeat Sniffer. A unique separator in the header is
            # safer than assuming that punctuation in the amounts is the delimiter.
            header = text[:8192].splitlines()[:1]
            found = [d for d in DELIMITERS if header and d in header[0]]
            delimiter = found[0] if len(found) == 1 else ","
    quote = QUOTES[options.get("quoting", "double")]
    return _records(text, delimiter, quote), {
        **facts, "bom": bom, "delimiter": delimiter, "quotechar": quote, "csv_options": options,
    }


def _records(text, delimiter, quote):
    record_size = cells = 0

    def bounded_lines():
        # Limit input before csv.reader materializes a list of millions of empty
        # fields. Allow doubled quotes, quotes around fields and the final CRLF.
        nonlocal record_size
        for line in io.StringIO(text, newline=""):
            record_size += len(line)
            if record_size > 2 * (MAX_ROW_CHARS + MAX_COLUMNS + 1):
                raise ValueError("CSV record exceeds the row length limit.")
            yield line

    reader = csv.reader(bounded_lines(), delimiter=delimiter, quotechar=quote, strict=True)
    first = 1
    try:
        for n, values in enumerate(reader, 1):
            record_size = 0
            cells += len(values)
            if n > MAX_ROWS or len(values) > MAX_COLUMNS or cells > MAX_CELLS:
                raise ValueError("CSV exceeds the row, column or cell limit.")
            if sum(map(len, values)) + len(values) - 1 > MAX_ROW_CHARS:
                raise ValueError("CSV record exceeds the row length limit.")
            if any(values):
                yield n, values, (first, reader.line_num)
            first = reader.line_num + 1
    except csv.Error as exc:
        raise ValueError("Invalid CSV quoting or oversized field.") from exc


def _ambiguous_date(value):
    """Mark dates where swapping day and month gives another valid day. Never coerce the cell."""
    match = DAY_MONTH.fullmatch(value.strip())
    if not match or match[4] == "0000":
        return False
    first, second = int(match[1]), int(match[3])
    return first != second and 1 <= first <= 12 and 1 <= second <= 12


def csv_preview(path, options=None):
    """Preview only the first visible rows, using the same decoder and quoting as extraction."""
    reader, facts = _csv_source(path, options)
    rows, ranges, numbers, ambiguous_dates = [], [], [], []
    truncated = False
    for number, values, lines in reader:
        if len(rows) == 10:
            truncated = True
            break
        rows.append(values)
        ranges.append(lines)
        numbers.append(number)
        ambiguous_dates.append([i for i, value in enumerate(values, 1) if _ambiguous_date(value)])
    return {**facts, "rows": rows, "line_ranges": ranges, "record_numbers": numbers,
            "ambiguous_date_columns": ambiguous_dates, "truncated": truncated}


def _csv(path, result, options):
    reader, facts = _csv_source(path, options)
    result.details.update(facts)
    for n, values, lines in reader:
        _add(result, 1, "CSV", n, values, lines=lines)


def _display(value):
    if isinstance(value, datetime) and value.time() == datetime.min.time():
        return value.date().isoformat()
    return "" if value is None else str(value)


def _cell(cell, previous, numeric):
    """Keep the stored decimal spelling before openpyxl rounds it to binary floating point."""
    value = _display(cell.value)
    fmt = cell.number_format
    if len(fmt) > 256 or len(value) > MAX_ROW_CHARS:
        raise UnsupportedFile("Invalid cell size or number format.")
    attr = {"type": cell.data_type, "format": fmt}
    if cell.data_type == "f":
        if not isinstance(cell.value, str):
            raise UnsupportedFile("Unsupported array or data table formula.")
        cached = _display(previous.value)
        if previous.data_type == "n" and numeric is not None:
            cached = numeric
        if len(cached) > MAX_ROW_CHARS:
            raise UnsupportedFile("Invalid stored formula result.")
        attr.update(cached=cached, cache_state="error" if previous.data_type == "e"
                    else "unverified" if cached else "missing")
    elif numeric is not None:
        attr["raw"] = numeric
        if cell.data_type == "n":
            value = numeric
            if isinstance(cell.value, int) and set(fmt) == {"0"}:
                value = value.zfill(len(fmt))
    return value, attr


class _Merge(NamedTuple):
    bottom: int
    origin: tuple[int, int]
    address: str


def _merge_starts(ranges):
    """Index merged cells by their first row. Never expand a rectangle into a matrix."""
    starts = {}
    for address in ranges:
        left, top, right, bottom = range_boundaries(address)
        starts.setdefault(top, []).append((range(left, right + 1), _Merge(bottom, (top, left), address)))
    return starts


def _sheet_rows(sheet, cached, info, deadline, include):
    starts = _merge_starts(info.merged)
    active = {}  # At most one current or expired range per column.
    for n, (raw, saved) in enumerate(zip(sheet.rows, cached.rows, strict=True), 1):
        if monotonic() > deadline:
            raise UnsupportedFile("Workbook took too long to read.")
        for columns, merge in starts.get(n, ()):
            for j in columns:
                if j in active and active[j].bottom >= n:
                    raise UnsupportedFile("Overlapping merged cells require manual review.")
                active[j] = merge
        if n not in info.hidden_rows or "rows" in include:
            yield n, zip(raw, saved, strict=True), active


def _xlsx(path, result, include):
    if not set(include) <= HIDDEN_GROUPS:
        raise UnsupportedFile("Unsupported workbook visibility settings.")
    if not openpyxl.DEFUSEDXML:
        raise pdf.StepFailed("workbook", "The XML protection required for Excel is unavailable.")
    deadline = monotonic() + TIME_LIMIT
    metadata = inspect_parts(path, deadline)
    with ExitStack() as stack:
        def load(cached):
            stream = stack.enter_context(path.open("rb"))
            workbook = openpyxl.load_workbook(stream, read_only=True, data_only=cached, keep_links=False)
            stack.callback(workbook.close)
            return workbook

        book, cache = load(False), load(True)
        result.tool_versions["openpyxl"] = openpyxl.__version__
        result.details.update(epoch=book.epoch.isoformat(), hidden_sheets=0, hidden_rows=0, hidden_columns=0,
                              merged_ranges={}, hidden_locations={}, formulas=0, missing_formula_results=0,
                              error_cells=0, covered_cells=0, very_hidden_sheets=0, included_hidden=sorted(include))
        for i, (sheet, cached) in enumerate(zip(book.worksheets, cache.worksheets, strict=True), 1):
            # Package paths link the streaming sheet to the original XML independently of sheet order.
            info = metadata[sheet._worksheet_path]
            result.details["hidden_rows"] += len(info.hidden_rows)
            result.details["hidden_columns"] += len(info.hidden_columns)
            if info.hidden_rows or info.hidden_columns:
                result.details["hidden_locations"][str(i)] = {
                    "rows": sorted(info.hidden_rows), "columns": sorted(info.hidden_columns),
                }
            hidden_sheet = sheet.sheet_state != "visible"
            if hidden_sheet:
                result.details["hidden_sheets"] += 1
                result.details["hidden_locations"].setdefault(str(i), {})["state"] = sheet.sheet_state
                group = "very_hidden" if sheet.sheet_state == "veryHidden" else "sheets"
                if group == "very_hidden":
                    result.details["very_hidden_sheets"] += 1
                if group not in include:
                    continue
            result.details["merged_ranges"][str(i)] = info.merged
            sheet.reset_dimensions()
            cached.reset_dimensions()
            for n, cells, active in _sheet_rows(sheet, cached, info, deadline, include):
                values, attributes = [], {}
                for j, (cell, previous) in enumerate(cells, 1):
                    if (j in info.hidden_columns and "columns" not in include) or cell.value is None:
                        values.append("")
                        continue
                    merge = active.get(j)
                    if merge and n <= merge.bottom and (n, j) != merge.origin:
                        # A hand-edited archive can contain a value underneath a visible merged cell.
                        result.details["covered_cells"] += 1
                        values.append("")
                        continue
                    value, attr = _cell(cell, previous, info.numbers.get((n, j)))
                    if hidden_sheet or n in info.hidden_rows or j in info.hidden_columns:
                        attr["hidden"] = True
                    if merge and n <= merge.bottom:
                        attr["merged"] = merge.address
                    if cell.data_type == "f":
                        result.details["formulas"] += 1
                        if attr["cache_state"] == "missing":
                            result.details["missing_formula_results"] += 1
                    if cell.data_type == "e" or attr.get("cache_state") == "error":
                        result.details["error_cells"] += 1
                    attributes[get_column_letter(j)] = attr
                    values.append(value)
                _add(result, i, sheet.title, n, values, metadata=attributes)


def extract(src, sha256, work_dir, languages, *, kind, csv_options=None, include_hidden=()):
    pdf.verify_original(src, sha256)
    result = pdf.Extracted([], [], None, details={"characters": 0, "cells": 0}, pipeline=PIPELINE)
    try:
        if kind == "xlsx":
            _xlsx(src, result, include_hidden)
        elif kind == "csv":
            _csv(src, result, csv_options)
        else:
            raise UnsupportedFile("Unknown spreadsheet format.")
    except pdf.StepFailed:
        raise
    except UnsupportedFile as exc:
        raise pdf.StepFailed("spreadsheet", str(exc), needs_review=True) from exc
    except Exception as exc:
        raise pdf.StepFailed("spreadsheet", "Cannot read this spreadsheet safely. Check the format and size limits.",
                             needs_review=True) from exc
    pdf.verify_original(src, sha256, "after")
    return result
