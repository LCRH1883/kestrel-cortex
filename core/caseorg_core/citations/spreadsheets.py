"""Format the exact visible cells intersected by a pinned, code-point text range."""

import re

from openpyxl.utils import get_column_letter


def sheet_reference(title: str, address: str) -> str:
    """Use Excel's apostrophe escaping for names containing spaces or punctuation."""
    if not re.fullmatch(r"[^\W\d][\w.]*", title) or re.fullmatch(r"[a-zA-Z]{1,3}\d+", title):
        title = "'" + title.replace("'", "''") + "'"
    return f"{title}!{address}"


def cell_ranges(block, start, end) -> list[str]:
    """Keep gaps in the selection. Hidden columns and blank cells have zero-length spans."""
    if block.block_type != "sheet_row" or not (
        isinstance(start, int) and isinstance(end, int) and 0 <= start < end <= len(block.text)
    ):
        return []
    geometry = getattr(block, "sheet_geometry", None)
    if geometry is None:
        geometry = block.geometry
    if not isinstance(geometry, dict):
        return []
    cells, row, sheet = geometry.get("cells"), geometry.get("row"), geometry.get("sheet")
    if (type(row) is not int or type(sheet) is not int or min(sheet, row) < 1 or block.block_key != f"s{sheet}:r{row}"
            or not isinstance(cells, list) or len(cells) > 256):
        return []

    runs = []
    offset = 0
    for index, span in enumerate(cells, 1):
        if (not isinstance(span, (list, tuple)) or len(span) != 2 or type(span[0]) is not int or span[0] != offset
                or type(span[1]) is not int or not offset <= span[1] <= len(block.text)
                or (offset and block.text[offset - 1] != "\t")):
            return []
        left, right = span
        offset = right + 1
        if left >= end or right <= start or left == right:
            continue
        if runs and runs[-1][1] == index - 1:
            runs[-1][1] = index
        else:
            runs.append([index, index])
    if offset != len(block.text) + 1:
        return []
    return [
        f"{get_column_letter(a)}{row}" + (f":{get_column_letter(b)}{row}" if b != a else "")
        for a, b in runs
    ]


def range_label(block, ranges) -> str:
    title = (block.heading_path or [""])[0]
    if not isinstance(title, str) or not title or not ranges:
        return ""
    label = ", ".join(sheet_reference(title, address) for address in ranges)
    if block.line_start:
        start, end = block.line_start, block.line_end or block.line_start
        label += f" (line {start})" if start == end else f" (lines {start}–{end})"
    return label


def pinned_ranges(anchor, blocks) -> list[dict]:
    """Addresses are derived only from the anchor's own generation, never a newer reading."""
    locations = []
    for segment in anchor.segments or []:
        if not isinstance(segment, dict) or type(segment.get("block_id")) is not int:
            return []
        block = blocks.get(segment.get("block_id"))
        if not block or block.run_id != anchor.run_id or block.block_key != segment.get("block_key"):
            return []
        ranges = cell_ranges(block, segment.get("start"), segment.get("end"))
        label = range_label(block, ranges)
        if not label:
            return []
        locations.append({"block_id": block.pk, "sheet": block.heading_path[0], "ranges": ranges, "label": label})
    return locations
