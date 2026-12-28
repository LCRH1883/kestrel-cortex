"""File type detection and bounded container checks. Never trusts the filename alone."""

import re
import zipfile
from pathlib import Path
from zlib import error as CompressionError

from defusedxml import ElementTree
from defusedxml.common import DefusedXmlException

from . import media_type as content_type
from .errors import UnsupportedFile
from .models import DocumentVersion

MAX_ZIP_ENTRIES = 5000
MAX_ZIP_UNCOMPRESSED = 600 * 1024 * 1024
MAX_CSV_BYTES = 8 * 1024 * 1024
MAX_RTF_BYTES = 16 * 1024 * 1024
MAX_ODF_XML_BYTES = 64 * 1024 * 1024
MAX_EMLX_HEADER_SAMPLE = 64 * 1024
MAX_EMLX_TAIL_BYTES = 1024 * 1024

ODS_MEDIA = "application/vnd.oasis.opendocument.spreadsheet"
ODT_MEDIA = "application/vnd.oasis.opendocument.text"
RTF_MEDIA = "application/rtf"
EMLX_MEDIA = "message/x-emlx"

Kind = DocumentVersion.Kind
# Sound and video, by extension, accepted only when the content is also sound or video (an .m4a is often
# identified as video/mp4, a .wav as audio/x-wav). The stored media type is the plain one for the extension.
MEDIA = {
    ".mp3": (Kind.AUDIO, "audio/mpeg"),
    ".wav": (Kind.AUDIO, "audio/wav"),
    ".m4a": (Kind.AUDIO, "audio/mp4"),
    ".mp4": (Kind.VIDEO, "video/mp4"),
    ".mov": (Kind.VIDEO, "video/quicktime"),
}

_OLE2_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_PST_MAGIC = b"!BDN"
_HWP3_MAGIC = b"HWP Document File"
_RFC822_HEADER_RE = re.compile(rb"^[!-9;-~]+:")
_EMAIL_HEADERS = frozenset({
    "from", "to", "cc", "bcc", "subject", "date", "message-id",
    "received", "return-path", "delivered-to", "mime-version", "sender", "reply-to",
})
_ODF_MACRO_DIRS = frozenset({"basic", "scripts"})


def is_zip_archive(path: Path, filename: str) -> bool:
    """A .zip of files to import one by one (documents.archives), not a document. Word and Excel files are zips too,
    so only the .zip name with a real ZIP inside counts."""
    return filename.lower().endswith(".zip") and zipfile.is_zipfile(path)


