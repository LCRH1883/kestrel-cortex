"""The external programs' rows on the Health screen, read through the tool finder (``tools``).

Each row says, in plain words, where the program was found and its version, or that it is not installed and what
stops working without it. Rows marked ``optional`` (OCR, Word → PDF, Pandoc, qpdf) do not make the whole system
unhealthy: the app runs and imports files without them; only that feature waits.
"""

from __future__ import annotations

from . import tools

OCR_LANGUAGES = {"eng", "kor"}


def _tesseract_languages() -> list[str]:
    return tools.tesseract_languages()


def _ocr_check() -> dict:
    row = tools.status("tesseract")
    if not row["found"]:
        return {**row, "optional": True}
    langs = _tesseract_languages()
    missing = sorted(OCR_LANGUAGES - set(langs))
    detail = f"{row['detail']}; languages: {', '.join(langs) or 'none'}"
    if missing:
        detail += f". Missing language data: {', '.join(missing)}"
    return {**row, "ok": not missing, "status": "ok" if not missing else "warn", "languages": langs,
            "detail": detail, "optional": True}


def _pg_check() -> dict:
    dump, restore = tools.status("pg_dump"), tools.status("pg_restore")
    ok = dump["ok"] and restore["ok"]
    rows = (("pg_dump", dump), ("pg_restore", restore))
    detail = dump["detail"] if ok else "; ".join(f"{tools.TOOLS[k].label}: {r['detail']}" for k, r in rows if not r["ok"])
    return {"ok": ok, "status": "ok" if ok else "missing", "path": dump["path"], "version": dump["version"],
            "detail": detail}


def _file_check() -> dict:
    """Check the same classifier used for uploads, including the local magic database."""
    from caseorg_core.documents import media_type

    source = tools.status("file") if media_type.USE_FILE_COMMAND else {
        "detail": "libmagic", "path": None, "version": None,
    }
    try:
        if media_type.from_bytes(b"%PDF-1.4\n%%EOF\n") == "application/pdf":
            return {**source, "ok": True, "status": "ok"}
    except Exception:  # noqa: BLE001 - a broken or missing classifier should remain diagnosable in Health
        pass
    return {**source, "ok": False, "status": "missing",
            "detail": "File type detection failed. Check the file identification tool before importing."}


def tool_checks() -> dict[str, dict]:
    """Health rows for every external program. Searches again (``tools.refresh``) so a program installed while
    the app runs shows up on "Check again" and in the next job."""
    tools.refresh()
    return {
        "file_detection": _file_check(),
        "ocr": _ocr_check(),
        "ocrmypdf": {**tools.status("ocrmypdf"), "optional": True},
        "ghostscript": {**tools.status("gs"), "optional": True},
        "libreoffice": {**tools.status("soffice"), "optional": True},
        "pandoc": {**tools.status("pandoc"), "optional": True},
        "qpdf": {**tools.status("qpdf"), "optional": True},
        "pg_tools": _pg_check(),
    }
