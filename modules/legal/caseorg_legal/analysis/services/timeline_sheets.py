"""Spreadsheet chronology extraction for visible, verified literal data rows.

Read-only and fail-closed: never evaluates formulas, never exposes hidden cells/rows/columns/sheets,
and never treats cached formula results as verified source text.
"""

from collections.abc import Mapping
import re

from caseorg_core.citations.spreadsheets import cell_ranges
from caseorg_core.documents.reading import is_spreadsheet as is_spreadsheet

from . import sheet_interpretation, timeline_dates, timeline_sheet_parts

_MIN_DESCRIPTIVE_ALPHA = 6
_MAX_CELL_CHARS = 120
_MAX_SUMMARY_CHARS = 360
_REGION_HEAD_LIMIT = 24

_START_HEADER = re.compile(r"\b(?:start|begin|from|commenc\w*)\b|시작|착수", re.I)
_END_HEADER = re.compile(r"\b(?:end|finish|to|complet\w*|until)\b|종료|완료", re.I)
_EVENT_DATE_HEADER = re.compile(
    r"\b(?:date|occurred|event|incident|filed|signed|sent|received)\b|일자|날짜|발생일|체결일", re.I,
)
_PLANNED_DATE_HEADER = re.compile(
    r"\b(?:planned|scheduled|expected|intended|due|deadline|target|tentative|proposed|projected|estimated)\b"
    r"|예정|기한|목표|마감",
    re.I,
)
_METADATA_DATE_HEADER = re.compile(
    r"\b(?:created|logged|entered|modified|updated|recorded|imported)\b|생성일|수정일|등록일", re.I,
)

_SHEET_NON_OCCURRENCE = re.compile(
    r"\b(?:cancelled|canceled|rejected|tentative|deferred|postponed|pending|tbd|target\s+date|deadline)\b"
    r"|예정|취소|부인|거절|미확인|보류",
    re.I,
)
_DEADLINE_MARKER = re.compile(r"\b(?:by|due|deadline)\b|기한|까지|마감", re.I)
_QUALIFIER_TRIM = re.compile(
    r"^\s*(?:on\s+or\s+about|in\s+or\s+around|prior\s+to|on\s+or\s+before|no\s+later\s+than|"
    r"not\s+later\s+than|subsequent\s+to|on\s+or\s+after|as\s+of|"
    r"about|around|before|after|by|between|until|since|from|약|대략)\b\s*",
    re.I,
)
_KO_QUALIFIER_TAIL = re.compile(r"\s*(?:이전|이후|경|쯤|무렵|즈음|전후|까지)(?:에)?\s*$")

merged_date_origins = timeline_sheet_parts.merged_date_origins


def anchor_permitted(block, start: int | None, end: int | None) -> bool:
    """Verify a sheet_row anchor spans valid visible literal cells without touching formulas or hidden cells."""
    if block.block_type != "sheet_row" or type(start) is not int or type(end) is not int:
        return False
    if not cell_ranges(block, start, end):
        return False
    geometry = block.geometry if isinstance(block.geometry, Mapping) else {}
    spans = geometry.get("cells") or []
    attributes = geometry.get("attributes") if isinstance(geometry.get("attributes"), Mapping) else {}
    touched_literal = False
    for col_index, span in enumerate(spans, 1):
        if not isinstance(span, (list, tuple)) or len(span) != 2:
            continue
        left, right = span
        if left >= end or right <= start or left == right:
            continue
        if timeline_sheet_parts.span_is_unsafe(block, col_index, left, right, attributes):
            return False
        if block.text[left:right].strip():
            touched_literal = True
    return touched_literal


def _populated_count(block) -> int:
    interpreted = sheet_interpretation.interpret_sheet_block(block)
    return sum(1 for c in interpreted["cells"] if c["kind"] != "empty")


def _trim_preamble_head(head: list) -> list:
    """Drop multi-row single-cell title/cover preambles before passing the table head to interpret_sheet."""
    single_prefix = 0
    for block in head:
        if _populated_count(block) == 1:
            single_prefix += 1
        else:
            break
    if single_prefix < 2 or single_prefix >= len(head):
        return head
    last_merges, last_origins = timeline_sheet_parts.row_merges(head[single_prefix - 1])
    last_row = timeline_sheet_parts.block_coords(head[single_prefix - 1])
    has_hmerge = (
        any(min_col < max_col for min_col, _, max_col, _ in last_merges)
        or (last_row is not None and any(o_row == last_row[1] for o_row, _ in last_origins.values()))
    )
    return head[single_prefix - 1 if has_hmerge else single_prefix:]


