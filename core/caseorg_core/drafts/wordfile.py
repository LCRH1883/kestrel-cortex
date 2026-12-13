"""Word (.docx) working documents: build, validate, read text, accept changes, freeze to PDF.

- Fresh documents are built with python-docx from ordered source blocks.
- Saved bytes come from the browser editor (SuperDoc export). They are checked
  with documents.detect's container check and parsed with python-docx before
  anything is stored; the exact bytes are kept, never rewritten.
- Text for display/search follows Word's "current" view: inserted text counts,
  deleted and moved-from text does not. Comments are not part of the text.
- A clean copy (all tracked changes accepted) is a separate derivative; the
  original revision keeps its review markup.
- A frozen PDF is rendered by LibreOffice headless with an isolated, throwaway
  profile and a timeout.
"""

from __future__ import annotations

import io
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

import docx
from docx.oxml.ns import qn
from lxml import etree

from caseorg_core.citations.services import spreadsheet_label
from caseorg_core.platform import tools

MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
MAX_DOCX_BYTES = 50 * 1024 * 1024
FREEZE_TIMEOUT_S = 120
W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


class InvalidDocx(Exception):
    """The bytes are not a usable Word document (reported as 400)."""


class ConversionFailed(Exception):
    """LibreOffice could not render the document (reported as 502; nothing stored)."""


# ------------------------------------------------------------------ validate and read


def validate(data: bytes) -> None:
    """A real .docx: bounded zip with the Word parts, no macros, and python-docx can open it."""
    if not data:
        raise InvalidDocx("The Word file is empty")
    if len(data) > MAX_DOCX_BYTES:
        raise InvalidDocx(f"The Word file is larger than {MAX_DOCX_BYTES // (1024 * 1024)} MB")
    from caseorg_core.documents import detect  # noqa: PLC0415

    with tempfile.NamedTemporaryFile(suffix=".docx") as tmp:
        tmp.write(data)
        tmp.flush()
        try:
            detect._check_docx(Path(tmp.name))  # noqa: SLF001 - shared container check, deliberately reused
        except detect.UnsupportedFile as exc:
            raise InvalidDocx(str(exc)) from exc
    try:
        docx.Document(io.BytesIO(data))
    except Exception as exc:  # noqa: BLE001 - any parser failure means "not usable"
        raise InvalidDocx("Word could not read this document") from exc


def _visible_text(el) -> str:
    """Text of a paragraph as Word shows it with changes applied (no deleted/moved-from text)."""
    out: list[str] = []
    for node in el.iter():
        tag = node.tag
        if not isinstance(tag, str):
            continue
        if tag == qn("w:t"):
            if any(a.tag in (qn("w:del"), qn("w:moveFrom")) for a in node.iterancestors()):
                continue
            out.append(node.text or "")
        elif tag == qn("w:tab"):
            out.append("\t")
        elif tag in (qn("w:br"), qn("w:cr")):
            out.append("\n")
    return "".join(out)


def extract_text(data: bytes) -> str:
    """Body paragraphs and tables in document order, one paragraph per line."""
    document = docx.Document(io.BytesIO(data))
    lines: list[str] = []
    body = document.element.body
    for child in body.iterchildren():
        if child.tag == qn("w:p"):
            lines.append(_visible_text(child))
        elif child.tag == qn("w:tbl"):
            for row in child.iter(qn("w:tr")):
                cells = [
                    " ".join(_visible_text(p) for p in tc.iter(qn("w:p"))).strip()
                    for tc in row.iterchildren(qn("w:tc"))
                ]
                lines.append(" | ".join(cells))
        elif child.tag == qn("w:sdt"):
            for p in child.iter(qn("w:p")):
                lines.append(_visible_text(p))
    text = "\n".join(lines)
    return re.sub(r"\n{3,}", "\n\n", text).strip("\n") + "\n" if text.strip() else ""


def structure(data: bytes) -> dict:
    """A small summary of what is in the package (for the UI and the fidelity tests)."""
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = set(z.namelist())
        xml = z.read("word/document.xml")
    root = etree.fromstring(xml)
    ns = {"w": W_NS}
    return {
        "tracked_insertions": len(root.findall(".//w:ins", ns)),
        "tracked_deletions": len(root.findall(".//w:del", ns)),
        "comments": "word/comments.xml" in names and _count_comments(data),
        "tables": len(root.findall(".//w:tbl", ns)),
        "sections": len(root.findall(".//w:sectPr", ns)),
    }


def _count_comments(data: bytes) -> int:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        try:
            root = etree.fromstring(z.read("word/comments.xml"))
        except KeyError:
            return 0
    return len(root.findall(f"{{{W_NS}}}comment"))


# ------------------------------------------------------------------ build


@dataclass
class DocxBuilt:
    data: bytes
    text: str
    links: list[dict] = field(default_factory=list)


