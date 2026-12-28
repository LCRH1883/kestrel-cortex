"""Interpret spreadsheet blocks: multi-row headers, cross-column context, and formula provenance.

Read-only and fail-closed: never evaluates formulas, never exposes hidden cells,
and never treats cached formula results as verified source text.
"""

from collections.abc import Iterable, Mapping, Sequence
import re

from openpyxl.utils import get_column_letter, range_boundaries
from openpyxl.utils.cell import coordinate_to_tuple

_MAX_HEADER_ROWS = 3
_MAX_HEADER_CHARS = 60
_EXCEL_ERRORS = frozenset({
    "#NULL!", "#DIV/0!", "#VALUE!", "#REF!", "#NAME?", "#NUM!", "#N/A", "#GETTING_DATA",
})
_PERIOD_LABEL = re.compile(r"^(?:Q[1-4][- /]?(?:19|20)\d{2}|(?:19|20)\d{2}[- /]?Q[1-4]|FY[- /]?\d{2,4})$", re.I)
_DATE_RE = re.compile(
    r"^(?:\d{4}[-/.]\d{1,2}[-/.]\d{1,2}(?:[T ]\d{2}:\d{2}(?::\d{2})?(?:Z|[+-]\d{2}:?\d{2})?)?"
    r"|\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}"
    r"|\d{4}\s*년\s*\d{1,2}\s*월\s*\d{1,2}\s*일)$"
)
_TIME_RE = re.compile(r"^\d{1,2}:\d{2}(?::\d{2})?(?:\s*[AP]M)?$", re.I)
_NUMBER_RE = re.compile(
    r"^[+-]?(?:[$€£₩¥]|(?:CAD|USD|EUR|GBP|KRW)\s*)?\d[\d,]*(?:\.\d+)?(?:\s*(?:%|원|CAD|USD|EUR|GBP|KRW))?$",
    re.I,
)
_REF_RE = re.compile(r"^[A-Z][A-Z0-9]{0,11}-\d{2,20}$", re.I)
_SENTENCE_END = re.compile(r"[.!?。！？]$")


def _clean_label(value: str) -> str:
    return " ".join(value.split())


def _geometry_int(geometry, key: str) -> int | None:
    value = geometry.get(key) if isinstance(geometry, dict) else None
    return value if type(value) is int and value >= 1 else None


def _sheet_title(block, sheet: int) -> str:
    heading = getattr(block, "heading_path", None)
    if isinstance(heading, (list, tuple)) and heading and isinstance(heading[0], str) and heading[0]:
        return heading[0]
    return f"Sheet {sheet}"


def _parse_merge_spec(spec) -> tuple[int, int, int, int] | None:
    if isinstance(spec, str) and ":" in spec:
        try:
            bounds = range_boundaries(spec)
        except ValueError:
            return None
        return bounds if bounds[0] <= bounds[2] and bounds[1] <= bounds[3] else None
    if isinstance(spec, Mapping):
        coords = (
            spec.get("min_col", spec.get("start_col")), spec.get("min_row", spec.get("start_row")),
            spec.get("max_col", spec.get("end_col")), spec.get("max_row", spec.get("end_row")),
        )
        if all(type(v) is int and v >= 1 for v in coords) and coords[0] <= coords[2] and coords[1] <= coords[3]:
            return coords  # type: ignore[return-value]
    return None


def _parse_origin_coord(origin) -> tuple[int, int] | None:
    if isinstance(origin, str) and origin.strip():
        try:
            return coordinate_to_tuple(origin.strip())
        except ValueError:
            return None
    if isinstance(origin, (list, tuple)) and len(origin) == 2 and all(type(v) is int and v >= 1 for v in origin):
        return (origin[0], origin[1])
    if isinstance(origin, Mapping):
        row, col = origin.get("row"), origin.get("col")
        if type(row) is int and type(col) is int and row >= 1 and col >= 1:
            return (row, col)
    return None


def _header_for_column(headers, col_letter: str, col_index: int) -> str:
    if isinstance(headers, Mapping):
        value = headers.get(col_letter) if col_letter in headers else headers.get(col_index)
        return str(value) if value else ""
    if isinstance(headers, Sequence) and not isinstance(headers, (str, bytes)):
        if 1 <= col_index <= len(headers) and headers[col_index - 1]:
            return str(headers[col_index - 1])
    return ""


def _cell_info(kind: str, verified: bool, *, formula=None, cached=None, cache_state=None) -> dict:
    return {
        "kind": kind, "verified": verified, "formula": formula,
        "cached": cached, "cached_value": cached,
        "cache_state": cache_state, "formula_state": cache_state,
    }


