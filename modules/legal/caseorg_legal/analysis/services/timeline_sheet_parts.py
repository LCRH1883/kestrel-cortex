"""Modular spreadsheet chronology helpers: Y/M/D columns, clock-time columns, and vertical merge provenance.

Read-only and fail-closed: never evaluates formulas, never exposes hidden cells/rows/columns/sheets,
and never fills down blank cells lacking explicit merge provenance.
"""

from collections.abc import Mapping
from datetime import date
import re

from openpyxl.utils import get_column_letter, range_boundaries
from openpyxl.utils.cell import coordinate_to_tuple

from . import sheet_interpretation, timeline_dates

MAX_MERGE_LOOKBACK = 20

_YEAR_HEADER = re.compile(r"\b(?:year|yr)\b|연도|년도|(?<![가-힣\d])년(?![가-힣])", re.I)
_MONTH_HEADER = re.compile(r"\b(?:month|mo)\b|(?<![가-힣\d])월(?![가-힣])", re.I)
_DAY_HEADER = re.compile(r"\bday\b|(?<![가-힣\d])일(?![가-힣])", re.I)
_TIME_HEADER = re.compile(r"\b(?:time|hour)\b|시각|시간", re.I)

_YEAR_VALUE = re.compile(r"^([1-9]\d{3})\s*년?$")
_MONTH_INT_VALUE = re.compile(r"^(0?[1-9]|1[0-2])\s*월?$")
_DAY_VALUE = re.compile(r"^(\d{1,2})(?:st|nd|rd|th|일)?$", re.I)
_TIME_KO_12H = re.compile(r"^(오전|오후)\s*(\d{1,2}):(\d{2})(?::(\d{2}))?$")
_TIME_EN_12H = re.compile(r"^(\d{1,2}):(\d{2})(?::(\d{2}))?\s*(a\.?m\.?|p\.?m\.?)$", re.I)
_TIME_24H = re.compile(r"^(\d{1,2}):(\d{2})(?::(\d{2}))?$")


def clean(value: str) -> str:
    return " ".join((value or "").split())


def leaf_header(header: str) -> str:
    return clean(header).rsplit(">", 1)[-1].strip()


def block_coords(block) -> tuple[int, int] | None:
    geometry = block.geometry if isinstance(block.geometry, Mapping) else {}
    sheet, row = geometry.get("sheet"), geometry.get("row")
    if type(sheet) is int and sheet >= 1 and type(row) is int and row >= 1:
        return sheet, row
    return None


def is_verified_literal_cell(cell: Mapping, attributes: Mapping) -> bool:
    if not cell.get("verified") or cell.get("kind") in ("formula", "error", "empty"):
        return False
    raw = (cell.get("value") or "").strip()
    if not raw or raw.startswith("="):
        return False
    attr = attributes.get(cell.get("col"))
    if isinstance(attr, Mapping):
        if attr.get("hidden") or attr.get("type") in ("f", "e"):
            return False
        if "cache_state" in attr or "cached" in attr or "formula" in attr:
            return False
    return True


def span_is_unsafe(block, col_index: int, left: int, right: int, attributes: Mapping) -> bool:
    col = get_column_letter(col_index)
    attr = attributes.get(col)
    if isinstance(attr, Mapping):
        if attr.get("hidden") or attr.get("type") in ("f", "e"):
            return True
        if "cache_state" in attr or "cached" in attr or "formula" in attr:
            return True
    if left < right and block.text[left:right].strip().startswith("="):
        return True
    return False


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