def _is_kv_dated_row(block, *, dates_in, qualify) -> tuple[int, int] | None:
    interpreted = sheet_interpretation.interpret_sheet_block(block)
    geometry = block.geometry if isinstance(block.geometry, Mapping) else {}
    attributes = geometry.get("attributes") if isinstance(geometry.get("attributes"), Mapping) else {}
    populated = [c for c in interpreted["cells"] if c["kind"] != "empty"]
    if len(populated) != 2 or not all(timeline_sheet_parts.is_verified_literal_cell(c, attributes) for c in populated):
        return None
    label_cell, value_cell = populated
    if sum(ch.isalpha() for ch in (label_cell.get("value") or "")) < _MIN_DESCRIPTIVE_ALPHA:
        return None
    if _parse_date_cell(label_cell, dates_in=dates_in, qualify=qualify) is not None:
        return None
    if _parse_date_cell(value_cell, dates_in=dates_in, qualify=qualify) is None:
        return None
    return (label_cell["col_index"], value_cell["col_index"])


def _is_kv_dated_region(body: list, *, dates_in, qualify) -> bool:
    """Detect contiguous 2-column [Label, DateValue] metadata regions without dropping Row 1 as a header."""
    if not body:
        return False
    first_cols = _is_kv_dated_row(body[0], dates_in=dates_in, qualify=qualify)
    if first_cols is None:
        return False
    for block in body[1:]:
        cols = _is_kv_dated_row(block, dates_in=dates_in, qualify=qualify)
        if cols is not None:
            if cols != first_cols:
                return False
            continue
        interpreted = sheet_interpretation.interpret_sheet_block(block)
        populated = [c for c in interpreted["cells"] if c["kind"] != "empty"]
        if len(populated) != 2 or (populated[0]["col_index"], populated[1]["col_index"]) != first_cols:
            return False
    return True


def region_context(
    permitted_qs, blocks, *, dates_in=timeline_dates.dates_in, qualify=timeline_dates.qualify,
) -> dict[int, tuple[int, dict[str, str]]]:
    """Resolve (first_data_row, column_headers) for each block using bounded table-region heads."""
    runs: list[list] = []
    prev_coords: tuple[int, int] | None = None
    for block in blocks:
        coords = timeline_sheet_parts.block_coords(block)
        if coords is None:
            continue
        if runs and prev_coords is not None and coords[0] == prev_coords[0] and coords[1] - prev_coords[1] == 1:
            runs[-1].append(block)
        else:
            runs.append([block])
        prev_coords = coords

    resolved: dict[int, tuple[int, dict[str, str]]] = {}
    for run in runs:
        first_block = run[0]
        sheet, first_row = timeline_sheet_parts.block_coords(first_block)  # type: ignore[misc]
        sheet_blocks = permitted_qs.filter(block_key__startswith=f"s{sheet}:")
        region_start_order = first_block.order
        prev_row = first_row
        for order, key in (
            sheet_blocks.filter(order__lt=first_block.order)
            .order_by("-order")
            .values_list("order", "block_key")
            .iterator(chunk_size=256)
        ):
            _, _, row_part = key.partition(":r")
            if not row_part.isdigit():
                break
            cur_row = int(row_part)
            if prev_row - cur_row > 1:
                break
            region_start_order = order
            prev_row = cur_row

        head = []
        last_row = None
        for candidate in sheet_blocks.filter(order__gte=region_start_order).order_by("order")[:_REGION_HEAD_LIMIT]:
            coords = timeline_sheet_parts.block_coords(candidate)
            if coords is None or coords[0] != sheet:
                break
            if last_row is not None and coords[1] - last_row > 1:
                break
            head.append(candidate)
            last_row = coords[1]

        body = _trim_preamble_head(head)
        kv_body = body[1:] if len(body) >= 2 and _populated_count(body[0]) == 1 else body
        if _is_kv_dated_region(kv_body, dates_in=dates_in, qualify=qualify):
            first_coords = timeline_sheet_parts.block_coords(kv_body[0])
            if first_coords is not None:
                for block in run:
                    resolved[block.pk] = (first_coords[1], {})
                continue

        tables = sheet_interpretation.interpret_sheet(body)
        if not tables:
            continue
        table = tables[0]
        data_rows = table.get("data_rows") or []
        if not data_rows:
            continue
        first_data_row = min(
            r["row_number"] for r in data_rows if type(r.get("row_number")) is int
        )
        headers = table.get("column_headers") or {}
        for block in run:
            resolved[block.pk] = (first_data_row, headers)
    return resolved


