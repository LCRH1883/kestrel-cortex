"""The words of a Word draft, for search, quotation checks and the masked view.

Word's "current" view: inserted and moved-in text counts, deleted and moved-away text does not. Paragraphs, tables,
fill-in boxes and text boxes come in document order, one paragraph per line and one table row per line; footnotes and
endnotes follow the body in the order they are cited. Comments, headers and footers are not part of the text.
"""

from __future__ import annotations

import posixpath

from docx.oxml.ns import qn
from lxml import etree

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
FALLBACK = "{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback"
_GONE = (W + "del", W + "moveFrom")
_SKIP = (*_GONE, W + "pPr", W + "rPr", W + "sdtPr", W + "rt", FALLBACK)
_BREAKS = (W + "br", W + "cr")
_BOX = W + "txbxContent"


def paragraph_text(p, boxes: list | None = None) -> str:
    """One paragraph's words. Text boxes anchored in it are not part of it; they are added to ``boxes``."""
    out: list[str] = []

    def walk(el) -> None:
        for child in el:
            tag = child.tag
            if not isinstance(tag, str) or tag in _SKIP:
                continue
            if tag == _BOX:
                if boxes is not None:
                    boxes.append(child)
            elif tag == W + "t":
                out.append(child.text or "")
            elif tag == W + "tab":
                out.append("\t")
            elif tag == W + "noBreakHyphen":
                out.append("-")
            elif tag in _BREAKS:
                out.append("\n")
            else:
                walk(child)

    walk(p)
    return "".join(out)


def _rows(tbl):
    """The table's own rows, not those of a table inside a cell; rows deleted under tracking are left out."""
    for child in tbl:
        if child.tag == W + "tr":
            if child.find(f"{W}trPr/{W}del") is None:
                yield child
        elif child.tag in (W + "sdt", W + "sdtContent", W + "customXml"):
            yield from _rows(child)


def _cells(row):
    for child in row:
        if child.tag == W + "tc":
            yield child
        elif child.tag in (W + "sdt", W + "sdtContent", W + "customXml"):
            yield from _cells(child)


def lines_of(container) -> list[str]:
    """The lines of a body, cell, note, fill-in box or text box."""
    lines: list[str] = []
    for child in container:
        tag = child.tag
        if not isinstance(tag, str) or tag in _SKIP:
            continue
        if tag == W + "p":
            boxes: list = []
            lines.append(paragraph_text(child, boxes))
            for box in boxes:
                lines += lines_of(box)
        elif tag == W + "tbl":
            for row in _rows(child):
                cells = (" ".join(line for line in lines_of(cell) if line.strip()).strip() for cell in _cells(row))
                lines.append(" | ".join(cells))
        elif tag != W + "sectPr":
            lines += lines_of(child)  # sdt, customXml and the like only wrap the blocks inside them
    return lines


def note_lines(document) -> list[str]:
    """The cited footnotes, then endnotes, each once and in the order the body cites them."""
    lines: list[str] = []
    for kind in ("footnote", "endnote"):
        root = _related(document.part, kind + "s")
        if root is None:
            continue
        notes = {note.get(W + "id"): note for note in root.iter(W + kind)}
        for ref in document.element.body.iter(W + f"{kind}Reference"):
            if any(a.tag in (*_GONE, FALLBACK) for a in ref.iterancestors()):
                continue
            note = notes.pop(ref.get(W + "id"), None)
            if note is not None:
                lines += [line.strip() for line in lines_of(note) if line.strip()]
    return lines


def _related(part, kind: str):
    for rel in part.rels.values():
        if not rel.is_external and posixpath.basename(rel.reltype) == kind:
            parser = etree.XMLParser(resolve_entities=False, no_network=True)
            try:
                return etree.fromstring(rel.target_part.blob, parser)
            except etree.XMLSyntaxError:
                return None
    return None


def document_lines(document) -> list[str]:
    """Every line of a python-docx document's body, then its notes."""
    lines = lines_of(document.element.find(qn("w:body")))
    notes = note_lines(document)
    return [*lines, "", *notes] if notes else lines
