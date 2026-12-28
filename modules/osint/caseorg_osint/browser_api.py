"""Review and preserve a browser's portable capture as one scoped acquisition."""

from io import BytesIO
from zipfile import ZIP_DEFLATED, ZipFile

from django.conf import settings
from django.http import FileResponse, Http404, HttpResponse
from django.utils.http import content_disposition_header
from django.views.decorators.cache import never_cache
from rest_framework import serializers
from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response

from . import acquisitions
from .api import _investigation
from .browser_packet import read_packet
from .browser_replay import replay_html
from .documents import scope
from .evidence_api import ReceiptSerializer
from .original_models import Acquisition
from .upload_limits import single_upload


class ImportFields(serializers.Serializer):
    request_id = serializers.UUIDField()
    preview_sha256 = serializers.RegexField(r"\A[a-f0-9]{64}\Z")
    title = serializers.CharField(required=False, allow_blank=True, max_length=240)
    publisher = serializers.CharField(required=False, allow_blank=True, max_length=240)
    previous = serializers.IntegerField(required=False, min_value=1)


@api_view(["GET"])
def helper_zip(request):
    buffer = BytesIO()
    with ZipFile(buffer, "w", ZIP_DEFLATED) as archive:
        for name in ("manifest.json", "popup.html", "popup.css", "popup.js", "handoff.js"):
            archive.write(settings.OSINT_BROWSER_HELPER_DIR / name, arcname=name)
    buffer.seek(0)
    return FileResponse(buffer, as_attachment=True, filename="kestrel-osint-browser-helper.zip",
                        content_type="application/zip")


@never_cache
@api_view(["POST"])
@parser_classes([MultiPartParser])
def browser_import(request, investigation_id, preview=False):
    investigation = _investigation(request.user, investigation_id)
    upload = single_upload(request, "Choose one .osintcapture file.")
    packet = read_packet(upload)
    reading = packet.reading()
    if preview:
        return Response(packet.summary(reading))
    form = ImportFields(data=request.data)
    form.is_valid(raise_exception=True)
    fields = dict(form.validated_data)
    if fields.pop("preview_sha256") != packet.digest:
        return Response({"detail": "The capture changed. Preview the selected file again."}, status=409)
    fields.update(kind=Acquisition.Kind.BROWSER, url=packet.url, captured_at=packet.captured_at,
                  title=fields.get("title") or packet.title[:240], limitations="\n".join(packet.limitations))
    upload.seek(0)
    receipt, new = acquisitions.capture(investigation, request.user, upload, fields, reading=reading)
    return Response(ReceiptSerializer(receipt).data, status=201 if new else 200)


@never_cache
@api_view(["GET"])
def browser_artifact(request, investigation_id, source_id, artifact=None):
    investigation = _investigation(request.user, investigation_id)
    source = scope.original(source_id, investigation, request.user)
    if source.kind != Acquisition.Kind.BROWSER:
        raise Http404
    with scope.verified_stream(source) as stream:
        # The PNG was decoded before preservation. The vault has just verified those exact packet bytes.
        packet = read_packet(stream, verify_image=False)
    if artifact is None:
        base = f"/api/investigations/{investigation_id}/originals/{source.pk}/browser-capture"
        return Response({**packet.summary(packet.reading()), "html_url": base + "/html", "replay_url": base + "/replay",
                         "screenshot_url": base + "/screenshot" if packet.screenshot else None})
    if artifact == "replay":
        response = HttpResponse(replay_html(packet), content_type="text/html; charset=utf-8")
    elif artifact == "html":
        response = HttpResponse(packet.html.encode("utf-8"), content_type="text/plain; charset=utf-8")
        response["Content-Disposition"] = content_disposition_header(True, "captured-page.html.txt")
    elif artifact == "screenshot" and packet.screenshot:
        response = HttpResponse(packet.screenshot, content_type="image/png")
        response["Content-Disposition"] = content_disposition_header(request.GET.get("download") == "1", "viewport.png")
    else:
        raise Http404
    response["Content-Security-Policy"] = "default-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'self'; sandbox"
    return response