def row_merges(block) -> tuple[list[tuple[int, int, int, int]], dict[int, tuple[int, int]]]:
    geometry = block.geometry if isinstance(block.geometry, Mapping) else {}
    attributes = geometry.get("attributes") if isinstance(geometry.get("attributes"), Mapping) else {}
    row_number = geometry.get("row")
    merges: list[tuple[int, int, int, int]] = []
    origins: dict[int, tuple[int, int]] = {}
    for col_letter, attr in attributes.items():
        if not isinstance(attr, Mapping) or attr.get("hidden"):
            continue
        for key in ("merged", "merge"):
            bounds = _parse_merge_spec(attr.get(key))
            if bounds is not None:
                merges.append(bounds)
                break
        for key in ("merge_origin", "merged_from"):
            origin = _parse_origin_coord(attr.get(key))
            if origin is not None and isinstance(col_letter, str) and col_letter.isalpha():
                try:
                    _, col_idx = coordinate_to_tuple(f"{col_letter}1")
                except ValueError:
                    continue
                origins[col_idx] = origin
                break
    for key in ("merged_ranges", "merges"):
        for spec in geometry.get(key) or ():
            bounds = _parse_merge_spec(spec)
            if bounds is not None and (type(row_number) is not int or bounds[1] <= row_number <= bounds[3]):
                merges.append(bounds)
    return merges, origins


def merged_date_origins(
    permitted_qs, blocks, regions: Mapping[int, tuple[int, dict[str, str]]],
) -> dict[int, dict[int, object]]:
    """Map target block pk -> {col_index: origin_block} strictly from explicit vertical merge metadata."""
    targets: list[tuple[object, int, int, int]] = []
    needed_keys: set[str] = set()
    for block in blocks:
        region = regions.get(block.pk)
        coords = block_coords(block)
        if not region or coords is None or coords[1] < region[0]:
            continue
        sheet, row = coords
        first_data_row = region[0]
        targets.append((block, sheet, row, first_data_row))
        for r in range(max(first_data_row, row - MAX_MERGE_LOOKBACK), row):
            needed_keys.add(f"s{sheet}:r{r}")
    if not needed_keys:
        return {}

    by_coord: dict[tuple[int, int], object] = {}
    for origin in permitted_qs.filter(block_key__in=needed_keys):
        if (coords := block_coords(origin)) is not None:
            by_coord[coords] = origin

    targets_by_coord = {(sheet, row): (block, first_data_row) for block, sheet, row, first_data_row in targets}
    resolved: dict[int, dict[int, object]] = {}

    for (sheet, o_row), origin in by_coord.items():
        merges, _ = row_merges(origin)
        for min_col, min_row, max_col, max_row in merges:
            if min_col != max_col or min_row != o_row or max_row <= o_row:
                continue
            for t_row in range(o_row + 1, min(max_row, o_row + MAX_MERGE_LOOKBACK) + 1):
                entry = targets_by_coord.get((sheet, t_row))
                if entry is not None and o_row >= entry[1]:
                    resolved.setdefault(entry[0].pk, {})[min_col] = origin

    for block, sheet, t_row, first_data_row in targets:
        merges, origins = row_merges(block)
        for min_col, min_row, max_col, max_row in merges:
            if (
                min_col == max_col
                and first_data_row <= min_row < t_row <= max_row
                and t_row - min_row <= MAX_MERGE_LOOKBACK
            ):
                if origin := by_coord.get((sheet, min_row)):
                    resolved.setdefault(block.pk, {}).setdefault(min_col, origin)
        for col_idx, (o_row, o_col) in origins.items():
            if o_col == col_idx and first_data_row <= o_row < t_row and t_row - o_row <= MAX_MERGE_LOOKBACK:
                if origin := by_coord.get((sheet, o_row)):
                    resolved.setdefault(block.pk, {}).setdefault(col_idx, origin)

    return resolved