def _origin_note(origin: str) -> str:
    return {"ocr": "OCR text", "mixed": "Embedded + OCR text", "transcription": "Manual transcription"}.get(origin, "")


def _page_label(start, end) -> str:
    if start is None:
        return ""
    if end is None or end == start:
        return f"PDF p. {start}"
    return f"PDF pp. {start}–{end}"


def _new_document(title: str):
    document = docx.Document()
    props = document.core_properties
    props.title = title[:250]
    props.author = ""
    props.last_modified_by = ""
    props.comments = "Private working draft (Case Organizer)"
    document.add_heading(title, level=0)
    return document


def _to_bytes(document) -> bytes:
    buf = io.BytesIO()
    document.save(buf)
    return buf.getvalue()


def blank(title: str) -> DocxBuilt:
    document = _new_document(title)
    document.add_paragraph("")
    data = _to_bytes(document)
    return DocxBuilt(data=data, text=extract_text(data))


def build_from_sections(title: str, sections, include_headings: bool = True) -> DocxBuilt:
    """A fresh Word document from ordered source sections (drafts.services.Section)."""
    document = _new_document(title)
    links: list[dict] = []
    for position, s in enumerate(sections, start=1):
        item = s.version.evidence_item
        pages = _page_label(s.page_start, s.page_end) or spreadsheet_label(s.anchor)
        origin_note = _origin_note(s.origin)
        heading = ""
        if include_headings:
            heading = " · ".join(p for p in (item.label, item.title, pages, origin_note) if p)
            document.add_heading(heading, level=2)
        first = len(document.paragraphs) + 1
        lines = [ln for ln in s.quote.splitlines() if ln.strip()] or ["(no text on this page)"]
        for ln in lines:
            document.add_paragraph(ln, style="Quote")
        last = len(document.paragraphs)
        citation = f"— {item.label} v{s.version.number}" + (f", {pages}" if pages else "")
        if s.origin == "ocr":
            citation += " (OCR text)"
        elif origin_note:
            citation += f" ({origin_note})"
        run = document.add_paragraph().add_run(citation)
        run.italic = True
        links.append({
            "position": position,
            "anchor": s.anchor,
            "version": s.version,
            "run": s.run,
            "page_start": s.page_start,
            "page_end": s.page_end,
            "origin": s.origin,
            "section_ref": heading[:300] or f"paragraphs {first}–{last}",
            "original_quote": s.quote,
        })
    data = _to_bytes(document)
    return DocxBuilt(data=data, text=extract_text(data), links=links)


_MD_HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
_MD_QUOTE = re.compile(r"^\s{0,3}>\s?(.*)$")
_MD_BULLET = re.compile(r"^\s{0,3}[-*+]\s+(.*)$")
_MD_NUMBER = re.compile(r"^\s{0,3}\d+[.)]\s+(.*)$")
_MD_INLINE = re.compile(r"(\*\*|__)(.+?)\1|(\*|_)(.+?)\3|`([^`]+)`")


def _add_inline(paragraph, text: str) -> None:
    pos = 0
    for m in _MD_INLINE.finditer(text):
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


def from_markdown(title: str, markdown: str) -> DocxBuilt:
    """A Word version of a Markdown note: headings, quotes, lists and paragraphs (no images or HTML)."""
    document = docx.Document()
    document.core_properties.title = title[:250]
    document.core_properties.author = ""
    lines = markdown.splitlines()
    para: list[str] = []

    def flush():
        if para:
            _add_inline(document.add_paragraph(), " ".join(x.strip() for x in para))
            para.clear()

    for i, line in enumerate(lines):
        if not line.strip():
            flush()
            continue
        if m := _MD_HEADING.match(line):
            flush()
            level = len(m.group(1))
            document.add_heading(m.group(2).strip(), level=0 if (level == 1 and i == 0) else min(level, 9))
        elif m := _MD_QUOTE.match(line):
            flush()
            if m.group(1).strip():
                _add_inline(document.add_paragraph(style="Quote"), m.group(1).strip())
        elif m := _MD_BULLET.match(line):
            flush()
            _add_inline(document.add_paragraph(style="List Bullet"), m.group(1).strip())
        elif m := _MD_NUMBER.match(line):
            flush()
            _add_inline(document.add_paragraph(style="List Number"), m.group(1).strip())
        else:
            para.append(line)
    flush()
    data = _to_bytes(document)
    return DocxBuilt(data=data, text=extract_text(data))


# ------------------------------------------------------------------ clean copy


_CHANGE_PROPS = ("w:rPrChange", "w:pPrChange", "w:sectPrChange", "w:tblPrChange", "w:tcPrChange",
                 "w:trPrChange", "w:tblGridChange", "w:numberingChange")
