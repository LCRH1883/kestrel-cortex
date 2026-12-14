"""Preflight OOXML packages before the streaming reader sees any worksheet."""

from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from math import isfinite
from time import monotonic
from zipfile import BadZipFile, ZipFile
from zlib import error as CompressionError

from defusedxml import ElementTree
from defusedxml.common import DefusedXmlException
from openpyxl.utils.cell import coordinate_to_tuple, range_boundaries

from .detect import UnsupportedFile

MAX_ROWS = 20_000
MAX_COLUMNS = 256
MAX_CELLS = 200_000
MAX_BYTES = 32 * 1024 * 1024
MAIN = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
WORKBOOK_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"
UNSAFE_TYPES = ("macroenabled", "vbaproject", "macrosheet", "externallink", "oleobject", "activex")


def check_package(path):
    """Small intake check. Deep inspection runs in the worker, never the request."""
    if path.stat().st_size > MAX_BYTES:
        raise UnsupportedFile("Workbook exceeds the 32 MiB limit.")
    try:
        with ZipFile(path) as archive:
            parts = archive.infolist()
            names = {p.filename for p in parts}
            if (len({name.casefold() for name in names}) != len(parts) or len(parts) > 1000
                    or sum(p.file_size for p in parts) > MAX_BYTES
                    or any(p.flag_bits & 1 or p.compress_type not in (0, 8) for p in parts)):
                raise UnsupportedFile("Workbook is encrypted, oversized or has unsupported parts.")
            if not {"xl/workbook.xml", "[Content_Types].xml"} <= names:
                raise UnsupportedFile("This is not an Excel workbook.")
            for p in parts:
                name = p.filename.lower()
                if (p.orig_filename != p.filename or "\\" in name or name.startswith("/")
                        or any(s in ("", ".", "..") for s in name.rstrip("/").split("/"))):
                    raise UnsupportedFile("Workbook has an invalid package member.")
                if (name.endswith(".bin") or name.startswith(("xl/externallinks/", "xl/embeddings/",
                                                              "xl/macrosheets/", "xl/activex/"))):
                    raise UnsupportedFile("Workbooks with macros, external data or embedded files are unsupported.")
            if archive.getinfo("[Content_Types].xml").file_size > 512 * 1024:
                raise UnsupportedFile("The workbook manifest is too large.")
            types = ElementTree.fromstring(archive.read("[Content_Types].xml"), forbid_dtd=True)
            workbook_types = [t.get("ContentType") for t in types if t.get("PartName") == "/xl/workbook.xml"]
            if workbook_types != [WORKBOOK_TYPE] or any(
                unsafe in t.get("ContentType", "").lower() for t in types for unsafe in UNSAFE_TYPES
            ):
                raise UnsupportedFile("Only macro-free .xlsx workbooks are supported.")
    except (BadZipFile, CompressionError, EOFError, DefusedXmlException, ElementTree.ParseError,
            RuntimeError, ValueError, LookupError) as exc:
        raise UnsupportedFile("Cannot open this workbook safely.") from exc


@dataclass
class SheetInfo:
    """The streaming openpyxl reader omits these fields or converts their precision."""

    hidden_rows: set[int] = field(default_factory=set)
    hidden_columns: set[int] = field(default_factory=set)
    merged: list[str] = field(default_factory=list)
    numbers: dict[tuple[int, int], str] = field(default_factory=dict)


def _inspect_relationship(node):
    mode = node.get("TargetMode", "Internal").lower()
    target = node.get("Target", "").strip()
    kind = node.get("Type", "").lower()
    if (mode != "internal" or ":" in target or target.startswith(("//", "\\"))
            or any(unsafe in kind for unsafe in UNSAFE_TYPES)):
        raise UnsupportedFile("External workbook references are unsupported.")


def _coordinates(node, expected_row, previous_col):
    row, col = coordinate_to_tuple(node.get("r", ""))
    # openpyxl streams rows by order. Reject ambiguous addresses rather than silently
    # mapping a value to another row (or past an explicit visibility boundary).
    if row != expected_row or not (previous_col < col <= MAX_COLUMNS):
        raise UnsupportedFile("Worksheet has inconsistent or out-of-bounds cell addresses.")
    return row, col


