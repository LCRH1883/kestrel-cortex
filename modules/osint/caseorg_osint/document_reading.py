"""Read Word, Excel and email text in a bounded helper process. Linked content is never fetched."""

import json
from pathlib import Path
import re
import resource
import sys
from types import SimpleNamespace
import zipfile

from .read_original import MAX_PAGES, PAGE_LIMIT, TEXT_LIMIT

MAX_PACKAGE_BYTES = 200 * 1024 * 1024
CELL = re.compile(r"\.r\d+\.c\d+$")
NOTE_LABELS = {"footnote": "Footnotes", "endnote": "Endnotes", "comment": "Comments"}


class Unreadable(Exception):
    """The message explains to the analyst why there is no text."""


def _clean(text):
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "")
    return text.encode("utf-8", "replace").decode()


def _count(number, noun, plural=None):
    return f"{number:,} {noun if number == 1 else plural or noun + 's'}"


class Pages:
    """Bounded pages. `rows` pairs a text offset with the spreadsheet row that starts there."""

    def __init__(self):
        self.pages, self.labels, self.rows = [], [], []
        self.remaining = TEXT_LIMIT
        self.partial = False

    def add(self, label, lines):
        text, rows, part = "", [], 1

        def close():
            nonlocal text, rows, part
            if text.strip() and self.remaining > 0:
                if len(self.pages) >= MAX_PAGES:
                    self.partial = True
                else:
                    self.partial |= len(text) > self.remaining
                    text = text[:self.remaining]
                    self.remaining -= len(text)
                    self.pages.append(text)
                    self.labels.append((label if part == 1 else f"{label} (part {part})")[:200])
                    self.rows.append([mark for mark in rows if mark[0] < len(text)])
                    part += 1
            elif text.strip():
                self.partial = True
            text, rows = "", []

        for line, row in lines:
            line = _clean(line)
            if text and len(text) + len(line) + 1 > PAGE_LIMIT:
                close()
            while len(line) > PAGE_LIMIT:
                if row is not None:
                    rows.append([0, row])
                text, line = line[:PAGE_LIMIT], line[PAGE_LIMIT:]
                close()
            if row is not None:
                rows.append([len(text), row])
            text += line + "\n"
        close()


def read_word(path):
    from caseorg_core.extraction.docx_sections import sections_of

    with zipfile.ZipFile(path) as package:
        parts = package.infolist()
        if len(parts) > 5000 or sum(p.file_size for p in parts) > MAX_PACKAGE_BYTES:
            raise Unreadable("This Word file is too large to read here.")
        names = {p.filename for p in parts}
        body = package.read("word/document.xml") if "word/document.xml" in names else b""
        margins = any(
            re.fullmatch(r"word/(header|footer)\d*\.xml", name) and b"<w:t" in package.read(name) for name in names
        )
    sections, stats = sections_of(Path(path))
    groups = {"Document text": []}
    previous = None
    for section in sections:
        lines = groups.setdefault(NOTE_LABELS.get(section.type, "Document text"), [])
        text = _clean(section.text)
        row = section.key.rpartition(".c")[0] if CELL.search(section.key) else None
        if row and row == previous:
            lines[-1] += "\t" + text.replace("\n", " ")
        elif row:
            same_table = previous and previous.rpartition(".r")[0] == row.rpartition(".r")[0]
            lines += ([] if same_table or not lines else [""]) + [text.replace("\n", " ")]
        else:
            lines += ([""] if lines else []) + [text]
        previous = row
    pages = Pages()
    for label, lines in groups.items():
        pages.add(label, ((line, None) for line in lines))
    notes = []
    if stats["deleted_runs"] or stats["inserted_runs"]:
        notes.append("This file has tracked changes. The reading keeps insertions and leaves out "
                     f"{_count(stats['deleted_runs'], 'deletion')}.")
    if stats["hidden_runs"]:
        notes.append(f"{_count(stats['hidden_runs'], 'hidden text run')} left out of the reading.")
    missing = [name for name, found in (("headers or footers", margins), ("text boxes", b"txbxContent" in body),
                                        ("images", any(n.startswith("word/media/") for n in names))) if found]
    if missing:
        notes.append(f"Text in {', '.join(missing)} is not included.")
    return pages, notes


