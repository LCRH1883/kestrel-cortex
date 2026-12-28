"""Inline visibility and the logical locations of cells in a saved HTML table."""

import re

from caseorg_core.documents.workbooks import MAX_CELLS, MAX_COLUMNS, MAX_ROWS

_COMMENT = re.compile(r"/\*.*?(?:\*/|\Z)", re.S)
_IMPORTANT = re.compile(r"!\s*important\s*$", re.I)


def hidden(el) -> bool:
    """Check the hidden attribute and inline declarations, without loading stylesheets."""
    if el.get("hidden") is not None:
        return True
    if not el.get("style"):
        return False
    values = {}
    for declaration in _COMMENT.sub(" ", el.get("style", "")).lower().split(";"):
        prop, _, raw = declaration.partition(":")
        name = prop.strip()
        if name not in ("display", "visibility", "mso-hide"):
            continue
        value, important = _IMPORTANT.subn("", raw)
        if name not in values or important >= values[name][1]:
            values[name] = (value.strip(), important)
    return any(values[name][0] in options for name, options in (
        ("display", ("none",)), ("visibility", ("hidden", "collapse")), ("mso-hide", ("all",))
    ) if name in values)


def remove_hidden(document):
    """Remove hidden material before sanitizing can strip the property that hid it."""
    for el in list(document.iter()):
        if not isinstance(el.tag, str) or not hidden(el):
            continue
        if el is document or el.tag in ("body", "tr", "td", "th", "thead", "tbody", "tfoot"):
            # Keep an empty cell in place so following columns still match their headings.
            spans = {name: el.get(name) for name in ("colspan", "rowspan") if el.get(name)}
            el.clear(keep_tail=True)
            el.attrib.update(spans)
        elif el.getparent() is not None:
            el.drop_tree()  # preserves visible text after the element


def _groups(table):
    """A zero row span ends with its own group, including an implied body of consecutive rows."""
    group = []
    for child in table:
        if child.tag == "tr":
            group.append(child)
        elif child.tag in ("thead", "tbody", "tfoot"):
            if group:
                yield group
                group = []
            yield child.findall("tr")
    if group:
        yield group


def _span(cell, name):
    raw = cell.get(name, "1").strip()
    return int(raw) if re.fullmatch(r"[0-9]{1,5}", raw) else -1


def _positions(table, number):
    """{cell: [table, row, column, last row]}. A malformed table keeps its text without inferred positions."""
    positions = {}
    row = 0
    for group in _groups(table):
        group_end = row + len(group)
        if group_end > MAX_ROWS:
            return {}
        occupied = {}
        for tr in group:
            row += 1
            col = 1
            for cell in tr:
                if cell.tag not in ("td", "th"):
                    continue
                while occupied.get(col, 0) >= row:
                    col += 1
                width, height = _span(cell, "colspan"), _span(cell, "rowspan")
                if (width < 1 or col + width - 1 > MAX_COLUMNS or not 0 <= height <= 65534
                        or len(positions) >= MAX_CELLS):
                    return {}
                last = min(group_end, row + height - 1) if height else group_end
                for slot in range(col, col + width):
                    if occupied.get(slot, 0) >= row:
                        return {}  # cell overlaps another from a previous row
                    occupied[slot] = last
                positions[cell] = [number, row, col, last]
                col += width
    return positions


def positions_in(document):
    positions = {}
    for number, table in enumerate(document.iter("table"), start=1):
        positions.update(_positions(table, number))
        if len(positions) > MAX_CELLS:
            return {}
    return positions