def parse_time_value(raw: str) -> str | None:
    text = clean(raw)
    if not text:
        return None
    if match := _TIME_KO_12H.fullmatch(text):
        period, h, m, s = match[1], int(match[2]), int(match[3]), int(match[4] or 0)
        if not (1 <= h <= 12 and 0 <= m <= 59 and 0 <= s <= 59):
            return None
        h24 = (0 if h == 12 else h) if period == "오전" else (12 if h == 12 else h + 12)
        return f"{h24:02d}:{m:02d}"
    if match := _TIME_EN_12H.fullmatch(text):
        h, m, s, mer = int(match[1]), int(match[2]), int(match[3] or 0), match[4].replace(".", "").lower()
        if not (1 <= h <= 12 and 0 <= m <= 59 and 0 <= s <= 59):
            return None
        h24 = (0 if h == 12 else h) if mer == "am" else (12 if h == 12 else h + 12)
        return f"{h24:02d}:{m:02d}"
    if match := _TIME_24H.fullmatch(text):
        h, m, s = int(match[1]), int(match[2]), int(match[3] or 0)
        if not (0 <= h <= 23 and 0 <= m <= 59 and 0 <= s <= 59):
            return None
        return f"{h:02d}:{m:02d}"
    return None


def attach_time_column(written: dict, cited_cells: list[dict], excluded_cols: set[int]) -> tuple[dict, set[int]]:
    if written.get("precision") != "day" or written.get("time") or written.get("date_end"):
        return written, excluded_cols
    matches = [
        (c, t) for c in cited_cells
        if c["col_index"] not in excluded_cols
        and _TIME_HEADER.search(leaf_header(c.get("header") or ""))
        and (t := parse_time_value(c["value"])) is not None
    ]
    if len(matches) != 1:
        return written, excluded_cols
    return {**written, "time": matches[0][1]}, excluded_cols | {matches[0][0]["col_index"]}


def _checked_part_cell(block, col_letter: str, cells_by_col: Mapping[str, dict], attributes: Mapping):
    """Return a verified literal cell, None if genuinely empty, or 'unsafe' on hidden/formula/error."""
    attr = attributes.get(col_letter)
    if isinstance(attr, Mapping):
        if attr.get("hidden") or attr.get("type") in ("f", "e"):
            return "unsafe"
        if "cache_state" in attr or "cached" in attr or "formula" in attr:
            return "unsafe"
    cell = cells_by_col.get(col_letter)
    if cell is None:
        geometry = block.geometry if isinstance(block.geometry, Mapping) else {}
        spans = geometry.get("cells") or []
        try:
            _, col_idx = coordinate_to_tuple(f"{col_letter}1")
        except ValueError:
            return None
        if 1 <= col_idx <= len(spans):
            left, right = spans[col_idx - 1]
            if span_is_unsafe(block, col_idx, left, right, attributes):
                return "unsafe"
        return None
    if cell["kind"] in ("formula", "error") or (cell.get("value") or "").strip().startswith("="):
        return "unsafe"
    if cell["kind"] == "empty":
        return None
    return cell if is_verified_literal_cell(cell, attributes) else "unsafe"


def _parse_month_part(raw: str) -> int | None:
    text = clean(raw)
    if match := _MONTH_INT_VALUE.fullmatch(text):
        return int(match[1])
    return timeline_dates.MONTH_NUMBERS.get(text.rstrip(".").casefold())