def _classify_cell(raw_value: str, attr: Mapping | None) -> dict:
    meta = attr if isinstance(attr, Mapping) else {}
    cell_type = meta.get("type")
    stripped = raw_value.strip()
    if cell_type == "f" or stripped.startswith("="):
        raw_cached = meta.get("cached")
        cached_text = raw_cached if isinstance(raw_cached, str) else ("" if raw_cached is None else str(raw_cached))
        raw_state = meta.get("cache_state")
        if raw_state == "error" or cached_text.strip().upper() in _EXCEL_ERRORS:
            state = "error"
        elif raw_state == "unverified" or (raw_state is None and cached_text.strip() != ""):
            state = "unverified"
        else:
            state = "missing"
        return _cell_info("formula", False, formula=raw_value, cached=cached_text or None, cache_state=state)
    if cell_type == "e" or stripped.upper() in _EXCEL_ERRORS:
        return _cell_info("error", False)
    if not stripped:
        return _cell_info("empty", False)
    return _cell_info({"n": "number", "d": "date", "b": "boolean"}.get(cell_type, "literal"), True)


def interpret_sheet_block(block, headers=None) -> dict:
    """Interpret one sheet_row block, preserving formula provenance and omitting hidden cells."""
    geometry = getattr(block, "geometry", None)
    if not isinstance(geometry, dict):
        return {
            "sheet": 1, "sheet_title": "Sheet 1", "row_number": None,
            "block_id": getattr(block, "pk", None), "block_key": getattr(block, "block_key", ""),
            "cells": [], "formulas": [],
        }
    sheet = _geometry_int(geometry, "sheet") or 1
    row_number = _geometry_int(geometry, "row")
    spans = geometry.get("cells") or []
    attributes = geometry.get("attributes") if isinstance(geometry.get("attributes"), Mapping) else {}
    text = getattr(block, "text", "") or ""
    cells = []
    for col_index, span in enumerate(spans, 1):
        if not isinstance(span, (list, tuple)) or len(span) != 2:
            continue
        start, end = span
        if type(start) is not int or type(end) is not int or not (0 <= start <= end <= len(text)):
            continue
        col = get_column_letter(col_index)
        attr = attributes.get(col)
        if isinstance(attr, Mapping) and attr.get("hidden"):
            continue
        raw_value = text[start:end]
        cells.append({
            "col": col, "col_index": col_index,
            "address": f"{col}{row_number}" if row_number is not None else col,
            "start": start, "end": end,
            "header": _header_for_column(headers, col, col_index),
            "value": raw_value,
            **_classify_cell(raw_value, attr if isinstance(attr, Mapping) else None),
        })
    return {
        "sheet": sheet, "sheet_title": _sheet_title(block, sheet), "row_number": row_number,
        "block_id": getattr(block, "pk", None), "block_key": getattr(block, "block_key", ""),
        "cells": cells, "formulas": [c for c in cells if c["kind"] == "formula"],
    }


def _extract_raw_row(block) -> dict | None:
    if getattr(block, "block_type", "sheet_row") != "sheet_row":
        return None
    interpreted = interpret_sheet_block(block)
    row_number = interpreted["row_number"]
    if row_number is None:
        return None
    geometry = block.geometry
    attributes = geometry.get("attributes") if isinstance(geometry.get("attributes"), Mapping) else {}
    merges: list[tuple[int, int, int, int]] = []
    merge_origins: dict[int, tuple[int, int]] = {}
    for cell in interpreted["cells"]:
        attr = attributes.get(cell["col"])
        if not isinstance(attr, Mapping):
            continue
        for key in ("merged", "merge"):
            bounds = _parse_merge_spec(attr.get(key))
            if bounds is not None:
                merges.append(bounds)
                break
        origin = _parse_origin_coord(attr.get("merge_origin"))
        if origin is not None:
            merge_origins[cell["col_index"]] = origin
    for spec in geometry.get("merged_ranges") or ():
        bounds = _parse_merge_spec(spec)
        if bounds is not None and bounds[1] <= row_number <= bounds[3]:
            merges.append(bounds)
    populated = {c["col_index"]: c for c in interpreted["cells"] if c["kind"] != "empty"}
    max_col = max((c["col_index"] for c in interpreted["cells"]), default=0)
    for _, _, m_max_col, _ in merges:
        max_col = max(max_col, m_max_col)
    return {
        "block": block, "sheet": interpreted["sheet"], "sheet_title": interpreted["sheet_title"],
        "row_number": row_number, "cells": interpreted["cells"], "populated": populated,
        "merges": merges, "merge_origins": merge_origins, "max_col": max_col,
    }


