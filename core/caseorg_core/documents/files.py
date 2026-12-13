"""Stream vault files with single-range support (PDF.js fetches byte ranges)."""

import re

from django.http import FileResponse, HttpResponse, JsonResponse, StreamingHttpResponse
from django.utils.http import content_disposition_header

from . import volumes
from .models import Blob

RANGE_RE = re.compile(r"^bytes=(\d*)-(\d*)$")
CHUNK = 256 * 1024


def _iter_range(path, start: int, length: int):
    with open(path, "rb") as f:
        f.seek(start)
        remaining = length
        while remaining > 0:
            chunk = f.read(min(CHUNK, remaining))
            if not chunk:
                break
            remaining -= len(chunk)
            yield chunk


def blob_response(request, blob: Blob, download_name: str, inline: bool = True) -> HttpResponse:
    try:
        path = blob.path  # the one resolver: main vault, or the blob's drive where it is mounted now
    except volumes.VolumeOffline as exc:
        return JsonResponse(volumes.offline_payload(exc), status=exc.status_code)
    size = blob.size
    header = request.headers.get("Range", "")
    match = RANGE_RE.match(header.strip()) if header else None

    if match and (match.group(1) or match.group(2)):
        first, last = match.group(1), match.group(2)
        if first:
            start = int(first)
            end = min(int(last), size - 1) if last else size - 1
        else:  # suffix range: last N bytes
            start = max(0, size - int(last))
            end = size - 1
        if start >= size or start > end:
            resp = HttpResponse(status=416)
            resp["Content-Range"] = f"bytes */{size}"
            return resp
        length = end - start + 1
        resp = StreamingHttpResponse(_iter_range(path, start, length), status=206,
                                     content_type=blob.media_type)
        resp["Content-Range"] = f"bytes {start}-{end}/{size}"
        resp["Content-Length"] = str(length)
    else:
        resp = FileResponse(open(path, "rb"), content_type=blob.media_type)
        resp["Content-Length"] = str(size)

    resp["Accept-Ranges"] = "bytes"
    resp["Cache-Control"] = "private, no-store"
    resp["X-Content-Type-Options"] = "nosniff"
    # Browsers refuse to show PDFs in a sandboxed document; everything else is sandboxed.
    is_pdf = blob.media_type == "application/pdf"
    resp["Content-Security-Policy"] = "default-src 'none'" + ("" if is_pdf else "; sandbox")
    # RFC 6266 encoding handles Korean and other non-ASCII names.
    resp["Content-Disposition"] = content_disposition_header(not inline, download_name[:150])
    return resp
