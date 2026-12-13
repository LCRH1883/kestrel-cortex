"""Files inside a chat export (plan C7a). Every route resolves the chat through the proceeding's visible evidence
(``documents.scope``), so a case that can't see the chat gets 404 for its files too; a file id is only looked up
inside that chat.

- ``GET  …/chats/<label>/media`` the files with the messages that sent them, the files no message names, the names
  whose file the export lacks, and the state of the listing.
- ``POST …/chats/<label>/media/index`` list the files (again); for chats read before files were listed.
- ``GET  …/chats/<label>/media/<id>/file`` the file's bytes, streamed from the stored original, with byte ranges so
  sound and video can be moved through. ``?download=1`` asks the browser to save it.
- ``GET  …/chats/<label>/media/<id>/preview`` a small JPEG of a photo (derived, cached, never evidence).
- ``POST …/chats/<label>/media/links/<id>`` {decision: confirmed | rejected} for a numbering suggestion.
- ``POST …/chats/<label>/media/add`` {ids} makes each file an evidence item of its own, linked back to the chat.
"""

from __future__ import annotations

from django.db import transaction
from django.http import FileResponse, Http404, HttpResponse, StreamingHttpResponse
from django.utils.http import content_disposition_header
from rest_framework import serializers
from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import JSONParser
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.documents.files import CHUNK, RANGE_RE
from caseorg_core.documents.vault import UploadTooLarge
from caseorg_core.sync.labels import NoLabelBlock

from . import api
from .models import ChatMediaFile, ChatMediaLink, ChatSource
from .services import media_evidence, media_files, media_index, media_links, media_preview, visible

INLINE_KINDS = {ChatMediaFile.Kind.PHOTO, ChatMediaFile.Kind.AUDIO, ChatMediaFile.Kind.VIDEO}
MAX_ADD = 200


class DecideIn(serializers.Serializer):
    decision = serializers.ChoiceField(choices=[ChatMediaLink.Status.CONFIRMED, ChatMediaLink.Status.REJECTED])


class AddIn(serializers.Serializer):
    ids = serializers.ListField(child=serializers.IntegerField(min_value=1), min_length=1, max_length=MAX_ADD)


def _media(proceeding, source: ChatSource, media_id: int) -> ChatMediaFile:
    media = visible.media(proceeding).select_related("source__version__blob").filter(id=media_id, source=source).first()
    if media is None:
        raise Http404("No such file in this chat")
    return media


@api_view(["GET"])
def chat_media(request: Request, code: str, label: str) -> Response:
    proceeding, source = api._source(code, label, request)
    return Response(media_evidence.listing(proceeding, source, api._run(source, request)))


@api_view(["POST"])
def chat_media_index(request: Request, code: str, label: str) -> Response:
    proceeding, source = api._source(code, label, request)
    run = api._run(source, request)
    with transaction.atomic():
        media_index.queue(source)
    return Response(media_evidence.listing(proceeding, source, run)["index"], status=202)


@api_view(["POST"])
@parser_classes([JSONParser])
def chat_media_link(request: Request, code: str, label: str, link_id: int) -> Response:
    proceeding, source = api._source(code, label, request)
    run = api._run(source, request)
    form = DecideIn(data=request.data)
    form.is_valid(raise_exception=True)
    try:
        link = media_links.decide(proceeding, source, link_id, form.validated_data["decision"], request.user,
                                  run_id=run.pk if run else None)
    except media_links.LinkError as exc:
        return Response({"detail": str(exc)}, status=400)
    return Response({"id": link.id, "status": link.status, "status_label": link.get_status_display()})


@api_view(["POST"])
@parser_classes([JSONParser])
def chat_media_add(request: Request, code: str, label: str) -> Response:
    proceeding, source = api._source(code, label, request)
    run = api._run(source, request)
    form = AddIn(data=request.data)
    form.is_valid(raise_exception=True)
    ids = list(dict.fromkeys(form.validated_data["ids"]))
    files = {m.id: m for m in visible.media(proceeding).select_related("source__version__blob", "added_item")
             .filter(source=source, id__in=ids)}
    if len(files) != len(ids):
        raise Http404("No such file in this chat")
    results = []
    for media_id in ids:
        media = files[media_id]
        try:
            made = media_evidence.add(proceeding=proceeding, source=source, media=media, user=request.user)
            results.append({"id": media.id, "name": media.name, "status": "added" if made else "already_added"})
        except (media_evidence.AddError, UploadTooLarge, NoLabelBlock) as exc:
            results.append({"id": media.id, "name": media.name, "status": "error", "detail": str(exc)})
    return Response({"results": results, **media_evidence.listing(proceeding, source, run)})


def _harden(resp: HttpResponse, name: str, inline: bool) -> HttpResponse:
    resp["Cache-Control"] = "private, no-store"
    resp["X-Content-Type-Options"] = "nosniff"
    resp["Content-Security-Policy"] = "default-src 'none'; sandbox"
    resp["Content-Disposition"] = content_disposition_header(not inline, name[:150])
    return resp


def _iter(stream, start: int, length: int):
    try:
        if start:
            stream.seek(start)
        remaining = length
        while remaining > 0:
            chunk = stream.read(min(CHUNK, remaining))
            if not chunk:
                break
            remaining -= len(chunk)
            yield chunk
    finally:
        stream.close()


@api_view(["GET"])
def chat_media_file(request: Request, code: str, label: str, media_id: int) -> HttpResponse:
    proceeding, source = api._source(code, label, request)
    media = _media(proceeding, source, media_id)
    size = media.size
    # Only photos, sound and video are shown in the page; anything else is always saved, never opened in place.
    inline = media.kind in INLINE_KINDS and request.query_params.get("download") != "1"
    content_type = media.media_type if media.kind in INLINE_KINDS else "application/octet-stream"
    header = request.headers.get("Range", "")
    match = RANGE_RE.match(header.strip()) if header else None
    start, end, status = 0, size - 1, 200
    if match and (match.group(1) or match.group(2)):
        first, last = match.group(1), match.group(2)
        if first:
            start = int(first)
            end = min(int(last), size - 1) if last else size - 1
        else:  # suffix range: last N bytes
            start = max(0, size - int(last))
        if start >= size or start > end:
            resp = HttpResponse(status=416)
            resp["Content-Range"] = f"bytes */{size}"
            return resp
        status = 206
    try:
        stream = media_files.open_media(media)
    except media_files.MediaError as exc:
        raise Http404(str(exc)) from exc
    length = end - start + 1
    resp = StreamingHttpResponse(_iter(stream, start, length), status=status, content_type=content_type)
    if status == 206:
        resp["Content-Range"] = f"bytes {start}-{end}/{size}"
    resp["Content-Length"] = str(length)
    resp["Accept-Ranges"] = "bytes"
    return _harden(resp, media.name, inline)


@api_view(["GET"])
def chat_media_preview(request: Request, code: str, label: str, media_id: int) -> HttpResponse:
    proceeding, source = api._source(code, label, request)
    media = _media(proceeding, source, media_id)
    try:
        path = media_preview.preview(media)
    except media_preview.PreviewError as exc:
        return Response({"detail": str(exc)}, status=404)
    resp = FileResponse(open(path, "rb"), content_type="image/jpeg")
    return _harden(resp, f"preview-{media.id}.jpg", True)
