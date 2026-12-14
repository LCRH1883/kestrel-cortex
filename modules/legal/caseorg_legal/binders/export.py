"""Disconnected hearing pack exporter.

Builds a deterministic, verifiable, self-contained ZIP archive from a frozen
BinderEdition, enforcing live access policy (`review.policy.decide`) on every
included item at export time.

Archive layout:
    manifest.json                SHA-256 + byte-size inventory of every pack file
    verify_pack.py               Zero-dependency offline integrity verifier
    open_reader.py               Zero-dependency localhost reader (http.server + sqlite3)
    reader/index.html            Self-contained offline UI (lookup, FTS5 search, PDF viewer)
    index.json                   Structured binder map (volumes, tabs, leaves, documents)
    search.sqlite                Read-only SQLite FTS5 index of included pages only
    reverse_index.html           Printable reverse index (Volume -> Tab -> Leaf -> Source)
    reverse_index.pdf            Offline PDF reverse index rendered via fpdf2 + DejaVuSans
    documents/<label>-v<n>.pdf   Display PDFs (OCR/fixed rendition or original vault blob)
    analysis/<EX id>/<file>      Optional frozen analysis exports: PDF, HTML, SVG diagrams, snapshot.json
"""

from __future__ import annotations

import hashlib
import html
import io
import json
import re
import sqlite3
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone as dt_timezone

from django.utils import timezone
from fpdf import FPDF

from caseorg_core import audit
from caseorg_core.documents.models import DocumentVersion
from caseorg_core.extraction.models import ExtractionRun, Rendition, SourceBlock
from caseorg_core.platform.fonts import font_path
from caseorg_core.review import policy

from . import services
from .models import Audience, BinderEdition, BinderLeaf

PACK_MANIFEST_FORMAT = "case-organizer.hearing-pack-manifest/1"
PACK_INDEX_FORMAT = "case-organizer.hearing-pack-index/1"


STAMP_PRIVATE = "PRIVATE — DO NOT DISTRIBUTE"
STAMP_SHAREABLE = "SHAREABLE COURT EDITION"


class ExportError(Exception):
    """Base error for hearing pack export."""


class ExportValidationError(ExportError):
    """Invalid export request (e.g. draft edition or unknown audience) -> HTTP 400."""


class ExportPolicyError(ExportError):
    """Policy blocked one or more items at export time -> HTTP 403."""

    def __init__(self, detail: str, blocked_items: list[dict]):
        super().__init__(detail)
        self.detail = detail
        self.blocked_items = blocked_items


@dataclass(frozen=True)
class ExportResult:
    filename: str
    content: bytes
    manifest_sha256: str
    edition_manifest_sha256: str
    audience: str
    file_count: int


