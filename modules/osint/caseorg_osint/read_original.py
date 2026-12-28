"""A bounded, deterministic first reading. The stored page text is the citation surface."""

import codecs
import json
from html.parser import HTMLParser
import os
from pathlib import Path
import subprocess
import sys
from typing import NamedTuple

TEXT_LIMIT = 1_000_000
PAGE_LIMIT = 80_000
MAX_PAGES = 200
TEXT_TYPES = {".txt", ".text", ".md", ".csv", ".tsv", ".log", ".json", ".xml", ".html", ".htm"}
DOCUMENT_TYPES = {".docx", ".xlsx", ".eml", ".msg"}
UNREAD = "This file could not be read. It may be damaged, password protected or too large."
OLDER = {
    ".doc": "Older Word files (.doc) cannot be read here. Save a copy as .docx and preserve that too.",
    ".xls": "Older Excel files (.xls) cannot be read here. Save a copy as .xlsx and preserve that too.",
}


class Reading(NamedTuple):
    status: str
    pages: list
    labels: list = ()  # what a page is when it is not a printed page, such as a sheet or an email
    rows: list = ()  # per page, [text offset, spreadsheet row]
    note: str = ""  # what the reading leaves out


class PageText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "head", "template"}:
            self.hidden += 1
        elif not self.hidden and tag in {"p", "div", "h1", "h2", "h3", "h4", "li", "br", "tr", "article"}:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in {"script", "style", "head", "template"} and self.hidden:
            self.hidden -= 1

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def pdf_pages(path):
    """The worker has memory/CPU and page/character limits, and never fetches linked content."""
    try:
        result = subprocess.run(
            [sys.executable, "-m", "caseorg_osint.pdf_reading", str(Path(path).absolute())],
            # A checkout's manage.py extends sys.path only in the parent process.
            cwd=Path(__file__).resolve().parent.parent,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=15, check=True,
        )
        reading = json.loads(result.stdout)
        return reading["status"], reading["pages"]
    except (OSError, subprocess.SubprocessError, ValueError):
        return "unavailable", []


def run_reader(module, *args, timeout, **options):
    """Run one untrusted-file parser apart from the server. Each module sets its own memory and CPU limits."""
    return subprocess.run(
        [sys.executable, "-m", "caseorg_osint." + module, *args], cwd=Path(__file__).resolve().parent.parent,
        env={**os.environ, "PYTHONPATH": os.pathsep.join(p for p in sys.path if p)},
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=timeout, check=True, **options,
    ).stdout


def document_pages(path, extension):
    """Word, Excel and email parsers run apart from the server, with memory, CPU and time limits."""
    try:
        reading = json.loads(run_reader("document_reading", str(Path(path).absolute()), extension, timeout=22))
    except (OSError, subprocess.SubprocessError, ValueError):
        return Reading("unavailable", [], note=UNREAD)
    return Reading(**{"pages": [], **reading})


def initial_reading(path, filename):
    with path.open("rb") as stream:
        head = stream.read(5)
        if head == b"%PDF-":
            return Reading(*pdf_pages(path))
        extension = Path(filename).suffix.lower()
        if extension in DOCUMENT_TYPES:
            return document_pages(path, extension)
        if extension not in TEXT_TYPES:
            return Reading("unavailable", [], note=OLDER.get(extension, ""))
        stream.seek(0)
        raw = stream.read(TEXT_LIMIT * 4 + 1)
    truncated = len(raw) > TEXT_LIMIT * 4
    try:
        text = codecs.getincrementaldecoder("utf-8-sig")().decode(raw[:TEXT_LIMIT * 4], final=not truncated)
    except UnicodeDecodeError:
        return Reading("unavailable", [])
    return Reading(*text_reading(text, extension, truncated))


def text_reading(text, extension, truncated=False):
    if "\x00" in text:
        return "unavailable", []
    if extension in {".html", ".htm"}:
        parser = PageText()
        try:
            parser.feed(text)
            parser.close()
        except (ValueError, AssertionError):
            return "unavailable", []
        text = "".join(parser.parts).strip()
    # Normalized line endings are consistent with the browser's text selection.
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if not text.strip():
        return "unavailable", []
    truncated = truncated or len(text) > TEXT_LIMIT
    text = text[:TEXT_LIMIT]
    # Plain text is one reading, split into bounded consecutive sections for the reader.
    return ("partial" if truncated else "ready"), [text[i:i + PAGE_LIMIT] for i in range(0, len(text), PAGE_LIMIT)]
