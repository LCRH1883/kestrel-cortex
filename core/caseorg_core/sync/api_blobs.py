"""Sync protocol S2 on the hub: content-addressed file transfer (/api/sync/v1/blobs/…).

- ``POST blobs/missing``          which of these hashes does the hub not have?
- ``GET  blobs/<sha256>``         download (Range-capable), refused when the sync policy forbids the file
- ``POST blobs/uploads``          start a resumable upload (or learn the hub already has the file)
- ``PATCH blobs/uploads/<id>``    append a chunk at ``Upload-Offset``; the last chunk commits to the vault
- ``GET  blobs/uploads/<id>``     where to resume
"""

from __future__ import annotations

import re

from django.db import transaction
from django.http import FileResponse, JsonResponse, StreamingHttpResponse

from caseorg_core.documents import vault
from caseorg_core.documents.models import Blob

from . import blobs
from .auth import BadRequest, error, json_body, sync_endpoint
from .models import SyncBlobUpload

_RANGE = re.compile(r"^bytes=(\d*)-(\d*)$")


def _blob_headers(resp, blob: Blob):
    resp["Accept-Ranges"] = "bytes"
    resp["X-Content-SHA256"] = blob.sha256
    return resp


# --------------------------------------------------------------------------- diff and download


@sync_endpoint("POST")
def missing(request):
    hashes = json_body(request).get("hashes")
    if not isinstance(hashes, list) or len(hashes) > blobs.MAX_BATCH:
        raise BadRequest(f"hashes must be a list of at most {blobs.MAX_BATCH} SHA-256 values")
    if not all(blobs.is_sha256(h) for h in hashes):
        raise BadRequest("Every hash must be 64 lowercase hexadecimal characters")
    wanted = list(dict.fromkeys(hashes))
    present = blobs.present_hashes(wanted)
    return JsonResponse({"missing": [h for h in wanted if h not in present], "present": [h for h in wanted if h in present]})


def _range(header: str, size: int) -> tuple[int, int] | None | bool:
    """(start, end) inclusive for a single ``bytes=`` range; None to serve it all; False if unsatisfiable."""
    m = _RANGE.match(header.strip())
    if not m or m.groups() == ("", ""):
        return None  # absent, malformed or multi-range: send the whole file (RFC 9110 allows ignoring Range)
    first, last = m.groups()
    if first == "":
        length = int(last)
        if length == 0 or size == 0:
            return False
        return max(size - length, 0), size - 1
    start = int(first)
    end = min(int(last), size - 1) if last else size - 1
    if start >= size or end < start:
        return False
    return start, end


def _stream(path, start: int, length: int):
    with open(path, "rb") as f:
        f.seek(start)
        while length > 0:
            chunk = f.read(min(vault.CHUNK, length))
            if not chunk:
                return
            length -= len(chunk)
            yield chunk


@sync_endpoint("GET")
def download(request, sha256: str):
    if not blobs.is_sha256(sha256):
        return error("Not a SHA-256 value", 400)
    requested_path = blobs.safe_relative_path(request.GET.get("path"), sha256)
    candidates = list(Blob.objects.filter(sha256=sha256))
    if not candidates:
        return error("No such file", 404)
    if requested_path:
        exact = [b for b in candidates if b.relative_path == requested_path]
        if exact:
            candidates = exact + [b for b in candidates if b.relative_path != requested_path]

    blob = None
    any_allowed = False
    path = None
    for cand in candidates:
        if not blobs.is_blob_sync_allowed(cand, request.sync_device.user):
            continue
        any_allowed = True
        try:
            cand_path = cand.path
            if cand_path.exists():
                blob = cand
                path = cand_path
                break
        except Exception:  # noqa: BLE001 - an offline evidence drive
            continue

    if not any_allowed:
        return error("This file stays on the server: its case does not allow syncing it.", 403)
    if blob is None or path is None:
        return error("The file is not available on the server right now.", 404)

    size = path.stat().st_size
    span = _range(request.META.get("HTTP_RANGE", ""), size)
    if span is False:
        resp = error("Requested range not satisfiable", 416)
        resp["Content-Range"] = f"bytes */{size}"
        return _blob_headers(resp, blob)
    if span is None:
        resp = FileResponse(open(path, "rb"), content_type=blob.media_type or "application/octet-stream")
        resp["Content-Length"] = str(size)
        return _blob_headers(resp, blob)
    start, end = span
    resp = StreamingHttpResponse(_stream(path, start, end - start + 1), status=206,
                                 content_type=blob.media_type or "application/octet-stream")
    resp["Content-Range"] = f"bytes {start}-{end}/{size}"
    resp["Content-Length"] = str(end - start + 1)
    return _blob_headers(resp, blob)