def detect(path: Path, filename: str) -> tuple[str, str]:
    """Return (kind, media_type) for a received file."""
    try:
        media_type = content_type.from_path(path)
    except content_type.DetectionError as exc:
        raise UnsupportedFile(str(exc)) from exc
    ext = Path(filename).suffix.lower()

    if filename.lower().endswith(".maildir.zip"):
        if not zipfile.is_zipfile(path):
            raise UnsupportedFile("Maildir snapshots must be ZIP files.")
        return Kind.MAILBOX, "application/zip"
    if media_type == "application/pdf":
        return Kind.PDF, media_type
    if media_type.startswith("image/") and media_type in {
        "image/png", "image/jpeg", "image/tiff", "image/webp", "image/gif", "image/bmp",
    }:
        return Kind.IMAGE, media_type

    _reject_unsupported_vendor(path, ext)

    if ext == ".xlsx":
        from .workbooks import check_package
        check_package(path)
        return Kind.XLSX, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    if ext == ".ods":
        _check_odf(path, ODS_MEDIA, "OpenDocument spreadsheet")
        return Kind.OTHER, ODS_MEDIA
    if ext == ".odt":
        _check_odf(path, ODT_MEDIA, "OpenDocument text")
        return Kind.OTHER, ODT_MEDIA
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
    if ext == ".rtf" or media_type in {"text/rtf", "application/rtf"}:
        _check_rtf(path)
        return Kind.OTHER, RTF_MEDIA
    if ext in {".html", ".htm"} and media_type in {"text/html", "text/plain", "text/xml"}:
        return Kind.HTML, "text/html"
    if ext in {".md", ".markdown"} and media_type.startswith("text/"):
        return Kind.MARKDOWN, "text/markdown"
    # Email files (correspondence app parses them after storage).
    if ext == ".emlx":
        _check_emlx(path)
        return Kind.EMAIL, EMLX_MEDIA
    if media_type == "message/rfc822" or (ext == ".eml" and media_type.startswith("text/")):
        return Kind.EMAIL, "message/rfc822"
    if ext == ".mbox" and (media_type.startswith("text/") or media_type == "application/mbox"):
        return Kind.MAILBOX, "application/mbox"
    if ext == ".msg" and _is_ole2(path):
        return Kind.EMAIL, "application/vnd.ms-outlook"
    if ext in MEDIA and media_type.split("/")[0] in {"audio", "video"}:
        return MEDIA[ext]
    raise UnsupportedFile(
        f"This file type is not supported yet ({media_type}, {ext or 'no extension'}). "
        "Supported: PDF, Word (.docx), OpenDocument (.odt, .ods), Rich Text (.rtf), Excel (.xlsx), "
        "CSV, HTML, Markdown, email (.eml, .emlx, .msg, .mbox), common images, "
        "sound or video (.mp3, .wav, .m4a, .mp4, .mov), and ZIP archives of these."
    )


def _read_head(path: Path, size: int = 32) -> bytes:
    with open(path, "rb") as f:
        return f.read(size)


def _is_ole2(path: Path) -> bool:
    return _read_head(path, 8) == _OLE2_MAGIC


def _reject_unsupported_vendor(path: Path, ext: str) -> None:
    """Fail closed on recognized proprietary/legacy containers with actionable export guidance."""
    head = _read_head(path, 32)

    if ext == ".doc":
        detail = (
            "Legacy binary Microsoft Word (.doc, OLE2) files are not supported due to binary format and macro risks."
            if head.startswith(_OLE2_MAGIC)
            else "Legacy Microsoft Word (.doc) files are not supported."
        )
        raise UnsupportedFile(f"{detail} Export or save a macro-free copy as .docx or .pdf and import again.")

    if ext == ".xls":
        detail = (
            "Legacy binary Microsoft Excel (.xls, OLE2) spreadsheets are not supported due to binary format and macro risks."
            if head.startswith(_OLE2_MAGIC)
            else "Legacy Microsoft Excel (.xls) spreadsheets are not supported."
        )
        raise UnsupportedFile(f"{detail} Export or save a macro-free copy as .xlsx or .csv and import again.")

    if ext in {".pst", ".olm"} or head.startswith(_PST_MAGIC):
        fmt = "Outlook (.pst)" if ext == ".pst" or head.startswith(_PST_MAGIC) else "Outlook for Mac (.olm)"
        raise UnsupportedFile(
            f"{fmt} mailbox archives are not supported directly. "
            "Export messages to .mbox or .eml files and import those instead."
        )

    if ext in {".hwp", ".hwpx"} or head.startswith(_HWP3_MAGIC):
        raise UnsupportedFile(
            "Hangul Word Processor (.hwp / .hwpx) files are not supported directly. "
            "Export the document to .pdf or .docx and import that copy."
        )

    if ext == ".pages":
        raise UnsupportedFile(
            "Apple Pages (.pages) documents are not supported directly. "
            "Export the document to .pdf or .docx and import that copy."
        )

    if ext == ".numbers":
        raise UnsupportedFile(
            "Apple Numbers (.numbers) spreadsheets are not supported directly. "
            "Export the spreadsheet to .pdf, .xlsx, or .csv and import that copy."
        )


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