def _is_header_cell(cell: dict) -> bool:
    if cell["kind"] in ("formula", "error", "date", "boolean", "number"):
        return False
    val = _clean_label(cell["value"])
    if not val or len(val) > _MAX_HEADER_CHARS:
        return False
    if _PERIOD_LABEL.fullmatch(val):
        return True
    if _DATE_RE.fullmatch(val) or _TIME_RE.fullmatch(val) or _NUMBER_RE.fullmatch(val) or _REF_RE.fullmatch(val):
        return False
    return not (_SENTENCE_END.search(val) and len(val.split()) >= 4)


def _is_header_candidate(raw_row: dict) -> bool:
    populated = raw_row["populated"].values()
    return bool(populated) and all(_is_header_cell(cell) for cell in populated)


def _has_horizontal_merge(raw_row: dict) -> bool:
    return (
        any(min_col < max_col for min_col, _, max_col, _ in raw_row["merges"])
        or any(origin_row == raw_row["row_number"] for origin_row, _ in raw_row["merge_origins"].values())
    )


def _vertical_merge_cols(rows: list[dict], target_row_number: int) -> set[int]:
    return {
        col
        for row in rows
        for min_col, min_row, max_col, max_row in row["merges"]
        if min_row <= row["row_number"] < target_row_number <= max_row
        for col in range(min_col, max_col + 1)
    }


def _detect_header_count(raw_rows: list[dict]) -> int:
    if len(raw_rows) < 2 or not _is_header_candidate(raw_rows[0]):
        return 0
    first_pop = raw_rows[0]["populated"]
    if len(first_pop) < 2 and not _has_horizontal_merge(raw_rows[0]) and not _is_header_candidate(raw_rows[1]):
        return 0
    count = 1
    while count < min(_MAX_HEADER_ROWS, len(raw_rows) - 1):
        prev, nxt = raw_rows[count - 1], raw_rows[count]
        if not _is_header_candidate(nxt):
            break
        prev_labels = [_clean_label(c["value"]).casefold() for c in prev["populated"].values()]
        has_dup = len(prev_labels) > len(set(prev_labels))
        prev_effective = set(prev["populated"]) | _vertical_merge_cols(raw_rows[:count], prev["row_number"])
        union_so_far = set().union(*(r["populated"] for r in raw_rows[:count]))
        sparse_parent = (
            len(prev_effective) < len(nxt["populated"]) and len(nxt["populated"]) >= 2
            and (count == 1 or len(union_so_far) < len(nxt["populated"]))
        )
        if not (
            _has_horizontal_merge(prev) or _vertical_merge_cols(raw_rows[:count], nxt["row_number"])
            or nxt["merge_origins"] or sparse_parent or (has_dup and len(nxt["populated"]) >= 2)
        ):
            break
        count += 1
    if count == 1 and len(first_pop) >= 2 and len({_clean_label(c["value"]).casefold() for c in first_pop.values()}) < 2:
        return 0
    return count


def _resolve_column_headers(header_rows: list[dict], table_max_col: int) -> dict[str, str]:
    if not header_rows or table_max_col < 1:
        return {}
    row_index_by_num = {r["row_number"]: idx for idx, r in enumerate(header_rows)}
    grid = [{col_idx: _clean_label(c["value"]) for col_idx, c in row["populated"].items()} for row in header_rows]
    for idx, row in enumerate(header_rows):
        for min_col, min_row, max_col, max_row in row["merges"]:
            origin_idx = row_index_by_num.get(min_row)
            label = grid[origin_idx].get(min_col, "") if origin_idx is not None else ""
            if not label:
                continue
            for r_num in range(min_row, max_row + 1):
                target_idx = row_index_by_num.get(r_num)
                if target_idx is not None:
                    for col_idx in range(min_col, min(max_col, table_max_col) + 1):
                        grid[target_idx].setdefault(col_idx, label)
        for col_idx, (origin_row, origin_col) in row["merge_origins"].items():
            origin_idx = row_index_by_num.get(origin_row)
            label = grid[origin_idx].get(origin_col, "") if origin_idx is not None else ""
            if label:
                grid[idx].setdefault(col_idx, label)
    for idx in range(len(header_rows) - 1):
        below = grid[idx + 1]
        if _has_horizontal_merge(header_rows[idx]) or len(grid[idx]) >= len(below):
            continue
        active = ""
        for col_idx in range(1, table_max_col + 1):
            if col_idx in grid[idx]:
                active = grid[idx][col_idx]
            elif active and col_idx in below:
                grid[idx][col_idx] = active
    headers: dict[str, str] = {}
    for col_idx in range(1, table_max_col + 1):
        parts: list[str] = []
        for row_map in grid:
            part = row_map.get(col_idx, "")
            if part and (not parts or parts[-1] != part):
                parts.append(part)
        if parts:
            headers[get_column_letter(col_idx)] = " > ".join(parts)
    return headers


def _verified_title_text(raw_row: dict) -> str:
    cell = next(iter(raw_row["populated"].values()))
    return _clean_label(cell["value"]) if cell["verified"] else ""