def _flag(node, name):
    value = node.get(name, "0").strip().lower()
    if value not in ("1", "0", "true", "false"):
        raise UnsupportedFile("Invalid visibility setting.")
    return value in ("1", "true")


def _hidden(node, dimension):
    size = float(node.get(dimension, "1"))
    if not isfinite(size) or size < 0:
        raise UnsupportedFile("Invalid worksheet dimensions.")
    return _flag(node, "hidden") or size == 0


def inspect_parts(path, deadline):
    """Bound the original package, including sparse or hidden content, before loading it."""
    check_package(path)
    locations = {}
    cells = styles = sheets = strings = rows = 0
    with ZipFile(path) as archive:
        for name in archive.namelist():
            if not name.lower().endswith((".xml", ".rels")):
                continue
            info = SheetInfo()
            previous_row = previous_col = 0
            parents = []
            with archive.open(name) as stream:
                parser = ElementTree.iterparse(stream, events=("start", "end"), forbid_dtd=True)
                for event, node in parser:
                    if monotonic() > deadline:
                        raise UnsupportedFile("Workbook took too long to inspect.")
                    tag = node.tag
                    if event == "end":
                        parents.pop()
                        if tag == MAIN + "c" and node.get("t", "n") == "n":
                            value = node.findtext(MAIN + "v")
                            if value:
                                if len(value) > 128:
                                    raise UnsupportedFile("Invalid numeric cell.")
                                try:
                                    number = Decimal(value)
                                except InvalidOperation as exc:
                                    raise UnsupportedFile("Invalid numeric cell.") from exc
                                if not number.is_finite():
                                    raise UnsupportedFile("Invalid numeric cell.")
                                info.numbers[(previous_row, previous_col)] = value
                        if tag != MAIN + "v" or not parents or parents[-1].tag != MAIN + "c":
                            node.clear()
                            if parents:
                                parents[-1].remove(node)
                        continue
                    if parents and parents[-1].tag == MAIN + "row" and tag != MAIN + "c":
                        raise UnsupportedFile("Invalid worksheet cell.")
                    parents.append(node)
                    if len(parents) > 100:
                        raise UnsupportedFile("Workbook markup is nested too deeply.")
                    if tag.rsplit("}", 1)[-1] == "Relationship":
                        _inspect_relationship(node)
                    elif tag == MAIN + "sheet":
                        sheets += 1
                    elif tag == MAIN + "sheetFormatPr":
                        if (_flag(node, "zeroHeight") or _hidden(node, "defaultRowHeight")
                                or _hidden(node, "defaultColWidth")):
                            raise UnsupportedFile("Sheets with hidden-by-default rows or columns require manual review.")
                    elif tag == MAIN + "row":
                        row = int(node.get("r", 0))
                        if not previous_row < row <= MAX_ROWS:
                            raise UnsupportedFile("Worksheet exceeds the row limit or rows are out of order.")
                        rows += 1
                        previous_row, previous_col = row, 0
                        if _hidden(node, "ht"):
                            info.hidden_rows.add(row)
                    elif tag == MAIN + "col" and _hidden(node, "width"):
                        first, last = int(node.get("min")), int(node.get("max"))
                        if not 1 <= first <= last:
                            raise UnsupportedFile("Invalid hidden column range.")
                        info.hidden_columns.update(range(first, min(MAX_COLUMNS, last) + 1))
                    elif tag == MAIN + "mergeCell":
                        address = node.get("ref")
                        left, top, right, bottom = range_boundaries(address)
                        if not (1 <= top <= bottom <= MAX_ROWS and 1 <= left <= right <= MAX_COLUMNS):
                            raise UnsupportedFile("Merged range exceeds the worksheet limits.")
                        info.merged.append(address)
                    elif tag == MAIN + "c":
                        cells += 1
                        _, previous_col = _coordinates(node, previous_row, previous_col)
                    elif tag == MAIN + "xf":
                        styles += 1
                    elif tag == MAIN + "si":
                        strings += 1
                    if (cells > MAX_CELLS or rows > MAX_ROWS or strings > MAX_CELLS
                            or styles > 5000 or sheets > 32 or len(info.merged) > 5000):
                        raise UnsupportedFile("Workbook exceeds the row, cell, style, merge or sheet limit.")
            locations[name] = info
    return locations
