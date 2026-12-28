"""Read visible Excel cells as rows. No formula evaluation, file writes or database models."""

from contextlib import ExitStack
from datetime import datetime
from time import monotonic
from typing import NamedTuple

import openpyxl
from openpyxl.utils import get_column_letter, range_boundaries

from caseorg_core.documents.errors import UnsupportedFile
from caseorg_core.documents.workbooks import MAX_CELLS, MAX_COLUMNS, MAX_ROWS, inspect_parts

from .sections import SectionText, StepFailed

TIME_LIMIT = 120
MAX_ROW_CHARS = 32_768
HIDDEN_GROUPS = frozenset(("rows", "columns", "sheets", "very_hidden"))


def add_row(result, sheet, title, number, values, *, lines=(None, None), metadata=None):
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
    result.sections.append(SectionText(
        key=f"s{sheet}:r{number}", type="sheet_row", text=text, heading_path=[title, f"Row {number}"],
        line_start=lines[0], line_end=lines[1],
        geometry={"sheet": sheet, "row": number, "cells": spans, "attributes": metadata or {}},
    ))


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


def read_xlsx(path, result, include=(), *, time_limit=TIME_LIMIT):
    if not set(include) <= HIDDEN_GROUPS:
        raise UnsupportedFile("Unsupported workbook visibility settings.")
    if not openpyxl.DEFUSEDXML:
        raise StepFailed("workbook", "The XML protection required for Excel is unavailable.")
    deadline = monotonic() + time_limit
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
                add_row(result, i, sheet.title, n, values, metadata=attributes)