def _slug(text: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "-", (text or "").strip()).strip("-")
    return cleaned or "pack"


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _json_bytes(obj: object) -> bytes:
    return (json.dumps(obj, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8")


def _display_pdf_bytes(version: DocumentVersion) -> bytes:
    """Read display PDF bytes (OCR or fixed PDF rendition if ready, else original blob)."""
    run = (
        version.extraction_runs.filter(
            status=ExtractionRun.Status.READY,
            rendition__kind__in=[Rendition.Kind.OCR_PDF, Rendition.Kind.FIXED_PDF],
        )
        .select_related("rendition__blob")
        .order_by("-generation")
        .first()
    )
    blob = run.rendition.blob if run is not None and run.rendition_id else version.blob
    return blob.path.read_bytes()


def _extract_page_texts(version: DocumentVersion, pages: set[int], pdf_bytes: bytes) -> dict[int, str]:
    """Return {page_number: text} ONLY for the requested 1-based pages of `version`."""
    if not pages:
        return {}
    result: dict[int, str] = {}
    run = (
        version.extraction_runs.filter(status=ExtractionRun.Status.READY)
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


def _safe_pdf_text(text: str, *, unicode_font: bool) -> str:
    cleaned = (text or "").replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "")
    cleaned = "".join(ch if (ch in "\n\t" or ord(ch) >= 32) else " " for ch in cleaned)
    cleaned = cleaned.replace("\t", "    ")
    if not unicode_font:
        return cleaned.encode("latin-1", errors="replace").decode("latin-1")
    return cleaned


class _ReverseIndexPDF(FPDF):
    def __init__(self, *, stamp: str, header_line: str, sha_prefix: str):
        super().__init__(orientation="L", unit="mm", format="Letter")
        self.stamp = stamp
        self.header_line = header_line
        self.sha_prefix = sha_prefix
        self.set_auto_page_break(auto=True, margin=15)
        self.set_margins(12, 14, 12)
        self.alias_nb_pages()
        self.add_font("Body", "", str(font_path("DejaVuSans")))
        self.add_font("Body", "B", str(font_path("DejaVuSans-Bold")))
        self.unicode_font = True
        self.font_name = "Body"

    def footer(self):
        self.set_y(-11)
        self.set_font(self.font_name, "", 7.5)
        self.set_text_color(100, 100, 100)
        text = _safe_pdf_text(
            f"{self.stamp}  |  {self.header_line}  |  Manifest {self.sha_prefix}  |  Page {self.page_no()} of {{nb}}",
            unicode_font=self.unicode_font,
        )
        self.cell(0, 5, text, align="C")


def _render_reverse_index_pdf(index_data: dict, *, audience: str) -> bytes:
    """Render the printable reverse index offline via fpdf2 + DejaVuSans."""
    stamp = STAMP_PRIVATE if audience == Audience.PRIVATE else STAMP_SHAREABLE
    proc = index_data["proceeding"]
    binder = index_data["binder"]
    ed = index_data["edition"]
    sha_prefix = (ed["manifest_sha256"] or "")[:16]
    header_line = f"{proc['code']} · {binder['title']} · Edition {ed['number']}"

    doc = _ReverseIndexPDF(stamp=stamp, header_line=header_line, sha_prefix=sha_prefix)
    doc.add_page()
    u = doc.unicode_font
    fn = doc.font_name

    # Stamp banner
    if audience == Audience.PRIVATE:
        doc.set_fill_color(248, 224, 224)
        doc.set_text_color(150, 24, 24)
    else:
        doc.set_fill_color(224, 240, 232)
        doc.set_text_color(18, 96, 56)
    doc.set_font(fn, "B", 9.5)
    doc.cell(0, 7, _safe_pdf_text(stamp, unicode_font=u), fill=True, new_x="LMARGIN", new_y="NEXT")
    doc.ln(2)

    # Title & metadata
    doc.set_text_color(20, 20, 20)
    doc.set_font(fn, "B", 13)
    doc.cell(
        0,
        7,
        _safe_pdf_text(f"Reverse Binder Index — {binder['title']} (Edition {ed['number']})", unicode_font=u),
        new_x="LMARGIN",
        new_y="NEXT",
    )
    doc.set_font(fn, "", 8.5)
    doc.set_text_color(75, 75, 75)
    meta_parts = [f"{proc['code']}: {proc['title']}"]
    if proc.get("court_file_number"):
        meta_parts.append(f"Court File {proc['court_file_number']}")
    if binder.get("hearing"):
        meta_parts.append(f"Hearing: {binder['hearing']}")
    meta_parts.append(f"Edition Manifest: {sha_prefix}")
    doc.cell(0, 5, _safe_pdf_text("  |  ".join(meta_parts), unicode_font=u), new_x="LMARGIN", new_y="NEXT")
    doc.ln(3)

    # Table columns (landscape Letter usable width = 279.4 - 24 = 255.4 mm)
    is_private = audience == Audience.PRIVATE
    if is_private:
        cols = [
            ("Vol", 12),
            ("Tab", 16),
            ("Leaf", 14),
            ("Printed", 18),
            ("Source", 30),
            ("PDF p.", 14),
            ("Title / Aliases", 78),
            ("Notes / Claims", 72),
        ]
    else:
        cols = [
            ("Vol", 12),
            ("Tab", 18),
            ("Leaf", 16),
            ("Printed", 20),
            ("Source", 34),
            ("PDF p.", 16),
            ("Title / Aliases", 138),
        ]

    def draw_header():
        doc.set_fill_color(236, 238, 242)
        doc.set_text_color(20, 20, 20)
        doc.set_font(fn, "B", 8)
        for label_txt, w in cols:
            doc.cell(w, 6, _safe_pdf_text(label_txt, unicode_font=u), border=1, fill=True)
        doc.ln()
        doc.set_font(fn, "", 7.5)

    draw_header()

    for row in index_data["leaves"]:
        if doc.get_y() > 192:
            doc.add_page()
            draw_header()
        src = f"{row['label']} v{row['version']}" if row.get("label") else row["kind"].upper()
        pdf_p = str(row["source_page"]) if row.get("source_page") is not None else "—"
        title_text = row.get("title") or row["kind"].capitalize()
        aliases = row.get("aliases") or []
        if aliases:
            title_text = f"{title_text} [{', '.join(aliases)}]"
        title_text = title_text[:95]

        vals = [
            str(row["volume"]),
            row.get("tab") or "—",
            str(row["leaf"]),
            row.get("printed_label") or "—",
            src,
            pdf_p,
            title_text,
        ]
        if is_private:
            extra_parts = []
            if row.get("note"):
                extra_parts.append(row["note"])
            claims = row.get("claims") or []
            if claims:
                extra_parts.append(
                    "Claims: "
                    + "; ".join(
                        f"{c.get('id', '')} {c.get('title', '')}".strip() for c in claims
                    )
                )
            vals.append(" | ".join(extra_parts)[:85])

        doc.set_text_color(30, 30, 30)
        for val, (_, w) in zip(vals, cols):
            doc.cell(w, 5.5, _safe_pdf_text(val, unicode_font=u), border="B")
        doc.ln()

    return bytes(doc.output())


def _render_reverse_index_html(index_data: dict, *, audience: str) -> bytes:
    """Render self-contained printable HTML reverse index with zero external URLs."""
    is_private = audience == Audience.PRIVATE
    stamp = STAMP_PRIVATE if is_private else STAMP_SHAREABLE
    stamp_class = "stamp-private" if is_private else "stamp-shareable"
    proc = index_data["proceeding"]
    binder = index_data["binder"]
    ed = index_data["edition"]
    sha_full = ed["manifest_sha256"] or ""
    sha_prefix = sha_full[:16]

    esc = html.escape
    rows_html = []
    prev_key = None
    for row in index_data["leaves"]:
        tab_key = (row["volume"], row["tab"])
        tr_classes = []
        if row["kind"] != "source":
            tr_classes.append("sheet")
        if prev_key is not None and tab_key != prev_key:
            tr_classes.append("tab-start")
        prev_key = tab_key

        src_cell = (
            f"{esc(row['label'])} v{row['version']}"
            if row.get("label")
            else esc(row["kind"].capitalize())
        )
        aliases_str = ", ".join(row.get("aliases") or [])
        title_cell = esc(row.get("title") or row["kind"].capitalize())
        if aliases_str:
            title_cell += f' <span class="alias">({esc(aliases_str)})</span>'
        pdf_page = str(row["source_page"]) if row.get("source_page") is not None else "—"

        extra_td = ""
        if is_private:
            parts = []
            if row.get("note"):
                parts.append(f'<div class="note">{esc(row["note"])}</div>')
            claims = row.get("claims") or []
            if claims:
                claim_str = ", ".join(
                    f"{c.get('id', '')} {c.get('title', '')}".strip() for c in claims
                )
                parts.append(f'<div class="claims">{esc(claim_str)}</div>')
            extra_td = f"<td>{''.join(parts)}</td>"

        cls_attr = f' class="{" ".join(tr_classes)}"' if tr_classes else ""
        rows_html.append(
            f"<tr{cls_attr}>"
            f"<td class=\"num\">{row['volume']}</td>"
            f"<td class=\"num\">{esc(row['tab'] or '—')}</td>"
            f"<td class=\"num\">{row['leaf']}</td>"
            f"<td class=\"num\">{esc(row['printed_label'] or '—')}</td>"
            f"<td class=\"mono\">{src_cell}</td>"
            f"<td class=\"num\">{esc(pdf_page)}</td>"
            f"<td>{title_cell}</td>"
            f"{extra_td}"
            f"</tr>"
        )

    extra_th = "<th>Notes / Linked Claims</th>" if is_private else ""
    hearing_part = f" · Hearing: {esc(binder['hearing'])}" if binder.get("hearing") else ""
    court_part = f" · Court File {esc(proc['court_file_number'])}" if proc.get("court_file_number") else ""

    doc_html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>Reverse Index — {esc(binder['title'])} Edition {ed['number']}</title>
<style>
  * {{ box-sizing: border-box; }}
  body {{ font-family: Georgia, "Times New Roman", serif; color: #111; background: #fff; margin: 24px 32px; }}
  .stamp {{ display: inline-block; padding: 4px 10px; font-family: system-ui, sans-serif; font-size: 12px; font-weight: 700; letter-spacing: 0.08em; border-radius: 3px; margin-bottom: 8px; }}
  .stamp-private {{ background: #fde8e8; color: #9b1c1c; border: 1px solid #f8b4b4; }}
  .stamp-shareable {{ background: #def7ec; color: #03543f; border: 1px solid #84e1bc; }}
  h1 {{ font-size: 22px; margin: 4px 0 6px; }}
  .meta {{ font-size: 13px; color: #444; margin: 2px 0; }}
  .mono {{ font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 12px; }}
  .num {{ font-variant-numeric: tabular-nums; }}
  table {{ border-collapse: collapse; width: 100%; margin-top: 16px; font-size: 13px; }}
  th, td {{ border-bottom: 1px solid #d1d5db; padding: 5px 7px; text-align: left; vertical-align: top; }}
  th {{ border-bottom: 2px solid #111; font-size: 12px; background: #f9fafb; }}
  tr.sheet td {{ color: #6b7280; font-style: italic; }}
  tr.tab-start td {{ border-top: 2px solid #9ca3af; }}
  .alias {{ color: #4b5563; font-size: 12px; }}
  .note {{ color: #374151; }}
  .claims {{ color: #1e40af; font-size: 12px; margin-top: 2px; }}
  @media print {{
    body {{ margin: 0; }}
    tr {{ break-inside: avoid; }}
  }}
</style>
</head>
<body>
  <div class="stamp {stamp_class}">{esc(stamp)}</div>
  <h1>{esc(binder['title'])} — Edition {ed['number']}</h1>
  <p class="meta">{esc(proc['code'])} · {esc(proc['title'])}{court_part}{hearing_part}</p>
  <p class="meta">Edition Manifest SHA-256: <span class="mono" title="{esc(sha_full)}">{esc(sha_prefix)}</span> (full: <span class="mono">{esc(sha_full)}</span>)</p>
  <table>
    <thead>
      <tr>
        <th>Vol</th>
        <th>Tab</th>
        <th>Leaf</th>
        <th>Printed</th>
        <th>Source</th>
        <th>PDF p.</th>
        <th>Document</th>
        {extra_th}
      </tr>
    </thead>
    <tbody>
      {"".join(rows_html)}
    </tbody>
  </table>
</body>
</html>
"""
    return doc_html.encode("utf-8")


VERIFY_PACK_PY = '''#!/usr/bin/env python3
"""Verify the integrity of an extracted Disconnected Hearing Pack against manifest.json.

Exits 0 if every listed file exists with matching size and SHA-256 and no
unexpected extra files are present; exits 1 otherwise.
"""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

IGNORED_NAMES = {".DS_Store", "Thumbs.db"}
IGNORED_DIRS = {"__pycache__"}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def verify_pack(pack_dir: Path) -> tuple[bool, list[str]]:
    manifest_path = pack_dir / "manifest.json"
    if not manifest_path.is_file():
        return False, [f"Missing manifest.json in {pack_dir}"]

    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except Exception as exc:
        return False, [f"Invalid manifest.json: {exc}"]

    expected: dict = manifest.get("files") or {}
    errors: list[str] = []

    for rel_path, meta in sorted(expected.items()):
        target = pack_dir / rel_path
        if not target.is_file():
            errors.append(f"MISSING: {rel_path}")
            continue
        actual_bytes = target.stat().st_size
        if actual_bytes != meta.get("bytes"):
            errors.append(f"SIZE MISMATCH: {rel_path} (expected {meta.get('bytes')}, got {actual_bytes})")
            continue
        actual_sha = sha256_file(target)
        if actual_sha != meta.get("sha256"):
            errors.append(f"SHA-256 MISMATCH: {rel_path}")

    # Detect unexpected extra files
    allowed = set(expected.keys()) | {"manifest.json"}
    for path in sorted(pack_dir.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(pack_dir)
        if any(part in IGNORED_DIRS for part in rel.parts) or rel.name in IGNORED_NAMES:
            continue
        rel_str = rel.as_posix()
        if rel_str not in allowed:
            errors.append(f"EXTRA FILE: {rel_str}")

    return len(errors) == 0, errors


def main(argv: list[str] | None = None) -> int:
    args = argv if argv is not None else sys.argv[1:]
    pack_dir = Path(args[0]).resolve() if args else Path(__file__).resolve().parent
    ok, errors = verify_pack(pack_dir)
    if ok:
        manifest = json.loads((pack_dir / "manifest.json").read_text(encoding="utf-8"))
        print(f"OK: verified {len(manifest.get('files', {}))} files in {pack_dir}")
        return 0
    for err in errors:
        print(f"ERROR: {err}", file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
'''


OPEN_READER_PY = '''#!/usr/bin/env python3
"""Zero-dependency offline localhost reader for a Disconnected Hearing Pack.

Usage:
    python3 open_reader.py [--port 0] [--no-browser]
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import re
import sqlite3
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse


def _safe_fts_query(raw: str) -> str:
    tokens = re.findall(r"[A-Za-z0-9_]+", raw or "")
    if not tokens:
        return ""
    return " ".join(f'"{t}"' for t in tokens)


def search_sqlite(db_path: Path, query: str, limit: int = 50) -> list[dict]:
    q = (query or "").strip()
    if not q or not db_path.is_file():
        return []
    uri = f"file:{db_path.as_posix()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row
    try:
        sql = """
            SELECT label, title, tab, leaf, printed_label, page,
                   snippet(pages_fts, 6, '<mark>', '</mark>', '...', 20) AS snippet,
                   bm25(pages_fts) AS rank
            FROM pages_fts
            WHERE pages_fts MATCH ?
            ORDER BY rank
            LIMIT ?
        """
        try:
            rows = conn.execute(sql, (q, limit)).fetchall()
        except sqlite3.OperationalError:
            fallback = _safe_fts_query(q)
            if not fallback:
                return []
            rows = conn.execute(sql, (fallback, limit)).fetchall()
        return [
            {
                "label": r["label"],
                "title": r["title"],
                "tab": r["tab"],
                "leaf": int(r["leaf"]) if str(r["leaf"]).isdigit() else r["leaf"],
                "printed_label": r["printed_label"],
                "page": int(r["page"]) if str(r["page"]).isdigit() else None,
                "snippet": r["snippet"],
            }
            for r in rows
        ]
    finally:
        conn.close()


def create_handler(pack_dir: Path):
    root = pack_dir.resolve()
    docs_dir = (root / "documents").resolve()
    analysis_dir = (root / "analysis").resolve()
    reader_html = root / "reader" / "index.html"
    index_json = root / "index.json"
    manifest_json = root / "manifest.json"
    reverse_html = root / "reverse_index.html"
    search_db = root / "search.sqlite"

    class HearingPackHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args) -> None:
            return

        def _send_bytes(
            self,
            data: bytes,
            content_type: str,
            status: int = HTTPStatus.OK,
            extra_headers: dict[str, str] | None = None,
        ) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            if extra_headers:
                for k, v in extra_headers.items():
                    self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)

        def _send_json(self, payload: object, status: int = HTTPStatus.OK) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self._send_bytes(body, "application/json; charset=utf-8", status=status)

        def _serve_pdf(self, target: Path) -> None:
            data = target.read_bytes()
            total = len(data)
            range_hdr = self.headers.get("Range")
            if range_hdr and range_hdr.startswith("bytes="):
                spec = range_hdr[6:].split(",")[0].strip()
                start_s, _, end_s = spec.partition("-")
                try:
                    start = int(start_s) if start_s else 0
                    end = int(end_s) if end_s else total - 1
                    end = min(end, total - 1)
                    if 0 <= start <= end < total:
                        chunk = data[start : end + 1]
                        self._send_bytes(
                            chunk,
                            "application/pdf",
                            status=HTTPStatus.PARTIAL_CONTENT,
                            extra_headers={
                                "Accept-Ranges": "bytes",
                                "Content-Range": f"bytes {start}-{end}/{total}",
                            },
                        )
                        return
                except ValueError:
                    pass
            self._send_bytes(data, "application/pdf", extra_headers={"Accept-Ranges": "bytes"})

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path

            if path in ("/", "/index.html"):
                if not reader_html.is_file():
                    self._send_bytes(b"Missing reader/index.html", "text/plain", status=HTTPStatus.NOT_FOUND)
                    return
                self._send_bytes(reader_html.read_bytes(), "text/html; charset=utf-8")
                return

            if path == "/api/index":
                if not index_json.is_file():
                    self._send_json({"detail": "Missing index.json"}, status=HTTPStatus.NOT_FOUND)
                    return
                self._send_bytes(index_json.read_bytes(), "application/json; charset=utf-8")
                return

            if path == "/api/manifest":
                if not manifest_json.is_file():
                    self._send_json({"detail": "Missing manifest.json"}, status=HTTPStatus.NOT_FOUND)
                    return
                self._send_bytes(manifest_json.read_bytes(), "application/json; charset=utf-8")
                return

            if path == "/api/reverse-index":
                if not reverse_html.is_file():
                    self._send_bytes(b"Missing reverse_index.html", "text/plain", status=HTTPStatus.NOT_FOUND)
                    return
                self._send_bytes(reverse_html.read_bytes(), "text/html; charset=utf-8")
                return

            if path == "/api/search":
                qs = parse_qs(parsed.query)
                q = (qs.get("q") or [""])[0]
                results = search_sqlite(search_db, q)
                self._send_json({"query": q, "results": results})
                return

            for prefix, base_dir in (("/documents/", docs_dir), ("/analysis/", analysis_dir)):
                if not path.startswith(prefix):
                    continue
                rel_name = unquote(path[len(prefix):]).lstrip("/")
                target = (base_dir / rel_name).resolve()
                try:
                    target.relative_to(base_dir)
                except ValueError:
                    self._send_bytes(b"Forbidden", "text/plain", status=HTTPStatus.FORBIDDEN)
                    return
                if not target.is_file():
                    self._send_bytes(b"Not found", "text/plain", status=HTTPStatus.NOT_FOUND)
                    return
                ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
                if target.suffix == ".svg":
                    ctype = "image/svg+xml"
                if ctype == "application/pdf":
                    self._serve_pdf(target)
                else:
                    self._send_bytes(target.read_bytes(), ctype)
                return

            self._send_bytes(b"Not found", "text/plain", status=HTTPStatus.NOT_FOUND)

    return HearingPackHandler


def create_server(pack_dir: Path, host: str = "127.0.0.1", port: int = 0) -> ThreadingHTTPServer:
    handler = create_handler(pack_dir)
    return ThreadingHTTPServer((host, port), handler)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Offline localhost reader for a Disconnected Hearing Pack.")
    parser.add_argument("--port", type=int, default=0, help="Port on 127.0.0.1 (0 picks an available port)")
    parser.add_argument("--no-browser", action="store_true", help="Do not open a browser window automatically")
    parser.add_argument("--dir", type=Path, default=Path(__file__).resolve().parent, help="Extracted pack directory")
    args = parser.parse_args(argv)

    server = create_server(args.dir, host="127.0.0.1", port=args.port)
    actual_port = server.server_address[1]
    url = f"http://127.0.0.1:{actual_port}/"
    print(f"Hearing pack offline reader running at {url} (Ctrl-C to stop)")
    if not args.no_browser:
        try:
            webbrowser.open(url)
        except Exception:
            pass
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
'''


READER_INDEX_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Disconnected Hearing Pack Reader</title>
<style>
  * { box-sizing: border-box; }
  html, body { margin: 0; height: 100%; font-family: system-ui, -apple-system, sans-serif; color: #111827; background: #f3f4f6; }
  .app { display: flex; flex-direction: column; height: 100%; }
  header { display: flex; align-items: center; gap: 12px; padding: 10px 16px; background: #111827; color: #f9fafb; flex-shrink: 0; }
  header h1 { font-size: 15px; margin: 0; font-weight: 600; }
  header .meta { font-size: 12px; color: #d1d5db; }
  header .spacer { flex: 1; }
  .badge { font-size: 11px; font-weight: 700; letter-spacing: 0.06em; padding: 3px 8px; border-radius: 3px; }
  .badge-private { background: #991b1b; color: #fee2e2; }
  .badge-shareable { background: #065f46; color: #d1fae5; }
  .hdr-link { color: #93c5fd; font-size: 12px; text-decoration: none; border: 1px solid #374151; padding: 4px 8px; border-radius: 4px; }
  .hdr-link:hover { background: #1f2937; }
  .workspace { display: flex; flex: 1; min-height: 0; }
  aside { width: 370px; max-width: 45vw; background: #fff; border-right: 1px solid #d1d5db; display: flex; flex-direction: column; min-height: 0; }
  .tabs { display: flex; border-bottom: 1px solid #e5e7eb; }
  .tabs button { flex: 1; padding: 9px 6px; border: 0; background: #f9fafb; cursor: pointer; font-size: 12px; font-weight: 600; color: #4b5563; border-bottom: 2px solid transparent; }
  .tabs button.active { background: #fff; color: #111827; border-bottom-color: #2563eb; }
  .controls { padding: 8px 10px; border-bottom: 1px solid #e5e7eb; display: flex; gap: 6px; }
  .controls input { flex: 1; padding: 6px 8px; border: 1px solid #d1d5db; border-radius: 4px; font-size: 13px; }
  .controls button { padding: 6px 10px; border: 1px solid #2563eb; background: #2563eb; color: #fff; border-radius: 4px; font-size: 12px; cursor: pointer; }
  .list { flex: 1; overflow: auto; padding: 6px; }
  .item { padding: 8px 10px; border-radius: 4px; border: 1px solid transparent; cursor: pointer; margin-bottom: 4px; }
  .item:hover { background: #f3f4f6; }
  .item.selected { background: #eff6ff; border-color: #93c5fd; }
  .item-top { display: flex; justify-content: space-between; gap: 8px; font-size: 12px; font-weight: 600; }
  .item-sub { font-size: 12px; color: #4b5563; margin-top: 2px; }
  .item-note { font-size: 11px; color: #6b7280; margin-top: 3px; }
  .mono { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; }
  mark { background: #fef08a; padding: 0 2px; border-radius: 2px; }
  main { flex: 1; display: flex; flex-direction: column; min-width: 0; background: #e5e7eb; }
  .viewer-bar { padding: 8px 14px; background: #fff; border-bottom: 1px solid #d1d5db; font-size: 13px; display: flex; flex-wrap: wrap; gap: 10px; align-items: center; }
  .viewer-bar .pill { background: #f3f4f6; padding: 2px 7px; border-radius: 3px; font-size: 12px; }
  .viewer-frame { flex: 1; border: 0; width: 100%; height: 100%; background: #525659; }
  .empty { padding: 24px; color: #6b7280; font-size: 13px; text-align: center; }
  .files { margin: 4px 0 0; padding: 0 0 0 16px; font-size: 12px; }
  .files a { color: #1d4ed8; }
</style>
</head>
<body>
<div class="app">
  <header>
    <div>
      <h1 id="pack-title">Loading hearing pack...</h1>
      <div class="meta" id="pack-meta"></div>
    </div>
    <span class="spacer"></span>
    <span id="pack-badge" class="badge"></span>
    <a class="hdr-link" href="/api/reverse-index" target="_blank" rel="noopener">Printable Reverse Index</a>
  </header>
  <div class="workspace">
    <aside>
      <div class="tabs" role="tablist">
        <button id="tab-binder" class="active" type="button">Binder / Reverse</button>
        <button id="tab-docs" type="button">Documents</button>
        <button id="tab-search" type="button">Full-Text Search</button>
        <button id="tab-analysis" type="button">Analysis</button>
      </div>
      <div class="controls">
        <input id="query-input" type="search" placeholder="Filter by vol, tab, leaf, label, alias...">
        <button id="query-btn" type="button" style="display:none">Search</button>
      </div>
      <div class="list" id="list-pane"></div>
    </aside>
    <main>
      <div class="viewer-bar" id="viewer-bar">
        <span>Select a leaf, document, or search hit to view its PDF page.</span>
      </div>
      <iframe id="pdf-frame" name="pdf-frame" class="viewer-frame" title="PDF Viewer"></iframe>
    </main>
  </div>
</div>
<script>
(function() {
  let packIndex = null;
  let activeTab = "binder";
  let selectedKey = null;

  const titleEl = document.getElementById("pack-title");
  const metaEl = document.getElementById("pack-meta");
  const badgeEl = document.getElementById("pack-badge");
  const listEl = document.getElementById("list-pane");
  const inputEl = document.getElementById("query-input");
  const searchBtn = document.getElementById("query-btn");
  const barEl = document.getElementById("viewer-bar");
  const frameEl = document.getElementById("pdf-frame");

  function esc(s) {
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;")
      .replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  }

  function openLeaf(leaf) {
    selectedKey = leaf.volume + ":" + leaf.leaf;
    const parts = [
      '<span class="pill mono">Vol ' + leaf.volume + ' · Tab ' + esc(leaf.tab || "-") + ' · Leaf ' + leaf.leaf + '</span>'
    ];
    if (leaf.printed_label) {
      parts.push('<span class="pill mono">Printed: ' + esc(leaf.printed_label) + '</span>');
    }
    if (leaf.label) {
      parts.push('<span class="pill mono">' + esc(leaf.label) + ' v' + leaf.version + ' · PDF p. ' + leaf.source_page + '</span>');
    }
    if (leaf.aliases && leaf.aliases.length) {
      parts.push('<span class="pill">' + esc(leaf.aliases.join(", ")) + '</span>');
    }
    if (leaf.title) {
      parts.push('<strong>' + esc(leaf.title) + '</strong>');
    }
    if (leaf.note) {
      parts.push('<span class="pill">Note: ' + esc(leaf.note) + '</span>');
    }
    if (leaf.claims && leaf.claims.length) {
      const cText = leaf.claims.map(c => ((c.id || "") + " " + (c.title || "")).trim()).join("; ");
      parts.push('<span class="pill">Claims: ' + esc(cText) + '</span>');
    }
    barEl.innerHTML = parts.join("");
    if (leaf.pdf && leaf.source_page) {
      frameEl.src = "/" + leaf.pdf + "#page=" + leaf.source_page;
    } else {
      frameEl.removeAttribute("src");
    }
  }

  function renderBinder() {
    if (!packIndex) return;
    const q = inputEl.value.trim().toLowerCase();
    const leaves = packIndex.leaves.filter(l => {
      if (!q) return true;
      const hay = [
        "vol " + l.volume, "tab " + l.tab, "leaf " + l.leaf,
        l.printed_label, l.label, l.title, (l.aliases || []).join(" "), l.note || ""
      ].join(" ").toLowerCase();
      return hay.includes(q);
    });
    if (!leaves.length) {
      listEl.innerHTML = '<div class="empty">No matching binder leaves.</div>';
      return;
    }
    listEl.innerHTML = leaves.map((l, idx) => {
      const key = l.volume + ":" + l.leaf;
      const sel = key === selectedKey ? " selected" : "";
      const src = l.label ? (esc(l.label) + " v" + l.version + " p." + l.source_page) : esc(l.kind);
      const noteLine = l.note ? '<div class="item-note">' + esc(l.note) + '</div>' : "";
      return '<div class="item' + sel + '" data-idx="' + idx + '">' +
        '<div class="item-top"><span class="mono">Vol ' + l.volume + ' · Tab ' + esc(l.tab || "-") + ' · Leaf ' + l.leaf +
        (l.printed_label ? ' (p. ' + esc(l.printed_label) + ')' : '') + '</span><span class="mono">' + src + '</span></div>' +
        '<div class="item-sub">' + esc(l.title || l.kind) + (l.aliases && l.aliases.length ? ' · ' + esc(l.aliases.join(", ")) : '') + '</div>' +
        noteLine + '</div>';
    }).join("");
    listEl.querySelectorAll(".item").forEach(el => {
      el.addEventListener("click", () => {
        const leaf = leaves[Number(el.getAttribute("data-idx"))];
        openLeaf(leaf);
        renderBinder();
      });
    });
  }

  function renderDocs() {
    if (!packIndex) return;
    const q = inputEl.value.trim().toLowerCase();
    const docs = packIndex.documents.filter(d => {
      if (!q) return true;
      const hay = [d.label, d.title, (d.aliases || []).join(" ")].join(" ").toLowerCase();
      return hay.includes(q);
    });
    if (!docs.length) {
      listEl.innerHTML = '<div class="empty">No matching documents.</div>';
      return;
    }
    listEl.innerHTML = docs.map((d, idx) => {
      const pages = (d.pages_included || []).join(", ");
      return '<div class="item" data-idx="' + idx + '">' +
        '<div class="item-top"><span class="mono">' + esc(d.label) + ' v' + d.version + '</span>' +
        '<span class="mono">' + esc((d.aliases || []).join(", ")) + '</span></div>' +
        '<div class="item-sub">' + esc(d.title) + '</div>' +
        '<div class="item-note">Included PDF pages: ' + esc(pages) + '</div></div>';
    }).join("");
    listEl.querySelectorAll(".item").forEach(el => {
      el.addEventListener("click", () => {
        const doc = docs[Number(el.getAttribute("data-idx"))];
        const firstLeaf = packIndex.leaves.find(l => l.label === doc.label && l.version === doc.version);
        if (firstLeaf) openLeaf(firstLeaf);
      });
    });
  }

  function renderAnalysis() {
    if (!packIndex) return;
    const q = inputEl.value.trim().toLowerCase();
    const items = (packIndex.analysis || []).filter(a => {
      if (!q) return true;
      return [a.local_id, a.title, a.kind_label].join(" ").toLowerCase().includes(q);
    });
    if (!items.length) {
      listEl.innerHTML = '<div class="empty">No analysis exports in this pack.</div>';
      return;
    }
    listEl.innerHTML = items.map(a =>
      '<div class="item"><div class="item-top"><span class="mono">' + esc(a.local_id) + '</span>' +
      '<span>' + esc(a.kind_label) + '</span></div>' +
      '<div class="item-sub">' + esc(a.title) + '</div>' +
      '<div class="item-note">' + esc(a.audience_label) + ' · frozen ' + esc(a.frozen_at || "") +
      (a.binder_edition ? ' · ' + esc(a.binder_edition) : '') + '</div>' +
      '<ul class="files">' + a.files.map(f =>
        '<li><a href="/' + esc(f.path) + '" target="pdf-frame">' + esc(f.name) + '</a></li>').join("") +
      '</ul></div>'
    ).join("");
  }

  async function runSearch() {
    const q = inputEl.value.trim();
    if (!q) {
      listEl.innerHTML = '<div class="empty">Enter search terms to query the offline SQLite FTS5 index.</div>';
      return;
    }
    const res = await fetch("/api/search?q=" + encodeURIComponent(q));
    const data = await res.json();
    const hits = data.results || [];
    if (!hits.length) {
      listEl.innerHTML = '<div class="empty">No search hits for "' + esc(q) + '".</div>';
      return;
    }
    listEl.innerHTML = hits.map((h, idx) =>
      '<div class="item" data-idx="' + idx + '">' +
      '<div class="item-top"><span class="mono">' + esc(h.label || "Note") + (h.page ? " p." + h.page : "") + '</span>' +
      '<span class="mono">Tab ' + esc(h.tab || "-") + ' · Leaf ' + esc(h.leaf) + '</span></div>' +
      '<div class="item-sub">' + esc(h.title || "") + '</div>' +
      '<div class="item-note">' + (h.snippet || "") + '</div></div>'
    ).join("");
    listEl.querySelectorAll(".item").forEach(el => {
      el.addEventListener("click", () => {
        const h = hits[Number(el.getAttribute("data-idx"))];
        const exp = (packIndex.analysis || []).find(a => a.local_id === h.label);
        if (exp && exp.main) {
          barEl.innerHTML = '<span class="pill mono">' + esc(exp.local_id) + '</span><strong>' + esc(exp.title) + '</strong>';
          frameEl.src = "/" + exp.main;
          return;
        }
        const match = packIndex.leaves.find(l => String(l.leaf) === String(h.leaf) && l.tab === h.tab);
        if (match) openLeaf(match);
      });
    });
  }

  function switchTab(next) {
    activeTab = next;
    document.getElementById("tab-binder").classList.toggle("active", next === "binder");
    document.getElementById("tab-docs").classList.toggle("active", next === "docs");
    document.getElementById("tab-search").classList.toggle("active", next === "search");
    document.getElementById("tab-analysis").classList.toggle("active", next === "analysis");
    searchBtn.style.display = next === "search" ? "" : "none";
    inputEl.placeholder = next === "search"
      ? "Search full text (SQLite FTS5)..."
      : "Filter by vol, tab, leaf, label, alias...";
    if (next === "binder") renderBinder();
    else if (next === "docs") renderDocs();
    else if (next === "analysis") renderAnalysis();
    else runSearch();
  }

  document.getElementById("tab-binder").addEventListener("click", () => switchTab("binder"));
  document.getElementById("tab-docs").addEventListener("click", () => switchTab("docs"));
  document.getElementById("tab-search").addEventListener("click", () => switchTab("search"));
  document.getElementById("tab-analysis").addEventListener("click", () => switchTab("analysis"));
  searchBtn.addEventListener("click", runSearch);
  inputEl.addEventListener("input", () => {
    if (activeTab === "binder") renderBinder();
    else if (activeTab === "docs") renderDocs();
    else if (activeTab === "analysis") renderAnalysis();
  });
  inputEl.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && activeTab === "search") runSearch();
  });

  fetch("/api/index").then(r => r.json()).then(data => {
    packIndex = data;
    titleEl.textContent = data.binder.title + " — Edition " + data.edition.number;
    metaEl.textContent = data.proceeding.code + " · " + data.proceeding.title +
      (data.proceeding.court_file_number ? " · " + data.proceeding.court_file_number : "");
    const isPriv = data.audience === "private";
    badgeEl.textContent = isPriv ? "PRIVATE — DO NOT DISTRIBUTE" : "SHAREABLE COURT EDITION";
    badgeEl.className = "badge " + (isPriv ? "badge-private" : "badge-shareable");
    renderBinder();
    const firstSource = data.leaves.find(l => l.pdf && l.source_page);
    if (firstSource) openLeaf(firstSource);
  });
})();
</script>
</body>
</html>
"""


_SNAPSHOT_REF = re.compile(r"^EX[1-9]\d{0,8}$")
ANALYSIS_KIND_LABELS = {
    "chronology": "Chronology",
    "matrix": "Claim-element matrix",
    "relationship": "Incident relationship diagrams",
    "proof": "Proof chart",
    "key_events": "Key-event checklist",
    "worksheet": "Argument worksheet",
}


def _resolve_analysis_snapshots(proceeding, edition: BinderEdition, refs, audience: str) -> list:
    """READY analysis exports of this proceeding that may go into a pack for ``audience`` (ids or EX ids).

    Unknown or foreign references all get the same message. A private export never goes into a shareable pack,
    and an export resolved against another binder edition is refused (its leaf numbers would not match the paper).
    """
    from caseorg_legal.analysis.models import GraphSnapshot  # lazy: analysis renders with this module's stamps

    if refs in (None, "", []):
        return []
    if not isinstance(refs, (list, tuple)):
        raise ExportValidationError("analysis_snapshots must be a list of analysis export ids.")
    found: dict[int, object] = {}
    for ref in refs:
        text = str(ref).strip()
        qs = GraphSnapshot.objects.filter(proceeding=proceeding)
        if isinstance(ref, int) and not isinstance(ref, bool) or text.isdigit():
            snap = qs.filter(pk=int(text)).first() if len(text) <= 18 else None
        elif _SNAPSHOT_REF.match(text):
            snap = qs.filter(local_id=text).first()
        else:
            snap = None
        if snap is None:
            raise ExportValidationError(f"Analysis export {text[:40]!r} was not found in this case.")
        if snap.status != GraphSnapshot.Status.READY:
            raise ExportValidationError(f"Analysis export {snap.local_id} is not ready yet.")
        if audience == Audience.SHAREABLE and snap.audience != "shareable":
            raise ExportValidationError(
                f"Analysis export {snap.local_id} is private work product and cannot go into a shareable pack."
            )
        if snap.binder_edition_id is not None and snap.binder_edition_id != edition.id:
            raise ExportValidationError(
                f"Analysis export {snap.local_id} gives paper locations in another binder edition; "
                "prepare it again with this edition."
            )
        found[snap.pk] = snap
    return [found[k] for k in sorted(found)]


def _analysis_source_blocks(proceeding, user, snapshots: list, destination: str) -> list[dict]:
    """Recheck live policy for every source an analysis export cites (its files are frozen, the grants are not)."""
    from caseorg_core.documents.models import EvidenceItem

    blocked: list[dict] = []
    for snap in snapshots:
        for src in (snap.data or {}).get("sources") or []:
            label = str(src.get("evidence_label") or "")
            number = src.get("version")
            item = EvidenceItem.objects.filter(label=label).first()
            version = item.versions.filter(number=number).first() if item is not None and number else None
            if item is None:
                decision = policy.Decision(False, policy.NO_GRANT)
            else:
                decision = policy.decide(user, proceeding, item=item, version=version, destination=destination)
            if not decision.allowed:
                blocked.append({
                    "label": label,
                    "version": number,
                    "reason_code": decision.reason_code,
                    "reason": policy.FLAG_LABELS.get(decision.reason_code, decision.reason_code),
                    "flags": list(decision.flags),
                    "analysis_export": snap.local_id,
                })
    return blocked


def _analysis_pack_files(snap) -> dict[str, tuple[str, bytes]]:
    """{name: (media_type, bytes)} of a frozen export, checked against its stored hashes; the nested ZIP is left
    out (the pack manifest already covers every file)."""
    out: dict[str, tuple[str, bytes]] = {}
    for f in snap.files.order_by("name"):
        if f.name == "export.zip" or "/" in f.name or "\\" in f.name or f.name.startswith("."):
            continue
        content = bytes(f.content)
        if _sha256_bytes(content) != f.sha256:
            raise ExportValidationError(f"Analysis export {snap.local_id} failed its integrity check.")
        out[f.name] = (f.media_type, content)
    return out


def _analysis_fts_rows(snap, *, is_private: bool) -> list[dict]:
    """Search rows taken only from text present in the frozen snapshot data."""
    data = snap.data or {}
    kind = data.get("kind") or snap.kind
    label = snap.local_id
    head = f"{snap.local_id} · {ANALYSIS_KIND_LABELS.get(kind, kind)}"
    rows: list[dict] = []

    def add(title: str, *texts):
        text = "\n".join(str(t) for t in texts if t)
        if text.strip():
            rows.append({"label": label, "title": f"{head}: {title}"[:300], "tab": "", "leaf": "",
                         "printed_label": "", "page": None, "text": text})

    for r in (data.get("chronology") or {}).get("rows") or []:
        add(f"row {r.get('n')} · {r.get('date_label', '')}", r.get("date_label"), r.get("description"),
            r.get("dispute"), " ".join(r.get("sources") or []))
    for claim in (data.get("matrix") or {}).get("claims") or []:
        for el in claim.get("elements") or []:
            for p in el.get("propositions") or []:
                add(f"{claim.get('local_id', '')} · {el.get('label', '')}", p.get("local_id"), p.get("text"))
    rel = data.get("relationship") or {}
    for r in rel.get("register") or []:
        add(f"register {r.get('ref', '')}", r.get("ref"), r.get("relation"), r.get("from"), r.get("to"),
            r.get("explanation"), " ".join(r.get("sources") or []))
    for step in (data.get("proof") or {}).get("steps") or []:
        premises = [p.get("label") for g in step.get("groups") or [] for p in g.get("premises") or []]
        add(f"step {step.get('local_id', '')}", step.get("conclusion"), step.get("reasoning"), *premises)
    if is_private and snap.audience != "shareable":
        for r in (data.get("key_events") or {}).get("rows") or []:
            add(f"key event · {r.get('date_label', '')}", r.get("description"), r.get("explanation"))
        for arg in (data.get("worksheet") or {}).get("arguments") or []:
            add(f"argument · {arg.get('title', '')}", arg.get("title"), *(arg.get("steps") or []))
    return rows


def build_hearing_pack(
    edition: BinderEdition,
    user,
    *,
    audience: str = Audience.PRIVATE,
    analysis_snapshots: list | None = None,
) -> ExportResult:
    """Validate policy and build a deterministic Disconnected Hearing Pack ZIP.

    ``analysis_snapshots`` (optional): READY analysis exports (GraphSnapshot ids or EX ids) of the same
    proceeding to carry under ``analysis/<EX id>/``; a private export is refused for a shareable pack.
    """
    if not edition.is_frozen:
        raise ExportValidationError("Only a frozen binder edition may be exported as a hearing pack.")

    audience = (audience or Audience.PRIVATE).strip().lower()
    if audience not in (Audience.PRIVATE, Audience.SHAREABLE):
        raise ExportValidationError("Audience must be 'private' or 'shareable'.")

    proceeding = edition.binder.proceeding
    binder = edition.binder
    is_private = audience == Audience.PRIVATE
    destination = policy.EXPORT_PRIVATE if is_private else policy.EXPORT_SHARED
    snapshots = _resolve_analysis_snapshots(proceeding, edition, analysis_snapshots, audience)

    leaves = list(
        edition.leaves.select_related("version__evidence_item", "version__blob")
        .order_by("volume", "leaf")
    )
    placements = list(
        edition.placements.select_related("version__evidence_item").order_by("id")
    )

    # Collect every unique DocumentVersion placed in this frozen edition.
    versions_by_id: dict[int, DocumentVersion] = {}
    pages_by_version: dict[int, set[int]] = {}
    for leaf in leaves:
        if leaf.kind == BinderLeaf.Kind.SOURCE and leaf.version is not None:
            versions_by_id[leaf.version_id] = leaf.version
            if leaf.source_page is not None:
                pages_by_version.setdefault(leaf.version_id, set()).add(leaf.source_page)
    for p in placements:
        if p.version is not None:
            versions_by_id.setdefault(p.version_id, p.version)

    ordered_versions = sorted(
        versions_by_id.values(),
        key=lambda v: (v.evidence_item.label, v.number, v.id),
    )

    # Recheck live policy for EVERY EvidenceItem / DocumentVersion at export time.
    blocked: list[dict] = []
    for version in ordered_versions:
        item = version.evidence_item
        decision = policy.decide(
            user,
            proceeding,
            item=item,
            version=version,
            destination=destination,
        )
        if not decision.allowed:
            blocked.append(
                {
                    "label": item.label,
                    "version": version.number,
                    "reason_code": decision.reason_code,
                    "reason": policy.FLAG_LABELS.get(decision.reason_code, decision.reason_code),
                    "flags": list(decision.flags),
                }
            )

    blocked.extend(_analysis_source_blocks(proceeding, user, snapshots, destination))

    if blocked:
        labels = ", ".join(f"{b['label']} v{b['version']} ({b['reason_code']})" for b in blocked)
        raise ExportPolicyError(
            f"Export refused by access policy for {audience} pack: {labels}.",
            blocked_items=blocked,
        )

    # Aliases (only label strings, never CaseAlias.notes in shareable packs).
    alias_map = services._alias_map(proceeding)

    # Assemble PDFs and per-page extracted text ONLY for included pages.
    pack_files: dict[str, bytes] = {}
    pdf_path_for_version: dict[int, str] = {}
    page_texts_by_version: dict[int, dict[int, str]] = {}
    documents_index: list[dict] = []

    for version in ordered_versions:
        item = version.evidence_item
        rel_pdf = f"documents/{_slug(item.label)}-v{version.number}.pdf"
        pdf_bytes = _display_pdf_bytes(version)
        pack_files[rel_pdf] = pdf_bytes
        pdf_path_for_version[version.id] = rel_pdf

        included_pages = sorted(pages_by_version.get(version.id, set()))
        page_texts_by_version[version.id] = _extract_page_texts(
            version, set(included_pages), pdf_bytes
        )
        documents_index.append(
            {
                "label": item.label,
                "version": version.number,
                "title": item.title,
                "aliases": sorted(alias_map.get(item.pk, [])),
                "pdf": rel_pdf,
                "pages_included": included_pages,
            }
        )

    # Build index.json entries and FTS5 rows.
    leaf_entries: list[dict] = []
    fts_rows: list[dict] = []
    volumes_map: dict[int, dict[str, list[dict]]] = {}

    for leaf in leaves:
        version = leaf.version if leaf.kind == BinderLeaf.Kind.SOURCE else None
        item = version.evidence_item if version is not None else None
        item_aliases = sorted(alias_map.get(item.pk, [])) if item is not None else []

        entry: dict = {
            "volume": leaf.volume,
            "tab": leaf.tab,
            "leaf": leaf.leaf,
            "printed_label": leaf.printed_label,
            "kind": leaf.kind,
            "label": item.label if item is not None else None,
            "version": version.number if version is not None else None,
            "title": (
                item.title
                if item is not None
                else {"cover": "Cover / tab sheet", "insert": "Inserted sheet", "blank": "Blank leaf"}.get(
                    leaf.kind, ""
                )
            ),
            "aliases": item_aliases,
            "pdf": pdf_path_for_version.get(version.id) if version is not None else None,
            "source_page": leaf.source_page if version is not None else None,
        }

        claims_list: list[dict] = []
        if is_private:
            if leaf.note:
                entry["note"] = leaf.note
            if version is not None:
                raw_uses = services._claim_uses(proceeding, version, leaf.source_page)
                for u in raw_uses:
                    cid = u.get("local_id") or u.get("claim") or ""
                    ctitle = u.get("title") or ""
                    if cid or ctitle:
                        claims_list.append({"id": cid, "title": ctitle})
                if claims_list:
                    entry["claims"] = claims_list

        leaf_entries.append(entry)
        volumes_map.setdefault(leaf.volume, {}).setdefault(leaf.tab, []).append(entry)

        # Populate search.sqlite rows strictly respecting audience.
        if version is not None and leaf.source_page is not None:
            page_text = page_texts_by_version.get(version.id, {}).get(leaf.source_page, "")
            parts = [page_text] if page_text else []
            if is_private:
                if leaf.note:
                    parts.append(leaf.note)
                for c in claims_list:
                    parts.append(f"{c['id']} {c['title']}".strip())
            fts_rows.append(
                {
                    "label": item.label,
                    "title": item.title,
                    "tab": leaf.tab,
                    "leaf": leaf.leaf,
                    "printed_label": leaf.printed_label,
                    "page": leaf.source_page,
                    "text": "\n".join(parts),
                }
            )
        elif is_private and leaf.note:
            fts_rows.append(
                {
                    "label": "",
                    "title": entry["title"],
                    "tab": leaf.tab,
                    "leaf": leaf.leaf,
                    "printed_label": leaf.printed_label,
                    "page": None,
                    "text": leaf.note,
                }
            )

    analysis_index: list[dict] = []
    for snap in snapshots:
        files = _analysis_pack_files(snap)
        entries = []
        for name, (media_type, content) in sorted(files.items()):
            rel = f"analysis/{snap.local_id}/{name}"
            pack_files[rel] = content
            entries.append({"name": name, "path": rel, "media_type": media_type,
                            "sha256": _sha256_bytes(content), "bytes": len(content)})
        main = next((e["path"] for e in entries if e["name"].endswith(".pdf")), entries[0]["path"] if entries else None)
        ed_label = None
        if snap.binder_edition_id is not None:
            ed_label = ((snap.data or {}).get("binder_edition") or {}).get("label") or f"Edition {edition.number}"
        analysis_index.append({
            "local_id": snap.local_id,
            "title": snap.title,
            "kind": snap.kind,
            "kind_label": ANALYSIS_KIND_LABELS.get(snap.kind, snap.kind),
            "audience": snap.audience,
            "audience_label": "Shareable court edition" if snap.audience == "shareable" else "Private work product",
            "frozen_at": snap.frozen_at.astimezone(dt_timezone.utc).isoformat() if snap.frozen_at else None,
            "binder_edition": ed_label,
            "data_sha256": snap.data_sha256,
            "manifest_sha256": snap.manifest_sha256,
            "main": main,
            "files": entries,
        })
        fts_rows.extend(_analysis_fts_rows(snap, is_private=is_private))

    volumes_list = [
        {
            "volume": vol,
            "tabs": [{"tab": tab, "leaves": tab_leaves} for tab, tab_leaves in tabs.items()],
        }
        for vol, tabs in sorted(volumes_map.items())
    ]

    binder_meta: dict = {
        "id": binder.id,
        "title": binder.title,
        "hearing": binder.hearing,
        "audience": binder.audience,
    }
    if is_private and binder.purpose:
        binder_meta["purpose"] = binder.purpose

    index_data = {
        "format": PACK_INDEX_FORMAT,
        "audience": audience,
        "proceeding": {
            "code": proceeding.code,
            "title": proceeding.title,
            "court_file_number": proceeding.court_file_number,
        },
        "binder": binder_meta,
        "edition": {
            "id": edition.id,
            "number": edition.number,
            "frozen_at": edition.frozen_at.isoformat() if edition.frozen_at else None,
            "manifest_sha256": edition.manifest_sha256,
        },
        "documents": documents_index,
        "volumes": volumes_list,
        "leaves": leaf_entries,
        "analysis": analysis_index,
    }

    pack_files["index.json"] = _json_bytes(index_data)
    pack_files["search.sqlite"] = _build_search_sqlite(fts_rows, audience=audience)
    pack_files["reverse_index.html"] = _render_reverse_index_html(index_data, audience=audience)
    pack_files["reverse_index.pdf"] = _render_reverse_index_pdf(index_data, audience=audience)
    pack_files["reader/index.html"] = READER_INDEX_HTML.encode("utf-8")
    pack_files["open_reader.py"] = OPEN_READER_PY.encode("utf-8")
    pack_files["verify_pack.py"] = VERIFY_PACK_PY.encode("utf-8")

    exported_at = timezone.now().astimezone(dt_timezone.utc).isoformat()
    files_inventory = {
        rel_path: {"sha256": _sha256_bytes(data), "bytes": len(data)}
        for rel_path, data in sorted(pack_files.items())
    }
    manifest_data = {
        "format": PACK_MANIFEST_FORMAT,
        "proceeding": index_data["proceeding"],
        "binder": binder_meta,
        "edition": edition.number,
        "edition_id": edition.id,
        "audience": audience,
        "exported_at": exported_at,
        "edition_manifest_sha256": edition.manifest_sha256,
        "files": files_inventory,
    }
    if analysis_index:
        manifest_data["analysis_exports"] = [a["local_id"] for a in analysis_index]
    manifest_bytes = _json_bytes(manifest_data)
    pack_manifest_sha256 = _sha256_bytes(manifest_bytes)
    pack_files["manifest.json"] = manifest_bytes

    # Deterministic ZIP archive
    ts = edition.frozen_at.astimezone(dt_timezone.utc) if edition.frozen_at else datetime(2026, 1, 1, tzinfo=dt_timezone.utc)
    zip_dt = (max(1980, ts.year), ts.month, ts.day, ts.hour, ts.minute, ts.second)

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for rel_path in sorted(pack_files.keys()):
            info = zipfile.ZipInfo(filename=rel_path, date_time=zip_dt)
            info.compress_type = zipfile.ZIP_DEFLATED
            mode = 0o755 if rel_path.endswith(".py") else 0o644
            info.external_attr = mode << 16
            zf.writestr(info, pack_files[rel_path])

    filename = f"hearing-pack-{_slug(proceeding.code)}-ed{edition.number}-{audience}.zip"
    audit.record(user, services.AUDIT_HEARING_PACK,
                 target=("binder edition", edition.id, f"{edition.binder.title} ed. {edition.number}"),
                 proceeding=proceeding,
                 detail={"audience": audience, "filename": filename, "files": len(pack_files),
                         "manifest_sha256": pack_manifest_sha256,
                         "analysis_exports": len(snapshots)})
    return ExportResult(
        filename=filename,
        content=buf.getvalue(),
        manifest_sha256=pack_manifest_sha256,
        edition_manifest_sha256=edition.manifest_sha256,
        audience=audience,
        file_count=len(pack_files),
    )
