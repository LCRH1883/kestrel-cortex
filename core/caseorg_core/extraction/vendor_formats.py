"""Bounded, pure-Python extractors for OpenDocument (.ods, .odt) and Rich Text (.rtf).

No formula evaluation, no macro execution, no external network fetches, and no writes to original bytes.
"""

import zipfile
from pathlib import Path
from time import monotonic

from defusedxml import ElementTree
from defusedxml.common import DefusedXmlException
from openpyxl.utils import get_column_letter

from caseorg_core.documents.detect import (
    MAX_ODF_XML_BYTES, ODS_MEDIA, ODT_MEDIA, RTF_MEDIA, UnsupportedFile, _check_odf,
)
from caseorg_core.documents.workbooks import MAX_COLUMNS, MAX_ROWS

from . import odf_layout, pdf, rtf
from .odf_layout import MAX_XML_DEPTH, OFFICE, TABLE, TEXT, repeat as _parse_repeat
from .pdf import Extracted, SectionText, StepFailed
from .xlsx_rows import add_row

TIME_LIMIT, MAX_ROW_CHARS, MAX_CHARS, MAX_SECTIONS = 120, 32_768, 4_000_000, 50_000
MAX_SHEETS = 64
PIPELINES = {ODS_MEDIA: "ods-v2", ODT_MEDIA: "odt-v2", RTF_MEDIA: "rtf-v2"}

_ODF_SKIP_TAGS = frozenset({
    TEXT + "tracked-changes", OFFICE + "annotation",
    TEXT + "sequence-decls", TEXT + "user-field-decls", TEXT + "variable-decls",
})
_ODF_CONTAINER_TAGS = frozenset({TEXT + "section", TEXT + "list", TEXT + "list-item", TEXT + "list-header"})
_VALUE_ATTRS = ("value", "date-value", "time-value", "boolean-value", "string-value")


def pipeline_for(media_type: str) -> str:
    return PIPELINES.get(media_type, "vendor-v1")


def _parse_odf_content(path: Path, expected_mimetype: str, label: str):
    _check_odf(path, expected_mimetype, label)
    try:
        with zipfile.ZipFile(path) as z:
            info = z.getinfo("content.xml")
            if info.file_size > MAX_ODF_XML_BYTES:
                raise UnsupportedFile(f"{label} content.xml exceeds the size limit.")
            raw = z.read("content.xml")
        return ElementTree.fromstring(raw, forbid_dtd=True, forbid_entities=True, forbid_external=True)
    except UnsupportedFile:
        raise
    except (DefusedXmlException, ElementTree.ParseError, zipfile.BadZipFile, KeyError, ValueError) as exc:
        raise UnsupportedFile(f"Cannot parse {label} XML safely.") from exc


def _odf_inline_text(el, depth: int = 0) -> str:
    if depth > MAX_XML_DEPTH:
        raise UnsupportedFile("OpenDocument markup is nested too deeply.")
    parts: list[str] = []
    if el.text:
        parts.append(el.text)
    for child in el:
        tag = child.tag
        if tag in _ODF_SKIP_TAGS or tag == TEXT + "note":
            pass
        elif tag == TEXT + "s":
            try:
                count = int(child.get(TEXT + "c", "1"))
            except ValueError:
                count = 1
            parts.append(" " * max(1, min(count, 1000)))
        elif tag == TEXT + "tab":
            parts.append("\t")
        elif tag == TEXT + "line-break":
            parts.append("\n")
        else:
            parts.append(_odf_inline_text(child, depth + 1))
        if child.tail:
            parts.append(child.tail)
    return "".join(parts)


def _clean_text(text: str) -> str:
    return "\n".join(line.strip() for line in text.split("\n")).strip()


