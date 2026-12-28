"""Read, build and score the layout sets: documents whose dates stand in a heading, a column or a labelled field.

The files are plain text so that a person can check them; tests/fixtures/matching-sets/README.md explains the format.
``dev`` files are for tuning. ``final_`` files are for one last measurement, and their misses are never printed.
"""

from __future__ import annotations

import io
import subprocess
import tempfile
from dataclasses import dataclass, field, replace
from datetime import date
from pathlib import Path

import matching_set_files as sets

FORMATS = ("docx", "pdf")


@dataclass
class Layout:
    id: str
    lang: str
    format: str
    kind: str
    on: date | None = None
    parts: list = field(default_factory=list)  # a paragraph (str) or a table (list of rows of cells)
    events: list = field(default_factory=list)  # (When, words)

    @property
    def cells(self):
        for part in self.parts:
            if isinstance(part, str):
                yield part
            else:
                yield from (cell for row in part for cell in row)


def read(path: Path, lang: str) -> list[Layout]:
    documents: list[Layout] = []
    for number, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            table_open = False
            continue
        where = f"{path.name}:{number}"
        if line.startswith("= "):
            name, file_format, kind = line[2:].split()
            if file_format not in FORMATS:
                raise sets.SetError(f"{where}: unknown format {file_format}")
            documents.append(Layout(name, lang, file_format, kind))
            table_open = False
            continue
        document = documents[-1]
        if line.startswith("@ "):
            document.on = date.fromisoformat(line[2:].strip())
        elif line.startswith("> "):
            written, words = (part.strip() for part in line[2:].split("|", 1))
            if sum(cell.count(words) for cell in document.cells) != 1:
                raise sets.SetError(f"{where}: the words must stand in the document exactly once")
            document.events.append((sets.when(written), words))
        elif line.startswith("|"):
            row = [cell.strip() for cell in line.strip().removeprefix("|").removesuffix("|").split("|")]
            if not table_open:
                document.parts.append([])
            elif len(row) != len(document.parts[-1][0]):
                raise sets.SetError(f"{where}: this row has another number of cells")
            document.parts[-1].append(row)
            table_open = True
        else:
            document.parts.append(line)
            table_open = False
    if len({document.id for document in documents}) != len(documents):
        raise sets.SetError(f"{path.name}: an id is used twice")
    return documents


def _word(document: Layout) -> bytes:
    import docx
    from docx.oxml.ns import qn

    file, out = docx.Document(), io.BytesIO()
    if document.lang == "ko":
        file.styles["Normal"].element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"), "Noto Sans CJK KR")
    for part in document.parts:
        if isinstance(part, str):
            file.add_paragraph(part)
            continue
        table = file.add_table(rows=0, cols=len(part[0]), style="Table Grid")
        for row in part:
            for cell, text in zip(table.add_row().cells, row, strict=True):
                cell.text = text
    file.save(out)
    return out.getvalue()


def files(documents) -> dict[str, tuple[str, bytes]]:
    """A Word file for each document, or the PDF an office program makes of it."""
    made = {document.id: (f"{document.id}.docx", _word(document)) for document in documents}
    wanted = [document.id for document in documents if document.format == "pdf"]
    if wanted:
        with tempfile.TemporaryDirectory(prefix="layout-sets-") as name:
            folder = Path(name)
            for one in wanted:
                (folder / f"{one}.docx").write_bytes(made[one][1])
            for at in range(0, len(wanted), 40):  # a very long list is cut short without an error
                subprocess.run(
                    ["soffice", f"-env:UserInstallation=file://{folder}/profile", "--headless", "--convert-to", "pdf",
                     "--outdir", str(folder), *(str(folder / f"{one}.docx") for one in wanted[at:at + 40])],
                    check=True, capture_output=True, timeout=600,
                )
            for one in wanted:
                made[one] = (f"{one}.pdf", (folder / f"{one}.pdf").read_bytes())
    return made


def _plain(text: str) -> str:
    return "".join(text.split()).casefold()


def _shown(expected: str, shown: str) -> bool:
    """True when the words are shown. A cell wrapped beside another one mixes with it, so most of its letter pairs are enough."""
    expected, shown = _plain(expected), _plain(shown)
    pairs = [expected[n:n + 2] for n in range(len(expected) - 1)]
    return expected in shown or len(pairs) >= 8 and sum(pair in shown for pair in pairs) >= .8 * len(pairs)


def score(rows) -> dict[str, sets.Tally]:
    """``rows``: (document, [(When, shown words)]). A suggestion is right when its words and its day belong together.

    One that asks which of two days "03/04/2025" is states no day. It is counted apart.
    """
    tallies: dict[str, sets.Tally] = {}
    for document, offered in rows:
        groups = [tallies.setdefault(name, sets.Tally()) for name in
                  ("all", document.lang, f"{document.lang} {document.format}", f"{document.lang} {document.kind}")]
        left = list(document.events)
        asks = sum(value.mark == "ambiguous" for value, _ in offered)
        offered = [row for row in offered if row[0].mark != "ambiguous"]
        for tally in groups:
            tally.expected += len(left)
            tally.offered += len(offered)
            tally.asked += asks
        for value, words in offered:
            same = [event for event in document.events if _shown(event[1], words)]
            hit = next((event for event in same if value.allows(event[0])), None)
            for tally in groups:
                if hit is None:
                    tally.wrong += 1
                    tally.misses.append(f"{document.id} {value} {words[:160]!r}")
                else:
                    tally.right += 1
                    tally.wider += replace(value, about=False) != replace(hit[0], about=False)
                    tally.found += hit in left
            if hit in left:
                left.remove(hit)
        for value, words in left:
            for tally in groups:
                tally.missing.append(f"{document.id} {document.format} {document.kind} {value} {words!r}")
    return tallies
