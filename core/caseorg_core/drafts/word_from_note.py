"""A Word version of a Markdown note: headings, quotes, lists, tables and paragraphs (no images or HTML)."""

from __future__ import annotations

import re

import docx

_HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
_QUOTE = re.compile(r"^\s{0,3}>\s?(.*)$")
_ITEM = re.compile(r"^(\s*)(?:([-*+])|(\d{1,9})[.)])\s+(.*)$")
_ROW = re.compile(r"^\s*\|(.+)\|\s*$")
_RULE = re.compile(r"^\s*:?-{3,}:?\s*$")
_CELL = re.compile(r"(?<!\\)\|")
_INLINE = re.compile(r"(\*\*|__)(.+?)\1|(\*|_)(.+?)\3|`([^`]+)`")
DEEPEST = 3  # Word's built-in list styles: "List Number", "List Number 2", "List Number 3"


def add_inline(paragraph, text: str) -> None:
    pos = 0
    for m in _INLINE.finditer(text):
        if m.start() > pos:
            paragraph.add_run(text[pos:m.start()])
        if m.group(2) is not None:
            paragraph.add_run(m.group(2)).bold = True
        elif m.group(4) is not None:
            paragraph.add_run(m.group(4)).italic = True
        else:
            paragraph.add_run(m.group(5)).font.name = "Courier New"
        pos = m.end()
    if pos < len(text):
        paragraph.add_run(text[pos:])


class _Lists:
    """Open lists by indent. Each new numbered list gets its own Word list, so it starts at its own number."""

    def __init__(self, document):
        self.document = document
        self.open: list[tuple[int, str, int | None]] = []  # indent, style kind, Word list id

    def close(self) -> None:
        self.open.clear()

    def add(self, indent: int, number: str | None, text: str) -> None:
        while self.open and indent < self.open[-1][0]:
            self.open.pop()
        kind = "List Number" if number else "List Bullet"
        if self.open and indent <= self.open[-1][0] + 1:
            if self.open[-1][1] != kind:
                self.open.pop()
                self._start(indent, kind, number)
        else:
            self._start(indent, kind, number)
        paragraph = self.document.add_paragraph(style=self._style(kind, len(self.open)))
        num_id = self.open[-1][2]
        if num_id is not None:
            num_pr = paragraph._p.get_or_add_pPr().get_or_add_numPr()
            num_pr.get_or_add_ilvl().val = 0
            num_pr.get_or_add_numId().val = num_id
        add_inline(paragraph, text)

    @staticmethod
    def _style(kind: str, depth: int) -> str:
        depth = min(depth, DEEPEST)
        return kind if depth <= 1 else f"{kind} {depth}"

    def _start(self, indent: int, kind: str, number: str | None) -> None:
        num_id = None
        if number:
            style = self.document.styles[self._style(kind, len(self.open) + 1)]
            numbering = self.document.part.numbering_part.element
            own = style.element.pPr.numPr.numId.val
            abstract = next(n for n in numbering.num_lst if n.numId == own).abstractNumId.val
            num = numbering.add_num(abstract)
            num.add_lvlOverride(ilvl=0).add_startOverride(int(number))
            num_id = num.numId
        self.open.append((indent, kind, num_id))


def _cells(line: str) -> list[str]:
    return [c.strip().replace("\\|", "|") for c in _CELL.split(_ROW.match(line).group(1))]


def _table(document, rows: list[list[str]]) -> None:
    head = len(rows) > 1 and all(_RULE.match(c) for c in rows[1])
    if head:
        del rows[1]
    table = document.add_table(rows=len(rows), cols=max(len(r) for r in rows))
    table.style = "Table Grid"
    for r, cells in enumerate(rows):
        for c, text in enumerate(cells):
            paragraph = table.cell(r, c).paragraphs[0]
            add_inline(paragraph, text)
            if head and r == 0:
                for run in paragraph.runs:
                    run.bold = True


def build(title: str, markdown: str):
    """A python-docx document for the note."""
    document = docx.Document()
    document.core_properties.title = title[:250]
    document.core_properties.author = ""
    lists = _Lists(document)
    para: list[str] = []
    rows: list[list[str]] = []

    def flush() -> None:
        if para:
            add_inline(document.add_paragraph(), " ".join(x.strip() for x in para))
            para.clear()
        if rows:
            _table(document, rows)
            rows.clear()

    lines = markdown.splitlines()
    for i, line in enumerate(lines):
        if _ROW.match(line):
            if not rows:
                flush()
                lists.close()
            rows.append(_cells(line))
            continue
        if rows or not line.strip():
            flush()
        if not line.strip():
            continue  # a blank line between two items does not end their list
        item = _ITEM.match(line)
        if item and (lists.open or len(item.group(1)) <= 3):
            flush()
            lists.add(len(item.group(1).expandtabs(4)), item.group(3), item.group(4).strip())
            continue
        if not (line[:1].isspace() and lists.open):
            lists.close()
        if m := _HEADING.match(line):
            flush()
            level = len(m.group(1))
            document.add_heading(m.group(2).strip(), level=0 if (level == 1 and i == 0) else min(level, 9))
        elif m := _QUOTE.match(line):
            flush()
            if m.group(1).strip():
                add_inline(document.add_paragraph(style="Quote"), m.group(1).strip())
        else:
            para.append(line)
    flush()
    return document
