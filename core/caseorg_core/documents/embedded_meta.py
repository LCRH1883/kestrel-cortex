"""Suggested details from a file's own properties (PDF Info, Word core properties). Read-only, never filled in.

The suggestion is shown beside the details form; nothing is saved until a person accepts it. Reading the properties
opens the stored bytes read-only and never changes them. Callers resolve the version through ``documents.scope``.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import logging
import re

from .models import DocumentVersion

log = logging.getLogger(__name__)

_PDF_DATE = re.compile(r"^(?:D:)?(\d{4})(\d{2})?(\d{2})?")


def _pdf_text(value) -> str:
    if isinstance(value, bytes):
        if value.startswith(b"\xfe\xff"):
            return value[2:].decode("utf-16-be", "replace").strip()
        return value.decode("latin-1", "replace").strip()
    if hasattr(value, "resolve"):
        return _pdf_text(value.resolve())
    return str(value).strip() if value is not None else ""


def _pdf_date(text: str) -> tuple[str | None, str]:
    m = _PDF_DATE.match(text or "")
    if not m:
        return None, "day"
    year, month, day = m.group(1), m.group(2), m.group(3)
    try:
        if day:
            return dt.date(int(year), int(month), int(day)).isoformat(), "day"
        if month:
            return dt.date(int(year), int(month), 1).isoformat(), "month"
        return dt.date(int(year), 1, 1).isoformat(), "year"
    except ValueError:
        return None, "day"


def read_pdf(path) -> dict:
    from pdfminer.pdfdocument import PDFDocument
    from pdfminer.pdfparser import PDFParser

    with open(path, "rb") as f:
        doc = PDFDocument(PDFParser(f))
        info = doc.info[0] if doc.info else {}
        author = _pdf_text(info.get("Author"))
        created, precision = _pdf_date(_pdf_text(info.get("CreationDate")))
    return {"author": author, "document_date": created, "date_precision": precision}


def read_docx(path) -> dict:
    import docx

    props = docx.Document(str(path)).core_properties
    created = props.created
    return {
        "author": (props.author or "").strip(),
        "document_date": created.date().isoformat() if isinstance(created, dt.datetime) else None,
        "date_precision": "day",
    }


READERS = {DocumentVersion.Kind.PDF: read_pdf, DocumentVersion.Kind.DOCX: read_docx}


def read(version: DocumentVersion) -> dict:
    """{author, document_date, date_precision} from the file's own properties; {} when there are none."""
    reader = READERS.get(version.kind)
    if reader is None:
        return {}
    try:
        found = reader(version.blob.path)
    except Exception:  # noqa: BLE001 - a damaged or offline file has no suggestion, it never fails the panel
        log.info("No embedded properties for version %s", version.pk, exc_info=True)
        return {}
    return {k: v for k, v in found.items() if v and (k != "date_precision" or found.get("document_date"))}


def fingerprint(values: dict) -> str:
    return hashlib.sha256(json.dumps(values, sort_keys=True).encode()).hexdigest()[:16]


def suggestion(version: DocumentVersion | None, stored: dict, dismissed: list[str]) -> dict | None:
    """A suggestion for the fields the user has left empty, or None (nothing new, or dismissed before)."""
    if version is None:
        return None
    found = read(version)
    values = {}
    if found.get("author") and not stored.get("author"):
        values["author"] = found["author"]
    if found.get("document_date") and not stored.get("document_date"):
        values["document_date"] = found["document_date"]
        values["date_precision"] = found.get("date_precision", "day")
    if not values:
        return None
    key = fingerprint({"version": version.pk, **values})
    if key in dismissed:
        return None
    return {"fingerprint": key, "source": "File properties", "version": version.number, "values": values}
