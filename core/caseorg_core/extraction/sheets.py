"""Read visible spreadsheet rows as citable blocks. No formula evaluation or file writes."""

import codecs
import csv
import io
import re

from caseorg_core.documents.detect import MAX_CSV_BYTES, UnsupportedFile
from caseorg_core.documents.workbooks import MAX_CELLS, MAX_COLUMNS, MAX_ROWS

from . import markdown, pdf
from .xlsx_rows import HIDDEN_GROUPS, MAX_ROW_CHARS, add_row, read_xlsx

PIPELINE = "sheets-v3"
TIME_LIMIT = 120
DELIMITERS = (",", ";", "\t", "|")
ENCODINGS = ("utf-8", "utf-16", "cp949", "cp1252")
QUOTES = {"double": '"', "single": "'", "none": None}
DAY_MONTH = re.compile(r"([0-9]{1,2})([/.-])([0-9]{1,2})\2([0-9]{2}|[0-9]{4})")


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
        add_row(result, 1, "CSV", n, values, lines=lines)


def extract(src, sha256, work_dir, languages, *, kind, csv_options=None, include_hidden=()):
    pdf.verify_original(src, sha256)
    result = pdf.Extracted([], [], None, details={"characters": 0, "cells": 0}, pipeline=PIPELINE)
    try:
        if kind == "xlsx":
            read_xlsx(src, result, include_hidden, time_limit=TIME_LIMIT)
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
