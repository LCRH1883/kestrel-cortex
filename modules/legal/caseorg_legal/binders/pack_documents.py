"""The pages of a hearing pack: display PDFs, their text and the offline search index."""

from __future__ import annotations

import io
import sqlite3

from caseorg_core.documents.models import DocumentVersion
from caseorg_core.extraction.models import ExtractionRun, Rendition, SourceBlock

from .pack_common import PACK_INDEX_FORMAT, ExportValidationError, _sha256_bytes


def _display_pdf_bytes(version: DocumentVersion, *, original_only: bool = False) -> tuple[bytes, bool, bool]:
    """Read display PDF bytes (OCR or fixed PDF rendition if ready, else original blob)."""
    run = None if original_only else (
        version.extraction_runs.filter(
            status=ExtractionRun.Status.READY,
            rendition__kind__in=[Rendition.Kind.OCR_PDF, Rendition.Kind.FIXED_PDF],
        )
        .select_related("rendition__blob")
        .order_by("-generation")
        .first()
    )
    blob = run.rendition.blob if run is not None and run.rendition_id else version.blob
    data = blob.path.read_bytes()
    if _sha256_bytes(data) != blob.sha256:
        raise ExportValidationError("A stored PDF no longer matches its recorded fingerprint.")
    return data, blob.pk == version.blob_id, (
        run is not None and run.rendition.kind == Rendition.Kind.OCR_PDF and blob.pk != version.blob_id
    )


def _extract_page_texts(
    version: DocumentVersion, pages: set[int], pdf_bytes: bytes, *, from_pdf: bool = False
) -> dict[int, str]:
    """Return {page_number: text} ONLY for the requested 1-based pages of `version`."""
    if not pages:
        return {}
    result: dict[int, str] = {}
    run = None if from_pdf else (
        ExtractionRun.readings().filter(version=version, status=ExtractionRun.Status.READY)
        .order_by("-generation")
        .first()
    )
    if run is not None:
        blocks = list(
            SourceBlock.objects.filter(run=run, page__in=pages).order_by("page", "order")
        )
        by_page: dict[int, list[SourceBlock]] = {}
        for blk in blocks:
            if blk.page is not None:
                by_page.setdefault(blk.page, []).append(blk)
        for p, blks in by_page.items():
            page_blks = [b for b in blks if b.block_type == "page"]
            chosen = page_blks if page_blks else blks
            result[p] = "\n".join(b.text for b in chosen if b.text).strip()

    missing = pages - set(result.keys())
    if missing:
        try:
            import pdfplumber

            with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
                total = len(pdf.pages)
                for p in sorted(missing):
                    if 1 <= p <= total:
                        result[p] = (pdf.pages[p - 1].extract_text() or "").strip()
                    else:
                        result[p] = ""
        except Exception:
            for p in missing:
                result.setdefault(p, "")

    return {p: result.get(p, "") for p in sorted(pages)}


def _build_search_sqlite(rows: list[dict], *, audience: str) -> bytes:
    """Build a read-only SQLite 3 FTS5 database in memory and return its bytes."""
    conn = sqlite3.connect(":memory:")
    try:
        conn.execute(
            """
            CREATE VIRTUAL TABLE pages_fts USING fts5(
                label,
                title,
                tab,
                leaf,
                printed_label,
                page,
                text
            )
            """
        )
        conn.execute("CREATE TABLE pack_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        conn.execute("INSERT INTO pack_meta (key, value) VALUES (?, ?)", ("audience", audience))
        conn.execute("INSERT INTO pack_meta (key, value) VALUES (?, ?)", ("format", PACK_INDEX_FORMAT))

        for r in rows:
            conn.execute(
                """
                INSERT INTO pages_fts (label, title, tab, leaf, printed_label, page, text)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    r["label"],
                    r["title"],
                    r["tab"],
                    str(r["leaf"]),
                    r["printed_label"],
                    str(r["page"]) if r["page"] is not None else "",
                    r["text"],
                ),
            )
        conn.execute("INSERT INTO pages_fts(pages_fts) VALUES('optimize')")
        conn.commit()
        return conn.serialize()
    finally:
        conn.close()