def read_workbook(path):
    from openpyxl.utils import column_index_from_string

    from caseorg_core.documents.errors import UnsupportedFile
    from caseorg_core.extraction.xlsx_rows import HIDDEN_GROUPS, read_xlsx

    result = SimpleNamespace(sections=[], details={"characters": 0, "cells": 0}, tool_versions={})
    try:
        read_xlsx(Path(path), result, HIDDEN_GROUPS, time_limit=18)
    except UnsupportedFile as exc:
        raise Unreadable(str(exc)) from exc
    details = result.details
    hidden = details["hidden_locations"]
    sheets = {}
    for section in result.sections:
        geometry = section.geometry
        cells = [section.text[start:end] for start, end in geometry["cells"]]
        for letter, facts in geometry["attributes"].items():
            if facts["type"] == "f" and facts.get("cached"):
                cells[column_index_from_string(letter) - 1] = facts["cached"]
        line = "\t".join(" ".join(cell.split("\n")) for cell in cells).rstrip("\t")
        concealed = "state" in hidden.get(str(geometry["sheet"]), {})
        label = f"{'Hidden sheet' if concealed else 'Sheet'} “{section.heading_path[0]}”"
        sheets.setdefault((geometry["sheet"], label), []).append((line, geometry["row"]))
    pages = Pages()
    for (_, label), lines in sheets.items():
        pages.add(label, lines)
    notes = []
    concealed = [_count(details[key], noun) for key, noun in (
        ("hidden_sheets", "hidden sheet"), ("hidden_rows", "hidden row"), ("hidden_columns", "hidden column"),
    ) if details[key]]
    if concealed:
        notes.append(f"The reading includes content Excel hides: {', '.join(concealed)}.")
    saved = details["formulas"] - details["missing_formula_results"]
    if saved:
        notes.append(f"{_count(saved, 'formula cell')} shown as the result saved in the file.")
    if details["missing_formula_results"]:
        notes.append(f"{_count(details['missing_formula_results'], 'formula')} had no saved result, "
                     "so the formula itself is shown.")
    if details["covered_cells"]:
        notes.append(f"{_count(details['covered_cells'], 'cell')} underneath merged cells left out of the reading.")
    return pages, notes


def _size(size):
    return f"{size:,} bytes" if size < 1024 else f"{size / 1024:,.0f} KiB"


def parse_email(path, extension):
    from caseorg_core.correspondence.parsers import eml, msg

    try:
        return msg.parse(Path(path)) if extension == ".msg" else eml.parse(Path(path).read_bytes())
    except eml.ParseFailed as exc:
        raise Unreadable(exc.message) from exc


def attached_parts(message):
    return [p for p in message.parts if p.role in ("attachment", "embedded_message")
            or (p.role == "inline" and p.filename_raw)]


def read_email(path, extension):
    from caseorg_core.correspondence.parsers import eml

    message = parse_email(path, extension)
    if not (message.participants or message.date_raw or message.subject):
        raise Unreadable("This file has no email headers.")
    pages = Pages()
    body = "" if message.status == "blocked" else "".join(s.text for s in message.sections if s.segment != "header")
    text = eml.header_summary(message) + ("\n\n" + body.strip("\n") if body.strip() else "")
    pages.add("Email", ((line, None) for line in text.split("\n")))
    notes = []
    defects = {d["defect"] for d in message.defects}
    if message.status == "blocked":
        pages.partial = True
        notes.append(message.status_message)
    elif message.status == "partial":
        pages.partial = True
        notes.append("Some parts of this email could not be read.")
    elif "signature is present" in message.status_message:
        notes.append(message.status_message)
    if "NoTransportHeaders" in defects:
        notes.append("Outlook kept no delivery headers. Names and dates come from the saved message fields.")
    attached = attached_parts(message)
    if attached:
        shown = ", ".join(
            f"{_clean(p.filename_raw) or 'unnamed'}{f' ({_size(p.size)})' if p.size is not None else ''}"
            for p in attached[:20])
        more = f" and {len(attached) - 20} more" if len(attached) > 20 else ""
        notes.append(f"{_count(len(attached), 'attachment')} not included in this reading: {shown}{more}.")
    return pages, notes


def read(path, extension):
    try:
        if extension == ".docx":
            pages, notes = read_word(path)
        elif extension == ".xlsx":
            pages, notes = read_workbook(path)
        else:
            pages, notes = read_email(path, extension)
    except Unreadable as exc:
        return {"status": "unavailable", "note": str(exc)}
    status = "unavailable" if not pages.pages else "partial" if pages.partial else "ready"
    return {"status": status, "pages": pages.pages, "labels": pages.labels, "rows": pages.rows,
            "note": "\n".join(notes)}


if __name__ == "__main__":
    resource.setrlimit(resource.RLIMIT_CPU, (20, 20))
    if sys.platform.startswith("linux"):
        resource.setrlimit(resource.RLIMIT_AS, (1024 * 1024**2, 1024 * 1024**2))
    print(json.dumps(read(sys.argv[1], sys.argv[2]), ensure_ascii=True))