def _cell_paragraphs(node, depth=0):
    """A cell can contain lists or a section as well as direct paragraphs."""
    if depth > MAX_XML_DEPTH:
        raise UnsupportedFile("OpenDocument cell markup is nested too deeply.")
    for child in node:
        if child.tag in (TEXT + "p", TEXT + "h"):
            yield _clean_text(_odf_inline_text(child, depth + 1))
        elif child.tag in _ODF_CONTAINER_TAGS and child.get(TEXT + "display") != "none":
            yield from _cell_paragraphs(child, depth + 1)


# ------------------------------------------------------------------ ODS


def _ods_cell(cell) -> tuple[str, dict | None]:
    paragraphs = _cell_paragraphs(cell)
    display = "\n".join(p for p in paragraphs if p)
    vtype = cell.get(OFFICE + "value-type", "")
    raw_val = next((cell.get(OFFICE + a) for a in _VALUE_ATTRS if cell.get(OFFICE + a)), "")
    if len(raw_val) > MAX_ROW_CHARS:
        raise UnsupportedFile("Invalid or oversized stored cell value.")
    formula = cell.get(TABLE + "formula")
    if formula:
        cached = display or raw_val
        if len(formula) > MAX_ROW_CHARS or len(cached) > MAX_ROW_CHARS:
            raise UnsupportedFile("Invalid cell or formula size.")
        cache_state = "error" if cached.startswith(("#", "Err:")) else "unverified" if cached else "missing"
        return formula, {"type": "f", "formula": formula, "cached": cached, "cache_state": cache_state}
    value = display or raw_val
    if not value:
        return "", None
    if len(value) > MAX_ROW_CHARS:
        raise UnsupportedFile("Invalid or oversized spreadsheet cell.")
    attr: dict = {"type": vtype or "string"}
    if raw_val and raw_val != value:
        attr["raw"] = raw_val
    if currency := cell.get(OFFICE + "currency"):
        attr["currency"] = currency
    return value, attr


def _extract_ods(path: Path, result: Extracted) -> None:
    deadline = monotonic() + TIME_LIMIT
    root = _parse_odf_content(path, ODS_MEDIA, "OpenDocument spreadsheet")
    spreadsheet = root.find(f"{OFFICE}body/{OFFICE}spreadsheet")
    if spreadsheet is None:
        raise UnsupportedFile("OpenDocument file does not contain a spreadsheet body.")
    hidden_styles = odf_layout.hidden_table_styles(path, root)
    result.details.update(
        format="ods", hidden_sheets=0, hidden_rows=0, hidden_columns=0,
        formulas=0, missing_formula_results=0, error_cells=0, covered_cells=0,
    )
    tables = spreadsheet.findall(TABLE + "table")
    if len(tables) > MAX_SHEETS:
        raise UnsupportedFile("Spreadsheet exceeds the sheet limit.")
    for sheet_idx, table in enumerate(tables, 1):
        if table.get(TABLE + "style-name") in hidden_styles:
            result.details["hidden_sheets"] += 1
            continue
        title = (table.get(TABLE + "name") or f"Sheet {sheet_idx}")[:200]
        hidden_cols = odf_layout.hidden_columns(table)
        result.details["hidden_columns"] += len(hidden_cols)
        row_num = 1
        for row, folded in odf_layout.rows(table):
            if monotonic() > deadline:
                raise UnsupportedFile("Spreadsheet took too long to read.")
            row_rep = _parse_repeat(row, TABLE + "number-rows-repeated")
            if folded:
                result.details["hidden_rows"] += min(row_rep, MAX_ROWS)
                row_num += row_rep
                continue
            values: list[str] = []
            attrs: dict = {}
            col_pos = 1
            pending_empty = 0
            row_formulas = row_missing = row_errors = 0
            for cell in row:
                if cell.tag == TABLE + "covered-table-cell":
                    col_rep = _parse_repeat(cell, TABLE + "number-columns-repeated")
                    if any(_cell_paragraphs(cell)):
                        result.details["covered_cells"] += 1
                    pending_empty += col_rep
                    col_pos += col_rep
                    continue
                if cell.tag != TABLE + "table-cell":
                    continue
                col_rep = _parse_repeat(cell, TABLE + "number-columns-repeated")
                val, attr = _ods_cell(cell)
                if not val and attr is None:
                    pending_empty += col_rep
                    col_pos += col_rep
                    continue
                if col_pos + col_rep - 1 > MAX_COLUMNS:
                    raise UnsupportedFile("Spreadsheet exceeds the row or column limit.")
                values.extend([""] * pending_empty)
                pending_empty = 0
                for offset in range(col_rep):
                    cur_col = col_pos + offset
                    if cur_col in hidden_cols:
                        values.append("")
                        continue
                    values.append(val)
                    cell_attr = dict(attr)
                    attrs[get_column_letter(cur_col)] = cell_attr
                    if cell_attr.get("type") == "f":
                        row_formulas += 1
                        if cell_attr.get("cache_state") == "missing":
                            row_missing += 1
                        elif cell_attr.get("cache_state") == "error":
                            row_errors += 1
                col_pos += col_rep
            if any(values):
                if row_rep > MAX_ROWS or row_num + row_rep - 1 > MAX_ROWS:
                    raise UnsupportedFile("Spreadsheet exceeds the row or column limit.")
                for r_off in range(row_rep):
                    add_row(result, sheet_idx, title, row_num + r_off, values, metadata=attrs)
                    result.details["formulas"] += row_formulas
                    result.details["missing_formula_results"] += row_missing
                    result.details["error_cells"] += row_errors
            row_num += row_rep


