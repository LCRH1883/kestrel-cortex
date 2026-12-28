"""Visibility and logical coordinates shared by OpenDocument spreadsheets and text tables."""

import zipfile

from defusedxml import ElementTree
from defusedxml.common import DefusedXmlException

from caseorg_core.documents.detect import MAX_ODF_XML_BYTES, UnsupportedFile
from caseorg_core.documents.workbooks import MAX_COLUMNS

OFFICE = "{urn:oasis:names:tc:opendocument:xmlns:office:1.0}"
STYLE = "{urn:oasis:names:tc:opendocument:xmlns:style:1.0}"
TABLE = "{urn:oasis:names:tc:opendocument:xmlns:table:1.0}"
TEXT = "{urn:oasis:names:tc:opendocument:xmlns:text:1.0}"
MAX_EMPTY_REPEAT = 2_000_000
MAX_XML_DEPTH = 100


def repeat(node, attr: str) -> int:
    try:
        val = int(node.get(attr, "1"))
    except ValueError as exc:
        raise UnsupportedFile("OpenDocument contains a non-numeric repeat count.") from exc
    if not 1 <= val <= MAX_EMPTY_REPEAT:
        raise UnsupportedFile("OpenDocument repeat count exceeds safety limits.")
    return val


def _hidden(node):
    flag = node.get(TABLE + "display", "true").strip()
    if flag not in ("true", "false", "0", "1"):
        raise UnsupportedFile("Invalid OpenDocument table visibility.")
    return flag in ("false", "0")


def _axis(node, axis: str, folded=False, depth=0):
    """Walk header, body and nested groups in order, counting hidden rows and columns too."""
    if depth > MAX_XML_DEPTH:
        raise UnsupportedFile("OpenDocument table markup is nested too deeply.")
    tag = TABLE + "table-" + axis
    for child in node:
        if child.tag == tag:
            visibility = child.get(TABLE + "visibility", "visible").strip()
            if visibility not in ("visible", "collapse", "filter"):
                raise UnsupportedFile("Invalid OpenDocument row or column visibility.")
            yield child, folded or visibility != "visible"
        elif child.tag in (tag + "s", TABLE + "table-header-" + axis + "s", tag + "-group"):
            yield from _axis(child, axis, folded or _hidden(child), depth + 1)


def rows(table):
    return _axis(table, "row")


def hidden_columns(table) -> set[int]:
    hidden: set[int] = set()
    col = 1
    for node, folded in _axis(table, "column"):
        count = repeat(node, TABLE + "number-columns-repeated")
        if folded:
            hidden.update(range(col, min(col + count, MAX_COLUMNS + 1)))
        col += count
    return hidden


def _styles(path):
    """Read only the optional styles part of the package already checked at intake."""
    try:
        with zipfile.ZipFile(path) as archive:
            if "styles.xml" not in archive.namelist():
                return None
            if archive.getinfo("styles.xml").file_size > MAX_ODF_XML_BYTES:
                raise UnsupportedFile("OpenDocument styles.xml exceeds the size limit.")
            return ElementTree.fromstring(archive.read("styles.xml"), forbid_dtd=True,
                                          forbid_entities=True, forbid_external=True)
    except (DefusedXmlException, ElementTree.ParseError, zipfile.BadZipFile, KeyError, ValueError) as exc:
        raise UnsupportedFile("Cannot read OpenDocument styles safely.") from exc


def hidden_table_styles(path, root) -> set[str]:
    """Apply table styles from both package parts, including inherited visibility."""
    parents: dict[str, str] = {}
    specified: dict[str, bool] = {}
    for document in (_styles(path), root):
        if document is None:
            continue
        for group in (OFFICE + "styles", OFFICE + "automatic-styles"):
            for style in document.findall(group + "/" + STYLE + "style"):
                name = style.get(STYLE + "name")
                if not name or style.get(STYLE + "family") != "table":
                    continue
                parents[name] = style.get(STYLE + "parent-style-name", "")
                props = style.find(STYLE + "table-properties")
                if props is not None and TABLE + "display" in props.attrib:
                    specified[name] = _hidden(props)

    for name in parents:
        path_to_parent = []
        while name in parents and name not in specified:
            if len(path_to_parent) >= MAX_XML_DEPTH or name in path_to_parent:
                raise UnsupportedFile("Cannot resolve OpenDocument table styles.")
            path_to_parent.append(name)
            name = parents[name]
        for child in path_to_parent:
            specified[child] = specified.get(name, False)
    return {key for key, hidden in specified.items() if hidden}