# --------------------------------------------------------------------------- resumable upload


def _state(upload: SyncBlobUpload) -> dict:
    return {
        "upload_id": str(upload.upload_id),
        "sha256": upload.sha256,
        "offset": upload.received_bytes,
        "expected_size": upload.expected_size,
        "completed": upload.completed_at is not None,
    }


@sync_endpoint("POST")
def start_upload(request):
    data = json_body(request)
    sha256, size = data.get("sha256"), data.get("size")
    media_type = data.get("media_type") or "application/octet-stream"
    if not blobs.is_sha256(sha256):
        raise BadRequest("sha256 must be 64 lowercase hexadecimal characters")
    if isinstance(size, bool) or not isinstance(size, int) or not 0 <= size <= vault.MAX_UPLOAD_BYTES:
        raise BadRequest(f"size must be a whole number from 0 to {vault.MAX_UPLOAD_BYTES}")
    if not isinstance(media_type, str):
        raise BadRequest("media_type must be a string")
    for existing in Blob.objects.filter(sha256=sha256):
        if vault.verify(existing):
            return JsonResponse({"status": "exists", "sha256": sha256, "size": existing.size})
    upload = blobs.start_upload(request.sync_device, sha256, size, media_type)
    if size == 0:
        with transaction.atomic():
            blob = blobs.finish(upload)
        return JsonResponse({"status": "complete", "sha256": blob.sha256, "size": blob.size})
    return JsonResponse({"upload_id": str(upload.upload_id), "offset": 0, "sha256": sha256, "expected_size": size},
                        status=201)


def _offset(request) -> int:
    raw = request.META.get("HTTP_UPLOAD_OFFSET")
    if raw is None or not raw.strip().isdigit():
        raise BadRequest("Upload-Offset header (a whole number) is required")
    return int(raw)


@sync_endpoint("GET", "PATCH")
def upload(request, upload_id):
    with transaction.atomic():
        up = SyncBlobUpload.objects.select_for_update().filter(
            upload_id=upload_id, device=request.sync_device
        ).first()
        if up is None:
            return error("No such upload", 404)
        if request.method == "GET":
            return JsonResponse(_state(up))
        if up.completed_at is not None:
            return JsonResponse({"status": "complete", "sha256": up.sha256, "size": up.expected_size})
        offset = _offset(request)
        if offset != up.received_bytes:
            return error("Upload-Offset does not match the bytes received so far.", 409, offset=up.received_bytes)
        chunk_sha = request.META.get("HTTP_UPLOAD_CHUNK_SHA256")
        if chunk_sha is not None and not blobs.is_sha256(chunk_sha.strip()):
            raise BadRequest("Upload-Chunk-SHA256 must be 64 lowercase hexadecimal characters")
        try:
            blobs.append(up, request, chunk_sha.strip() if chunk_sha else None)
            if up.received_bytes < up.expected_size:
                return JsonResponse({"status": "partial", "upload_id": str(up.upload_id),
                                     "offset": up.received_bytes, "expected_size": up.expected_size})
            blob = blobs.finish(up)
        except blobs.UploadError as exc:
            return error(str(exc), 400)
    return JsonResponse({"status": "complete", "sha256": blob.sha256, "size": blob.size})