def _parse_date_cell(cell: Mapping, *, dates_in, qualify) -> dict | None:
    raw = timeline_sheet_parts.clean(cell.get("value") or "")
    found = dates_in(raw)
    if len(found) != 1:
        return None
    d_start, d_end, value = found[0]
    remainder = _QUALIFIER_TRIM.sub("", raw[:d_start]) + _KO_QUALIFIER_TAIL.sub("", raw[d_end:])
    if sum(ch.isalpha() for ch in remainder) >= 4:
        return None
    return qualify(raw, d_start, value, d_end)


def _select_date(date_cells: list[tuple[dict, dict]]) -> tuple[dict, dict, set[int]] | None:
    if len(date_cells) == 1:
        cell, written = date_cells[0]
        return cell, written, {cell["col_index"]}
    if len(date_cells) == 2:
        (c1, v1), (c2, v2) = date_cells
        h1, h2 = c1.get("header") or "", c2.get("header") or ""
        if (
            _START_HEADER.search(h1) and _END_HEADER.search(h2)
            and v1.get("precision") not in (None, "unknown")
            and v1.get("precision") == v2.get("precision")
            and v1.get("date_start") and v2.get("date_start")
            and v1["date_start"] < v2["date_start"]
            and not v1.get("date_qualifier") and not v2.get("date_qualifier")
        ):
            ranged = {
                "precision": v1["precision"],
                "date_start": v1["date_start"],
                "date_end": v2["date_start"],
                "range_meaning": "lasted",
                "date_text": f"{v1['date_text']} – {v2['date_text']}",
            }
            return c1, ranged, {c1["col_index"], c2["col_index"]}
    if len(date_cells) >= 2:
        primary = [
            (c, v) for c, v in date_cells
            if _EVENT_DATE_HEADER.search(c.get("header") or "")
            and not _PLANNED_DATE_HEADER.search(c.get("header") or "")
            and not _METADATA_DATE_HEADER.search(c.get("header") or "")
        ]
        if len(primary) == 1:
            cell, written = primary[0]
            return cell, written, {cell["col_index"]}
    return None


def _safe_anchor_span(block, anchor_cols: set[int], attributes: Mapping) -> tuple[int, int] | None:
    """Span verified visible literal cells around anchor_cols without crossing any formula, error, or hidden cell."""
    if not anchor_cols:
        return None
    geometry = block.geometry if isinstance(block.geometry, Mapping) else {}
    spans = geometry.get("cells") or []
    min_idx, max_idx = min(anchor_cols) - 1, max(anchor_cols) - 1
    if not (0 <= min_idx <= max_idx < len(spans)):
        return None
    for idx in range(min_idx, max_idx + 1):
        if timeline_sheet_parts.span_is_unsafe(block, idx + 1, spans[idx][0], spans[idx][1], attributes):
            return None

    lo, hi = min_idx, max_idx
    while lo > 0:
        left, right = spans[lo - 1]
        if timeline_sheet_parts.span_is_unsafe(block, lo, left, right, attributes):
            break
        lo -= 1
    while hi + 1 < len(spans):
        left, right = spans[hi + 1]
        if timeline_sheet_parts.span_is_unsafe(block, hi + 2, left, right, attributes):
            break
        hi += 1

    while lo < min_idx and not block.text[spans[lo][0]:spans[lo][1]].strip():
        lo += 1
    while hi > max_idx and not block.text[spans[hi][0]:spans[hi][1]].strip():
        hi -= 1

    start, end = spans[lo][0], spans[hi][1]
    while start < end and block.text[start].isspace():
        start += 1
    while end > start and block.text[end - 1].isspace():
        end -= 1
    if start >= end or not anchor_permitted(block, start, end):
        return None
    return start, end