def interpret_sheet(blocks: Iterable) -> list[dict]:
    """Detect table regions per sheet with multi-row headers and typed/formula-aware rows."""
    by_sheet: dict[int, list[dict]] = {}
    for block in blocks:
        raw = _extract_raw_row(block)
        if raw is not None:
            by_sheet.setdefault(raw["sheet"], []).append(raw)
    tables: list[dict] = []
    for sheet_num in sorted(by_sheet):
        regions: list[list[dict]] = []
        for row in sorted(by_sheet[sheet_num], key=lambda r: r["row_number"]):
            if not regions or row["row_number"] - regions[-1][-1]["row_number"] > 1:
                regions.append([row])
            else:
                regions[-1].append(row)
        pending_titles: list[str] = []
        for idx, region in enumerate(regions):
            is_standalone_title = (
                idx + 1 < len(regions) and len(region) <= 2
                and all(len(r["populated"]) == 1 and not _has_horizontal_merge(r) for r in region)
            )
            if is_standalone_title:
                pending_titles.extend(t for r in region if (t := _verified_title_text(r)))
                continue
            work = list(region)
            while (
                len(work) >= 2 and len(work[0]["populated"]) == 1 and not _has_horizontal_merge(work[0])
                and next(iter(work[0]["populated"])) == 1 and len(work[1]["populated"]) >= 2
            ):
                if title := _verified_title_text(work.pop(0)):
                    pending_titles.append(title)
            table_max_col = max((r["max_col"] for r in work), default=0)
            header_count = _detect_header_count(work)
            header_band, data_band = work[:header_count], work[header_count:]
            column_headers = _resolve_column_headers(header_band, table_max_col)
            tables.append({
                "sheet": sheet_num, "sheet_title": work[0]["sheet_title"],
                "table_title": " — ".join(pending_titles),
                "header_rows": [r["row_number"] for r in header_band],
                "header_block_ids": [getattr(r["block"], "pk", None) for r in header_band],
                "column_headers": column_headers,
                "data_rows": [interpret_sheet_block(r["block"], column_headers) for r in data_band],
            })
            pending_titles = []
    return tables


def _bounded_value(raw: str, max_chars: int) -> str:
    value = _clean_label(raw)
    return (value[: max_chars - 1].rstrip() + "…") if len(value) > max_chars else value


def format_row_context(interpreted_row: Mapping, *, max_value_chars: int = 120, max_chars: int = 400) -> str:
    """Build a bounded read-only summary of verified visible cells paired with headers."""
    row_num = interpreted_row.get("row_number")
    prefix = f"Row {row_num} [" if row_num is not None else "Row ["
    parts: list[str] = []
    used = len(prefix) + 1
    for cell in interpreted_row.get("cells") or ():
        if not cell.get("verified"):
            continue
        value = _bounded_value(cell.get("value") or "", max_value_chars)
        if not value:
            continue
        label = cell.get("header") or cell.get("col") or ""
        entry = f"{label}: {value}" if label else value
        extra = len(entry) + (3 if parts else 0)
        if used + extra > max_chars:
            break
        parts.append(entry)
        used += extra
    return f"{prefix}{' | '.join(parts)}]" if parts else ""


def cell_context_tuples(
    interpreted_row: Mapping, col_index: int,
    *, max_siblings: int = 8, max_value_chars: int = 120, max_total_chars: int = 400,
) -> tuple[tuple[str, str | None], ...]:
    """Build read-only (header_or_label, value) context tuples for one non-header data cell."""
    target_label = ""
    siblings: list[tuple[str, str]] = []
    used = 0
    for cell in interpreted_row.get("cells") or ():
        label = cell.get("header") or cell.get("col") or ""
        if cell.get("col_index") == col_index:
            target_label = label
            continue
        if not cell.get("verified") or len(siblings) >= max_siblings:
            continue
        value = _bounded_value(cell.get("value") or "", max_value_chars)
        if not value or used + len(label) + len(value) > max_total_chars:
            continue
        siblings.append((label, value))
        used += len(label) + len(value)
    if not target_label and not siblings:
        return ()
    return (*siblings, (target_label or get_column_letter(col_index), None))


def searchable_row_text(interpreted_row: Mapping) -> tuple[str, str]:
    """Return (header_plus_values, values_only) for verified visible cells only."""
    combined: list[str] = []
    values: list[str] = []
    for cell in interpreted_row.get("cells") or ():
        if not cell.get("verified"):
            continue
        value = _clean_label(cell.get("value") or "")
        if not value:
            continue
        header = cell.get("header") or ""
        combined.append(f"{header}: {value}" if header else value)
        values.append(value)
    return " | ".join(combined), " ".join(values)
