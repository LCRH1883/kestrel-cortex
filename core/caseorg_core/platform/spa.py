"""Fallback SPA index view for desktop / standalone mode (no Nginx).

WhiteNoise serves static assets (``/assets/...``, ``/pdfjs/...``, icons) directly from
``settings.WEB_DIST_DIR``. Any remaining non-API, non-MCP, non-static client-side route
(such as ``/``, ``/c/C1/case``, ``/settings``) falls through to ``spa_index_view`` which
returns ``index.html`` with ``SecurityHeadersMiddleware`` headers intact.

Missing static asset files (paths under ``assets/`` or ``pdfjs/``, or ending in a static
asset file extension like ``.js``, ``.css``, ``.wasm``, ``.png``) return 404 instead of
silently serving ``index.html``.
"""

from __future__ import annotations

from pathlib import Path, PurePosixPath

from django.conf import settings
from django.http import Http404, HttpRequest, HttpResponse

_ASSET_EXTENSIONS = frozenset(
    {
        ".js",
        ".mjs",
        ".cjs",
        ".css",
        ".map",
        ".wasm",
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".svg",
        ".ico",
        ".webp",
        ".avif",
        ".woff",
        ".woff2",
        ".ttf",
        ".otf",
        ".eot",
        ".json",
        ".xml",
        ".txt",
        ".pdf",
        ".mp3",
        ".mp4",
        ".webm",
        ".ogg",
        ".wav",
        ".html",
        ".htm",
    }
)

_RESERVED_PREFIXES = ("api/", "mcp/", "static/")
_ASSET_PREFIXES = ("assets/", "pdfjs/")


def spa_index_view(request: HttpRequest, path: str = "") -> HttpResponse:
    """Serve ``WEB_DIST_DIR/index.html`` for client-side routes when desktop SPA serving is enabled."""
    web_dist = getattr(settings, "WEB_DIST_DIR", None)
    if not web_dist:
        raise Http404("Not found")
    index_path = Path(web_dist) / "index.html"
    if not index_path.is_file():
        raise Http404("Not found")

    clean = (path or "").lstrip("/")
    if clean in ("api", "mcp", "static") or clean.startswith(_RESERVED_PREFIXES):
        raise Http404("Not found")
    if clean.startswith(_ASSET_PREFIXES):
        raise Http404("Not found")

    suffix = PurePosixPath(clean).suffix.lower() if clean else ""
    if suffix in _ASSET_EXTENSIONS:
        raise Http404("Not found")

    resp = HttpResponse(index_path.read_bytes(), content_type="text/html; charset=utf-8")
    resp["Cache-Control"] = "no-cache"
    return resp