# ------------------------------------------------------------------ ODT


def _extract_odt_table(table) -> tuple[str, int, int]:
    """Keep gaps for covered or hidden columns. Bound repeated text before expanding it."""
    rows_out: list[str] = []
    max_cols = total_chars = 0
    hidden = odf_layout.hidden_columns(table)
    for row, folded in odf_layout.rows(table):
        if folded:
            continue
        row_rep = _parse_repeat(row, TABLE + "number-rows-repeated")
        cells_out: list[str] = []
        col_pos, length = 1, 0
        for cell in row:
            if cell.tag not in (TABLE + "table-cell", TABLE + "covered-table-cell"):
                continue
            rep = _parse_repeat(cell, TABLE + "number-columns-repeated")
            text = "" if cell.tag == TABLE + "covered-table-cell" else " ".join(filter(None, _cell_paragraphs(cell)))
            if text:
                if col_pos + rep - 1 > MAX_COLUMNS:
                    raise UnsupportedFile("Document table exceeds the column limit.")
                for col in range(col_pos, col_pos + rep):
                    if col in hidden:
                        continue
                    length += len(text)
                    if length + col - 1 > MAX_ROW_CHARS:
                        raise UnsupportedFile("Document table exceeds the row length limit.")
                    cells_out.extend([""] * (col - 1 - len(cells_out)))
                    cells_out.append(text)
            col_pos += rep
        if cells_out:
            if len(rows_out) + row_rep > MAX_ROWS:
                raise UnsupportedFile("Document table exceeds the row limit.")
            line = "\t".join(cells_out)
            total_chars += (len(line) + 1) * row_rep
            if total_chars - 1 > MAX_CHARS:
                raise UnsupportedFile("Document table exceeds the maximum extracted text limit.")
            max_cols = max(max_cols, len(cells_out))
            rows_out.extend([line] * row_rep)
    return "\n".join(rows_out), len(rows_out), max_cols