def select_ymd_date(
    block, interpreted: Mapping, column_headers: Mapping[str, str], attributes: Mapping,
    *, event_date_header,
) -> tuple[str, dict, set[int]] | None:
    """Parse separate visible verified literal Year / Month / (optional Day) columns, failing closed on any flaw."""
    year_cols, month_cols, day_cols = [], [], []
    for col_letter, header in column_headers.items():
        if not isinstance(col_letter, str) or not header:
            continue
        leaf = leaf_header(header)
        if event_date_header.search(leaf):
            continue
        is_y, is_m, is_d = bool(_YEAR_HEADER.search(leaf)), bool(_MONTH_HEADER.search(leaf)), bool(_DAY_HEADER.search(leaf))
        if is_y and not is_m and not is_d:
            year_cols.append(col_letter)
        elif is_m and not is_y and not is_d:
            month_cols.append(col_letter)
        elif is_d and not is_y and not is_m:
            day_cols.append(col_letter)
    if len(year_cols) != 1 or len(month_cols) != 1 or len(day_cols) > 1:
        return None

    cells_by_col = {c["col"]: c for c in interpreted["cells"]}
    y_cell = _checked_part_cell(block, year_cols[0], cells_by_col, attributes)
    m_cell = _checked_part_cell(block, month_cols[0], cells_by_col, attributes)
    if not isinstance(y_cell, Mapping) or not isinstance(m_cell, Mapping):
        return None

    y_raw, m_raw = clean(y_cell["value"]), clean(m_cell["value"])
    y_match, month_num = _YEAR_VALUE.fullmatch(y_raw), _parse_month_part(m_raw)
    if not y_match or month_num is None:
        return None
    year_num = int(y_match[1])

    used_cols = {y_cell["col_index"], m_cell["col_index"]}
    headers_combined = " ".join(column_headers.get(c, "") for c in (*year_cols, *month_cols, *day_cols))
    if day_cols:
        d_cell = _checked_part_cell(block, day_cols[0], cells_by_col, attributes)
        if d_cell == "unsafe":
            return None
        if isinstance(d_cell, Mapping):
            d_raw = clean(d_cell["value"])
            d_match = _DAY_VALUE.fullmatch(d_raw)
            if not d_match:
                return None
            try:
                exact = date(year_num, month_num, int(d_match[1]))
            except ValueError:
                return None
            used_cols.add(d_cell["col_index"])
            return headers_combined, {
                "precision": "day",
                "date_start": exact.isoformat(),
                "date_text": f"{y_raw}-{m_raw}-{d_raw}",
            }, used_cols

    return headers_combined, {
        "precision": "month",
        "date_start": f"{year_num:04d}-{month_num:02d}-01",
        "date_text": f"{y_raw}-{m_raw}",
    }, used_cols


def select_merged_date(
    block, merged_origins: Mapping[int, object], column_headers: Mapping[str, str],
    attributes: Mapping, *, parse_date_cell, select_date, anchor_permitted,
) -> tuple[str, dict] | None:
    """Resolve a date strictly from explicit vertical merge metadata pointing to a visible literal origin cell."""
    geometry = block.geometry if isinstance(block.geometry, Mapping) else {}
    spans = geometry.get("cells") or []
    inherited: list[tuple[dict, dict, object]] = []
    for col_index, origin_block in sorted(merged_origins.items()):
        if 1 <= col_index <= len(spans):
            left, right = spans[col_index - 1]
            if span_is_unsafe(block, col_index, left, right, attributes) or block.text[left:right].strip():
                continue
        origin_geom = origin_block.geometry if isinstance(origin_block.geometry, Mapping) else {}
        origin_attrs = origin_geom.get("attributes") if isinstance(origin_geom.get("attributes"), Mapping) else {}
        origin_row = sheet_interpretation.interpret_sheet_block(origin_block, column_headers)
        origin_cell = next((c for c in origin_row["cells"] if c["col_index"] == col_index), None)
        if origin_cell is None or not is_verified_literal_cell(origin_cell, origin_attrs):
            continue
        if not anchor_permitted(origin_block, origin_cell["start"], origin_cell["end"]):
            continue
        parsed = parse_date_cell(origin_cell)
        if parsed is not None:
            inherited.append((origin_cell, parsed, origin_block))
    selected = select_date([(c, p) for c, p, _ in inherited])
    if selected is None or len(selected[2]) != 1:
        return None
    origin_cell, written, _ = selected
    origin_block = next(blk for c, _, blk in inherited if c["col_index"] == origin_cell["col_index"])
    written = {
        **written,
        "_context": (None, origin_block.block_key, origin_cell["start"], origin_cell["end"]),
    }
    return clean(origin_cell.get("header") or ""), written