_STORY_PARTS = re.compile(r"^word/(document|header\d*|footer\d*|footnotes|endnotes|comments)\.xml$")
_COMMENT_MARKS = ("w:commentRangeStart", "w:commentRangeEnd", "w:commentReference")


def _accept(root, remove_comments: bool) -> None:
    # Deleted and moved-away content disappears. (A deleted paragraph mark only loses its
    # marker; the paragraphs are not merged, which keeps the text and its order.)
    for tag in ("w:del", "w:moveFrom"):
        for el in list(root.iter(qn(tag))):
            parent = el.getparent()
            if parent is not None:
                parent.remove(el)
    # Inserted and moved-in content stays, unwrapped.
    for tag in ("w:ins", "w:moveTo"):
        for el in list(root.iter(qn(tag))):
            parent = el.getparent()
            if parent is None:
                continue
            if parent.tag == qn("w:rPr"):  # inserted paragraph mark
                parent.remove(el)
                continue
            idx = parent.index(el)
            for child in list(el):
                parent.insert(idx, child)
                idx += 1
            parent.remove(el)
    for tag in ("w:moveFromRangeStart", "w:moveFromRangeEnd", "w:moveToRangeStart", "w:moveToRangeEnd",
                *_CHANGE_PROPS):
        for el in list(root.iter(qn(tag))):
            el.getparent().remove(el)
    if remove_comments:
        for tag in _COMMENT_MARKS:
            for el in list(root.iter(qn(tag))):
                parent = el.getparent()
                parent.remove(el)
                # A run that only carried the reference is now empty.
                if parent.tag == qn("w:r") and not [c for c in parent if c.tag != qn("w:rPr")]:
                    parent.getparent().remove(parent)


def accept_all_changes(data: bytes, remove_comments: bool = False) -> bytes:
    """A new package with every tracked change accepted (and comments optionally removed)."""
    src = zipfile.ZipFile(io.BytesIO(data))
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as dst:
        for info in src.infolist():
            raw = src.read(info.filename)
            name = info.filename
            if remove_comments and name in ("word/comments.xml", "word/commentsExtended.xml",
                                            "word/commentsIds.xml", "word/commentsExtensible.xml"):
                raw = _empty_comments(raw)
            elif _STORY_PARTS.match(name):
                root = etree.fromstring(raw)
                _accept(root, remove_comments)
                raw = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)
            dst.writestr(info, raw)
    return out.getvalue()


def _empty_comments(raw: bytes) -> bytes:
    root = etree.fromstring(raw)
    for child in list(root):
        root.remove(child)
    return etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)


# ------------------------------------------------------------------ freeze PDF


def libreoffice_version() -> str:
    return (tools.version("soffice") or "LibreOffice")[:120]


def freeze_pdf(data: bytes, timeout: int = FREEZE_TIMEOUT_S) -> bytes:
    """Render exact DOCX bytes to PDF with LibreOffice headless (isolated profile, no network)."""
    work = Path(tempfile.mkdtemp(prefix="freeze-"))
    try:
        src = work / "revision.docx"
        src.write_bytes(data)
        profile = work / "profile"
        try:
            soffice = tools.require("soffice")
        except tools.ToolMissing as exc:
            raise ConversionFailed(str(exc).rstrip(".")) from exc
        out_dir = work / "out"
        out_dir.mkdir(parents=True, exist_ok=True)
        cmd = [
            soffice, f"-env:UserInstallation={profile.as_uri()}", "--headless", "--invisible", "--nologo",
            "--norestore", "--nodefault", "--nolockcheck", "--convert-to", "pdf:writer_pdf_Export",
            "--outdir", str(out_dir), str(src),
        ]
        locale = "en_US.UTF-8" if sys.platform == "darwin" else "C.UTF-8"
        try:
            proc = subprocess.run(cmd, capture_output=True, timeout=timeout, check=False, cwd=work,
                                  env={"HOME": str(work), "PATH": tools.search_path("soffice"), "LANG": locale})
        except subprocess.TimeoutExpired as exc:
            raise ConversionFailed(f"LibreOffice did not finish within {timeout} s") from exc
        except OSError as exc:
            raise ConversionFailed("LibreOffice is not installed") from exc
        pdf = work / "out" / "revision.pdf"
        if proc.returncode != 0 or not pdf.exists():
            raise ConversionFailed("LibreOffice could not convert this document")
        out = pdf.read_bytes()
        if not out.startswith(b"%PDF-"):
            raise ConversionFailed("LibreOffice produced something that is not a PDF")
        return out
    finally:
        shutil.rmtree(work, ignore_errors=True)


def pdf_page_count(data: bytes) -> int:
    import pdfplumber  # noqa: PLC0415

    with pdfplumber.open(io.BytesIO(data)) as pdf:
        return len(pdf.pages)