def row_candidates(
    block,
    column_headers: Mapping[str, str],
    *,
    dates_in,
    qualify,
    non_occurrence,
    promise,
    merged_origins: Mapping[int, object] | None = None,
) -> list[tuple[int, int, dict, str]]:
    """Extract at most one verified chronology candidate from a visible spreadsheet data row."""
    interpreted = sheet_interpretation.interpret_sheet_block(block, column_headers)
    geometry = block.geometry if isinstance(block.geometry, Mapping) else {}
    attributes = geometry.get("attributes") if isinstance(geometry.get("attributes"), Mapping) else {}
    literal_cells = [c for c in interpreted["cells"] if timeline_sheet_parts.is_verified_literal_cell(c, attributes)]
    if not literal_cells:
        return []

    date_cells = []
    for cell in literal_cells:
        parsed = _parse_date_cell(cell, dates_in=dates_in, qualify=qualify)
        if parsed is not None:
            date_cells.append((cell, parsed))

    used_date_cols: set[int] = set()
    date_header = ""
    written: dict | None = None
    anchor_cols: set[int] = set()

    if date_cells:
        if len(literal_cells) < 2:
            return []
        selected = _select_date(date_cells)
        if selected is None:
            return []
        date_cell, written, used_date_cols = selected
        date_header = timeline_sheet_parts.clean(date_cell.get("header") or "")
        anchor_cols = set(used_date_cols)
    else:
        ymd = timeline_sheet_parts.select_ymd_date(
            block, interpreted, column_headers, attributes, event_date_header=_EVENT_DATE_HEADER,
        )
        if ymd is not None:
            if len(literal_cells) <= len(ymd[2]):
                return []
            date_header, written, used_date_cols = ymd
            anchor_cols = set(used_date_cols)
        elif merged_origins:
            merged = timeline_sheet_parts.select_merged_date(
                block, merged_origins, column_headers, attributes,
                parse_date_cell=lambda cell: _parse_date_cell(cell, dates_in=dates_in, qualify=qualify),
                select_date=_select_date,
                anchor_permitted=anchor_permitted,
            )
            if merged is None:
                return []
            date_header, written = merged
            desc_seed = next(
                (c for c in literal_cells if sum(ch.isalpha() for ch in c["value"]) >= _MIN_DESCRIPTIVE_ALPHA), None,
            )
            if desc_seed is None:
                return []
            anchor_cols = {desc_seed["col_index"]}
        else:
            return []

    span = _safe_anchor_span(block, anchor_cols, attributes)
    if span is None:
        return []
    start, end = span
    cited_cells = [c for c in literal_cells if c["start"] < end and c["end"] > start]
    if not used_date_cols.issubset(c["col_index"] for c in cited_cells):
        return []

    written, excluded_cols = timeline_sheet_parts.attach_time_column(written, cited_cells, set(used_date_cols))
    desc_cells = [c for c in cited_cells if c["col_index"] not in excluded_cols]
    if not any(sum(ch.isalpha() for ch in c["value"]) >= _MIN_DESCRIPTIVE_ALPHA for c in desc_cells):
        return []

    # An uncited status can change the meaning of a row. Omit it instead of
    # proposing an occurrence or condition without the status in its citation.
    outside = " ".join(timeline_sheet_parts.clean(c["value"]) for c in literal_cells if c not in cited_cells)
    if non_occurrence.search(outside) or _SHEET_NON_OCCURRENCE.search(outside) or promise.search(outside):
        return []

    parts = []
    for cell in desc_cells:
        val = timeline_sheet_parts.clean(cell["value"])
        if not val:
            continue
        if len(val) > _MAX_CELL_CHARS:
            val = val[: _MAX_CELL_CHARS - 1].rstrip() + "…"
        header = timeline_sheet_parts.clean(cell.get("header") or "")
        parts.append(f"{header}: {val}" if header else val)
    if not parts:
        return []
    summary = " — ".join(parts)
    if len(summary) > _MAX_SUMMARY_CHARS:
        summary = summary[: _MAX_SUMMARY_CHARS - 1].rstrip() + "…"

    date_display = written.get("date_start") or written.get("date_text") or ""
    if written.get("date_end"):
        date_display = f"{date_display} – {written['date_end']}"

    cell_values_text = " ".join(timeline_sheet_parts.clean(c["value"]) for c in cited_cells)

    if (
        non_occurrence.search(cell_values_text)
        or _SHEET_NON_OCCURRENCE.search(cell_values_text)
        or _PLANNED_DATE_HEADER.search(date_header)
    ):
        description = f"Source records a denial or condition: Table row ({date_display}): {summary}"
    elif promise.search(cell_values_text):
        if _DEADLINE_MARKER.search(date_header) or _DEADLINE_MARKER.search(cell_values_text):
            description = f"Source states a promised deadline: Table row ({date_display}): {summary}"
        else:
            description = f"Source reports making a promise: Table row ({date_display}): {summary}"
    else:
        description = f"Source table row ({date_display}): {summary}"

    return [(start, end, written, description)]