def _check_xml_safe(stream, label: str) -> None:
    try:
        for _ in ElementTree.iterparse(
            stream, events=("start",), forbid_dtd=True, forbid_entities=True, forbid_external=True,
        ):
            pass
    except DefusedXmlException as exc:
        raise UnsupportedFile(f"{label} contains forbidden XML DTD or entity declarations.") from exc
    except (ElementTree.ParseError, ValueError) as exc:
        raise UnsupportedFile(f"{label} contains malformed XML.") from exc


def _check_odf(path: Path, expected_mimetype: str, label: str) -> None:
    """Validate an OpenDocument (.ods / .odt) ZIP package, rejecting macros and XXE."""
    try:
        with zipfile.ZipFile(path) as z:
            infos = z.infolist()
            if len(infos) > MAX_ZIP_ENTRIES:
                raise UnsupportedFile(f"{label} has too many parts to be a normal document.")
            if sum(i.file_size for i in infos) > MAX_ZIP_UNCOMPRESSED:
                raise UnsupportedFile(f"{label} expands to an unreasonable size.")
            names = {i.filename for i in infos}
            if len({n.casefold() for n in names}) != len(infos):
                raise UnsupportedFile(f"{label} has duplicate package entries.")
            for info in infos:
                if info.flag_bits & 1 or info.compress_type not in (0, 8):
                    raise UnsupportedFile(f"{label} is encrypted or uses unsupported compression.")
                name = info.filename
                if (info.orig_filename != name or "\\" in name or name.startswith("/")
                        or any(seg in ("", ".", "..") for seg in name.rstrip("/").split("/"))):
                    raise UnsupportedFile(f"{label} has an invalid package member path.")
                parts = [p for p in name.lower().rstrip("/").split("/") if p]
                if any(p in _ODF_MACRO_DIRS for p in parts[:-1]) or (
                    parts and parts[0] in _ODF_MACRO_DIRS
                ) or name.lower().endswith(".bas"):
                    raise UnsupportedFile(
                        f"{label} contains macros (Basic/Scripts); save a macro-free copy first."
                    )
            if "mimetype" not in names or "content.xml" not in names:
                raise UnsupportedFile(f"File is not a valid {label} package (missing mimetype or content.xml).")
            mime_info = z.getinfo("mimetype")
            if mime_info.file_size > 256:
                raise UnsupportedFile(f"{label} has an invalid mimetype entry.")
            declared = z.read("mimetype").strip()
            if declared != expected_mimetype.encode("ascii"):
                raise UnsupportedFile(f"File mimetype does not match {label} ({expected_mimetype}).")
            content_info = z.getinfo("content.xml")
            if content_info.file_size > MAX_ODF_XML_BYTES:
                raise UnsupportedFile(f"{label} content.xml exceeds the size limit.")
            with z.open("content.xml") as stream:
                _check_xml_safe(stream, label)
            if "META-INF/manifest.xml" in names:
                if z.getinfo("META-INF/manifest.xml").file_size > 4 * 1024 * 1024:
                    raise UnsupportedFile(f"{label} manifest is too large.")
                with z.open("META-INF/manifest.xml") as stream:
                    _check_xml_safe(stream, label)
    except UnsupportedFile:
        raise
    except (zipfile.BadZipFile, CompressionError, EOFError, RuntimeError, KeyError) as exc:
        raise UnsupportedFile(f"{label} is damaged or not a valid OpenDocument package.") from exc


def _check_rtf(path: Path) -> None:
    size = path.stat().st_size
    if size > MAX_RTF_BYTES:
        raise UnsupportedFile("RTF file exceeds the 16 MiB import limit.")
    head = _read_head(path, 16)
    if not head.startswith(b"{\\rtf"):
        raise UnsupportedFile("File does not have a valid RTF header ({\\rtf).")


