"""Read a bounded comma-separated registry file without coercing identifiers, dates or cell contents."""

import csv
from dataclasses import dataclass
import hashlib
import io

from rest_framework.exceptions import ValidationError


MAX_CSV_BYTES = 8 * 1024 * 1024
MAX_ROWS = 25_000
MAX_COLS = 100
MAX_CELLS = 250_000
PREVIEW_ROWS = 5


@dataclass
class CsvTable:
    columns: list[str]
    rows: list[tuple[int, list[str]]]
    row_count: int
    sha256: str


def read_csv(upload, *, preview=False):
    raw = upload.read(MAX_CSV_BYTES + 1)
    upload.seek(0)
    if len(raw) > MAX_CSV_BYTES:
        raise ValidationError({"file": "Choose a CSV of up to 8 MiB."})
    if b"\x00" in raw:
        raise ValidationError({"file": "Choose a UTF-8 CSV without null bytes."})
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValidationError({"file": "Save the CSV using UTF-8 encoding."}) from exc
    reader = csv.reader(io.StringIO(text, newline=""), strict=True)
    try:
        columns = next(reader, [])
        if not 1 <= len(columns) <= MAX_COLS or any(not c.strip() or len(c) > 240 for c in columns):
            raise ValidationError({"file": "Include a header with 1–100 named columns of up to 240 characters."})
        rows, count = [], 0
        for number, values in enumerate(reader, start=2):
            if not values:
                continue
            if len(values) != len(columns):
                raise ValidationError({"file": f"CSV record {number} has {len(values)} columns. Expected {len(columns)}."})
            if any(len(value) > 16_384 for value in values):
                raise ValidationError({"file": f"A cell in CSV record {number} exceeds 16,384 characters."})
            count += 1
            if count > MAX_ROWS or count * len(columns) > MAX_CELLS:
                raise ValidationError({"file": "Choose a CSV with up to 25,000 records and 250,000 data cells."})
            if not preview or count <= PREVIEW_ROWS:
                rows.append((number, values))
    except csv.Error as exc:
        raise ValidationError({"file": f"Could not read the CSV near physical line {reader.line_num}: {exc}."}) from exc
    if not count:
        raise ValidationError({"file": "Include at least one data record after the header."})
    return CsvTable(columns, rows, count, hashlib.sha256(raw).hexdigest())
