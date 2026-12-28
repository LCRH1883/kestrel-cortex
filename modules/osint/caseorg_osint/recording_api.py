"""Play a preserved recording. The browser asks for byte ranges, so it can jump without loading the whole file."""

import re

from django.http import Http404, HttpResponse, StreamingHttpResponse
from django.views.decorators.cache import never_cache
from rest_framework.decorators import api_view

from caseorg_core.workspaces.vault import CHUNK

from .api import _investigation
from .documents import scope
from .original_models import Acquisition
from .recordings import media_type

RANGE = re.compile(r"bytes=(?!-$)(\d{0,18})-(\d{0,18})")


class Span:
    """Part of an open file. The response closes it, also when the browser leaves before the first chunk."""

    def __init__(self, stream, start, length):
        self.stream, self.length = stream, length
        self.close = stream.close
        stream.seek(start)

    def __iter__(self):
        while self.length > 0 and (chunk := self.stream.read(min(CHUNK, self.length))):
            self.length -= len(chunk)
            yield chunk


def _asked(match, size):
    """The first and last byte to send, or None when nothing in the file matches."""
    if match is None:
        return 0, size - 1
    first, last = match.groups()
    if not first:
        return (max(0, size - int(last)), size - 1) if int(last) else None
    start, end = int(first), min(int(last), size - 1) if last else size - 1
    return (start, end) if start <= end else None


@never_cache
@api_view(["GET"])
def recording(request, investigation_id, source_id):
    source = scope.original(source_id, _investigation(request.user, investigation_id), request.user)
    content_type = media_type(source.filename)
    if source.kind != Acquisition.Kind.FILE or content_type is None:
        raise Http404
    # Several ranges at once, or anything unreadable, gets the whole file as the standard allows.
    match = RANGE.fullmatch(request.headers.get("Range", "").strip())
    span = _asked(match, source.size) if source.size else None
    if span is None:
        response = HttpResponse(status=416)
        response["Content-Range"] = f"bytes */{source.size}"
        return response
    start, end = span
    part = Span(scope.verified_stream(source, recent=True), start, end - start + 1)
    response = StreamingHttpResponse(part, status=206 if match else 200, content_type=content_type)
    if match:
        response["Content-Range"] = f"bytes {start}-{end}/{source.size}"
    response["Content-Length"] = end - start + 1
    response["Accept-Ranges"] = "bytes"
    response["Content-Security-Policy"] = "default-src 'none'; sandbox"
    response["X-Content-Type-Options"] = "nosniff"
    return response