def _validate_rfc822_headers(sample: bytes) -> None:
    if not sample or b"\x00" in sample:
        raise UnsupportedFile("Apple Mail (.emlx) payload does not contain valid RFC-822 headers.")
    sep = re.search(rb"\r?\n\r?\n", sample)
    header_block = sample[: sep.start()] if sep else sample
    lines = header_block.splitlines()
    if not lines:
        raise UnsupportedFile("Apple Mail (.emlx) payload has no email headers.")
    found: set[str] = set()
    for idx, line in enumerate(lines):
        if line[:1] in (b" ", b"\t"):
            if idx == 0:
                raise UnsupportedFile("Apple Mail (.emlx) headers cannot start with a continuation line.")
            continue
        if not _RFC822_HEADER_RE.match(line):
            raise UnsupportedFile("Apple Mail (.emlx) payload has malformed RFC-822 headers.")
        name = line.split(b":", 1)[0].decode("ascii", errors="ignore").lower()
        found.add(name)
    if not (found & _EMAIL_HEADERS):
        raise UnsupportedFile("Apple Mail (.emlx) payload is missing standard email headers.")


def _validate_emlx_tail(tail: bytes) -> None:
    stripped = tail.strip()
    if not stripped:
        return
    if not (
        stripped.startswith((b"<?xml", b"<!DOCTYPE plist", b"<plist"))
        and b"<plist" in stripped
        and b"</plist>" in stripped
    ):
        raise UnsupportedFile("Apple Mail (.emlx) has an invalid trailing metadata footer.")


def unwrap_emlx(data: bytes) -> bytes:
    """Validate an Apple Mail .emlx byte stream and return its inner RFC-822 message bytes."""
    nl = data.find(b"\n")
    if nl <= 0 or nl > 32:
        raise UnsupportedFile("File does not have a valid Apple Mail (.emlx) byte-count prefix.")
    first_line = data[:nl].rstrip(b"\r").strip()
    if not first_line.isdigit():
        raise UnsupportedFile("File does not have a numeric Apple Mail (.emlx) byte-count header.")
    byte_count = int(first_line)
    payload_start = nl + 1
    remaining = len(data) - payload_start
    if byte_count <= 0 or byte_count > remaining:
        raise UnsupportedFile("Apple Mail (.emlx) byte count does not match the file length.")
    payload = data[payload_start : payload_start + byte_count]
    tail = data[payload_start + byte_count :]
    if len(tail) > MAX_EMLX_TAIL_BYTES:
        raise UnsupportedFile("Apple Mail (.emlx) metadata footer exceeds the size limit.")
    _validate_rfc822_headers(payload[:MAX_EMLX_HEADER_SAMPLE])
    _validate_emlx_tail(tail)
    return payload


def _check_emlx(path: Path) -> None:
    size = path.stat().st_size
    if size == 0:
        raise UnsupportedFile("Apple Mail (.emlx) file is empty.")
    with open(path, "rb") as f:
        first = f.readline(64)
        if not first.endswith(b"\n"):
            raise UnsupportedFile("File does not have a valid Apple Mail (.emlx) byte-count prefix.")
        count_str = first.rstrip(b"\r\n").strip()
        if not count_str.isdigit():
            raise UnsupportedFile("File does not have a numeric Apple Mail (.emlx) byte-count header.")
        byte_count = int(count_str)
        payload_start = len(first)
        if byte_count <= 0 or payload_start + byte_count > size:
            raise UnsupportedFile("Apple Mail (.emlx) byte count does not match the file length.")
        tail_size = size - (payload_start + byte_count)
        if tail_size > MAX_EMLX_TAIL_BYTES:
            raise UnsupportedFile("Apple Mail (.emlx) metadata footer exceeds the size limit.")
        sample = f.read(min(byte_count, MAX_EMLX_HEADER_SAMPLE))
        _validate_rfc822_headers(sample)
        if tail_size > 0:
            f.seek(payload_start + byte_count)
            _validate_emlx_tail(f.read(tail_size))
