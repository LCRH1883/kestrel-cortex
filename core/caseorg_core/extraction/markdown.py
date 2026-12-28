"""Markdown reading: source bytes kept as imported; blocks by heading/paragraph with line ranges.

Parsed with markdown-it-py (CommonMark + tables) with raw HTML *disabled*, so
inline or block HTML is plain text in the blocks and never markup. Block text
is the plain reading text (inline markup removed; soft breaks become spaces,
hard breaks newlines). Keys are "L<first line>" (plus ".c<N>" for table
cells), stable for the same bytes and pipeline. Lines are 1-based, inclusive.
"""

import codecs
import re
from datetime import date

from markdown_it import MarkdownIt
from markdown_it import __version__ as MDIT_VERSION

from . import pdf
from .pdf import Extracted, SectionText

PIPELINE = "md-v4"
MAX_SOURCE_CHARS = 4_000_000


def decode(raw: bytes) -> tuple[str, dict]:
    facts: dict = {}
    if raw.startswith(codecs.BOM_UTF8):
        text, facts["encoding"], facts["bom"] = raw[3:].decode("utf-8", errors="replace"), "utf-8", True
    elif raw.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        text, facts["encoding"], facts["bom"] = raw.decode("utf-16", errors="replace"), "utf-16", True
    else:
        try:
            text, facts["encoding"] = raw.decode("utf-8"), "utf-8"
        except UnicodeDecodeError:
            try:
                text, facts["encoding"] = raw.decode("cp949"), "cp949"
            except UnicodeDecodeError:
                text, facts["encoding"] = raw.decode("cp1252", errors="replace"), "cp1252"
    crlf = text.count("\r\n")
    counts = {"crlf": crlf, "cr": text.count("\r") - crlf, "lf": text.count("\n") - crlf}
    kinds = [name for name, count in counts.items() if count]
    facts["line_endings"] = "mixed" if len(kinds) > 1 else next(iter(kinds), "none")
    facts["lines"] = sum(counts.values()) + int(bool(text) and not text.endswith(("\r", "\n")))
    return text, facts


def source_text(raw: bytes) -> tuple[str, dict]:
    """Decoded source for display, line endings normalized to LF (line numbers unchanged)."""
    text, facts = decode(raw)
    return text.replace("\r\n", "\n").replace("\r", "\n"), facts


def parser() -> MarkdownIt:
    return MarkdownIt("commonmark", {"html": False, "linkify": False, "typographer": False}).enable("table")


def _inline_text(token) -> str:
    out: list[str] = []
    for child in token.children or []:
        t = child.type
        if t == "image":
            continue  # alt text is not body text; the preview shows a placeholder
        if t in ("text", "code_inline", "html_inline"):
            out.append(child.content)
        elif t == "softbreak":
            out.append(" ")
        elif t == "hardbreak":
            out.append("\n")
    return "".join(out).strip()


def _date_prefix(line, content):
    """Recover only verified date text consumed as ordered list markers."""
    match = re.match(r"^ {0,3}((\d{4})\.\s+(\d{1,2})\.\s*(\d{1,2})\.(?=\s|$))", line)
    if not match:
        return ""
    try:
        date(int(match[2]), int(match[3]), int(match[4]))
    except ValueError:
        return ""
    first = content.partition("\n")[0].strip()
    if not first or not line.rstrip().endswith(first):
        return ""
    # CommonMark may consume only the year, or all three numbers.
    prefix = line.rstrip()[:-len(first)].lstrip()
    return prefix if prefix and match[1].startswith(prefix.rstrip()) else ""


def blocks_of(text: str) -> list[SectionText]:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    tokens = parser().parse(text)
    lines = text.split("\n")
    out: list[SectionText] = []
    headings: list[tuple[int, str]] = []
    stack: list[str] = []  # open container types: list_item, blockquote, table cell
    cell_index: dict[int, int] = {}
    pending_heading: int | None = None
    keys: set[str] = set()

    def add(key: str, kind: str, body: str, start: int, end: int):
        if not body:
            return
        while key in keys:
            key += "'"
        keys.add(key)
        out.append(SectionText(key=key, type=kind, text=body, heading_path=[t for _, t in headings],
                               line_start=start + 1, line_end=max(start + 1, end)))

    for i, tok in enumerate(tokens):
        t = tok.type
        if t == "heading_open":
            pending_heading = int(tok.tag[1])
        elif t == "heading_close":
            pending_heading = None
        elif t in ("list_item_open", "blockquote_open"):
            stack.append(t[:-5])
        elif t in ("list_item_close", "blockquote_close"):
            if stack:
                stack.pop()
        elif t == "tr_open":
            cell_index[tok.map[0] if tok.map else i] = 0
            row_line = tok.map[0] if tok.map else None
            stack.append(f"tr:{row_line}")
        elif t == "tr_close":
            if stack:
                stack.pop()
        elif t == "inline":
            body = _inline_text(tok)
            line_map = tok.map or (tokens[i - 1].map if i and tokens[i - 1].map else [0, 0])
            start, end = line_map
            if "list_item" in stack and body:
                body = _date_prefix(lines[start], tok.content) + body
            if "blockquote" in stack:
                add(f"L{start + 1}", "quote", body, start, end)
            elif pending_heading is not None:
                level = pending_heading
                headings[:] = [h for h in headings if h[0] < level]
                add(f"L{start + 1}", "heading", body, start, end)
                if body:
                    headings.append((level, body[:200]))
            elif stack and stack[-1].startswith("tr:"):
                row_line = stack[-1][3:]
                row = int(row_line) if row_line not in ("", "None") else start
                cell_index[row] = cell_index.get(row, 0) + 1
                add(f"L{row + 1}.c{cell_index[row]}", "table_cell", body, row, row + 1)
            else:
                kind = "list_item" if "list_item" in stack else "paragraph"
                add(f"L{start + 1}", kind, body, start, end)
        elif t in ("fence", "code_block"):
            start, end = tok.map or (0, 0)
            add(f"L{start + 1}", "preformatted", tok.content.rstrip("\n"), start, end)
        elif t == "html_block":  # unreachable with html disabled; kept as text if a preset enables it
            start, end = tok.map or (0, 0)
            add(f"L{start + 1}", "paragraph", tok.content.strip(), start, end)
    return out


def extract(src, expected_sha256: str, work_dir, languages: str = "eng+kor") -> Extracted:
    pdf.verify_original(src, expected_sha256)
    raw = src.read_bytes()
    text, facts = decode(raw)
    if "\0" in text:
        raise pdf.StepFailed("parse", "Cannot read this Markdown encoding reliably.", needs_review=True)
    if len(text) > MAX_SOURCE_CHARS:
        raise pdf.StepFailed("parse", f"Markdown file is too large to index ({len(text)} characters)")
    sections = blocks_of(text)
    pdf.verify_original(src, expected_sha256, when="after")
    return Extracted(
        pages=[],
        ocr_pages=[],
        rendition_path=None,
        tool_versions={"pipeline": PIPELINE, "markdown-it-py": MDIT_VERSION, "preset": "commonmark+table, html off"},
        sections=sections,
        details={**facts, "sections": len(sections), "raw_html": "disabled", "external_media": "not loaded"},
        pipeline=PIPELINE,
    )
