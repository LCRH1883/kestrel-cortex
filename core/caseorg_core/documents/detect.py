"""File type detection and bounded container checks. Never trusts the filename alone."""

import zipfile
from pathlib import Path

from . import media_type as content_type
from .models import DocumentVersion

MAX_ZIP_ENTRIES = 5000
MAX_ZIP_UNCOMPRESSED = 600 * 1024 * 1024
MAX_CSV_BYTES = 8 * 1024 * 1024

Kind = DocumentVersion.Kind


class UnsupportedFile(Exception):
    pass


def detect(path: Path, filename: str) -> tuple[str, str]:
    """Return (kind, media_type) for a received file."""
    try:
        media_type = content_type.from_path(path)
    except content_type.DetectionError as exc:
        raise UnsupportedFile(str(exc)) from exc
    ext = Path(filename).suffix.lower()

    if media_type == "application/pdf":
        return Kind.PDF, media_type
    if media_type.startswith("image/") and media_type in {
        "image/png", "image/jpeg", "image/tiff", "image/webp", "image/gif", "image/bmp",
    }:
        return Kind.IMAGE, media_type
    if ext == ".xlsx":
        from .workbooks import check_package
        check_package(path)
        return Kind.XLSX, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    if ext == ".csv" and media_type in {
        "text/plain", "text/csv", "text/x-csv", "application/csv", "text/tab-separated-values",
    }:
        if path.stat().st_size > MAX_CSV_BYTES:
            raise UnsupportedFile("CSV exceeds the 8 MiB import limit.")
        return Kind.CSV, "text/csv"
    if ext == ".docx" and media_type in {
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "application/zip",
        "application/octet-stream",
    }:
        _check_docx(path)
        return Kind.DOCX, "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    if ext in {".html", ".htm"} and media_type in {"text/html", "text/plain", "text/xml"}:
        return Kind.HTML, "text/html"
    if ext in {".md", ".markdown"} and media_type.startswith("text/"):
        return Kind.MARKDOWN, "text/markdown"
    # Email files (correspondence app parses them after storage).
    if media_type == "message/rfc822" or (ext == ".eml" and media_type.startswith("text/")):
        return Kind.EMAIL, "message/rfc822"
    if ext == ".mbox" and (media_type.startswith("text/") or media_type == "application/mbox"):
        return Kind.MAILBOX, "application/mbox"
    if ext == ".msg" and _is_ole2(path):
        return Kind.EMAIL, "application/vnd.ms-outlook"
    raise UnsupportedFile(
        f"This file type is not supported yet ({media_type}, {ext or 'no extension'}). "
        "Supported: PDF, Word (.docx), Excel (.xlsx), CSV, HTML, Markdown and common images."
    )


def _is_ole2(path: Path) -> bool:
    with open(path, "rb") as f:
        return f.read(8) == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"


def _check_docx(path: Path) -> None:
    try:
        with zipfile.ZipFile(path) as z:
            infos = z.infolist()
            if len(infos) > MAX_ZIP_ENTRIES:
                raise UnsupportedFile("Word file has too many parts to be a normal document")
            if sum(i.file_size for i in infos) > MAX_ZIP_UNCOMPRESSED:
                raise UnsupportedFile("Word file expands to an unreasonable size")
            names = {i.filename for i in infos}
            if "word/document.xml" not in names or "[Content_Types].xml" not in names:
                raise UnsupportedFile("File has a .docx name but is not a Word document")
            if any(n.lower().endswith(".bin") and "vbaproject" in n.lower() for n in names):
                raise UnsupportedFile("Word file contains macros; save a macro-free copy first")
    except zipfile.BadZipFile as exc:
        raise UnsupportedFile("Word file is damaged or not a .docx package") from exc