def _extract_odt(path: Path, result: Extracted) -> None:
    root = _parse_odf_content(path, ODT_MEDIA, "OpenDocument text")
    body = root.find(f"{OFFICE}body/{OFFICE}text")
    if body is None:
        raise UnsupportedFile("OpenDocument file does not contain a text body.")
    hidden_styles = odf_layout.hidden_table_styles(path, root)
    headings: list[tuple[int, str]] = []
    counts = {"h": 0, "p": 0, "t": 0}
    total_chars = 0

    def emit(key: str, kind: str, text: str, heading_path: list[str], geometry: dict | None = None) -> None:
        nonlocal total_chars
        if not text:
            return
        total_chars += len(text)
        if total_chars > MAX_CHARS or len(result.sections) >= MAX_SECTIONS:
            raise UnsupportedFile("Document exceeds the maximum extracted text limit.")
        result.sections.append(SectionText(
            key=key, type=kind, text=text, heading_path=heading_path, geometry=geometry or {},
        ))

    def walk(node, depth: int = 0) -> None:
        if depth > MAX_XML_DEPTH:
            raise UnsupportedFile("Document markup is nested too deeply.")
        for child in node:
            tag = child.tag
            if tag in _ODF_SKIP_TAGS or (tag == TEXT + "section" and child.get(TEXT + "display") == "none"):
                continue
            if tag == TEXT + "h":
                text = _clean_text(_odf_inline_text(child, depth + 1))
                if not text:
                    continue
                counts["h"] += 1
                try:
                    level = max(1, min(int(child.get(TEXT + "outline-level", "1")), 9))
                except ValueError:
                    level = 1
                headings[:] = [h for h in headings if h[0] < level]
                emit(f"h{counts['h']}", "heading", text, [t for _, t in headings])
                headings.append((level, text[:200]))
            elif tag == TEXT + "p":
                text = _clean_text(_odf_inline_text(child, depth + 1))
                if text:
                    counts["p"] += 1
                    emit(f"p{counts['p']}", "paragraph", text, [t for _, t in headings])
            elif tag == TABLE + "table":
                if child.get(TABLE + "style-name") in hidden_styles:
                    continue
                table_text, nrows, ncols = _extract_odt_table(child)
                if table_text:
                    counts["t"] += 1
                    emit(f"t{counts['t']}", "table", table_text, [t for _, t in headings],
                         geometry={"rows": nrows, "columns": ncols})
            elif tag in _ODF_CONTAINER_TAGS:
                walk(child, depth + 1)

    walk(body)
    result.details.update(format="odt", sections=len(result.sections), characters=total_chars)


# ------------------------------------------------------------------ RTF


def _extract_rtf(path: Path, result: Extracted) -> None:
    paragraphs, codepage = rtf.extract_paragraphs(path)
    for idx, text in enumerate(paragraphs, 1):
        result.sections.append(SectionText(key=f"p{idx}", type="paragraph", text=text, heading_path=[]))
    result.details.update(format="rtf", encoding=codepage, sections=len(result.sections))


# ------------------------------------------------------------------ entry point


def extract(src: Path, expected_sha256: str, work_dir: Path, languages: str = "eng+kor", *, media_type: str) -> Extracted:
    pdf.verify_original(src, expected_sha256)
    pipeline = pipeline_for(media_type)
    result = Extracted(
        pages=[], ocr_pages=[], rendition_path=None,
        tool_versions={"pipeline": pipeline},
        details={"characters": 0, "cells": 0} if media_type == ODS_MEDIA else {},
        pipeline=pipeline,
    )
    try:
        if media_type == ODS_MEDIA:
            _extract_ods(src, result)
        elif media_type == ODT_MEDIA:
            _extract_odt(src, result)
        elif media_type == RTF_MEDIA:
            _extract_rtf(src, result)
        else:
            raise UnsupportedFile(f"Unsupported vendor media type: {media_type}")
    except StepFailed:
        raise
    except UnsupportedFile as exc:
        raise StepFailed("vendor_format", str(exc), needs_review=True) from exc
    except Exception as exc:  # noqa: BLE001
        raise StepFailed(
            "vendor_format",
            "Cannot read this file safely. Check the format and size limits.",
            needs_review=True,
        ) from exc
    pdf.verify_original(src, expected_sha256, when="after")
    return result
