"""Python scripts written into a hearing pack: the offline verifier and the localhost reader."""

from __future__ import annotations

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
