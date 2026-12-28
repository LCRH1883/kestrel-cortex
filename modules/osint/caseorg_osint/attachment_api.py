"""Preserve files attached to an email as originals of their own, linked to the email they came from."""

from io import BytesIO
import json
import mimetypes
from pathlib import Path
import subprocess
from uuid import NAMESPACE_URL, uuid5

from django.http import Http404
from django.views.decorators.cache import never_cache
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.response import Response

from . import acquisitions
from .api import _investigation
from .documents import scope
from .evidence_api import ReceiptSerializer
from .original_models import Acquisition
from .read_original import run_reader

EMAIL_TYPES = {".eml", ".msg"}


class ChosenPart(serializers.Serializer):
    part = serializers.RegexField(r"^\d+(\.\d+)*$", max_length=60)


def _read(source, *wanted):
    extension = Path(source.filename).suffix.lower()
    if source.kind != Acquisition.Kind.FILE or extension not in EMAIL_TYPES:
        raise Http404
    with scope.verified_stream(source) as stream:
        try:
            output = run_reader("attachment_reading", extension, *wanted, timeout=22, stdin=stream)
            header, payload = output.split(b"\n", 1)
            found = json.loads(header)
        except (ValueError, OSError, subprocess.SubprocessError) as exc:
            raise serializers.ValidationError("The attachments in this email could not be read.") from exc
    for number, item in enumerate(found["items"], 1):
        item["filename"] = item["filename"].strip() or _unnamed(number, item)
    return found, payload


def _unnamed(number, item):
    if item["message"]:
        return f"attached message {number}{'.msg' if 'outlook' in item['content_type'] else '.eml'}"
    return f"attachment {number}{mimetypes.guess_extension(item['content_type']) or ''}"


def _origin(source, item, number):
    note = f"Attachment {number} of the email “{source.filename}” (SHA-256 {source.sha256})."
    return note if item["exact"] else f"{note} {item['note'] or 'Rebuilt from the email, not an exact copy'}."


@never_cache
@api_view(["GET", "POST"])
def attachments(request, investigation_id, source_id):
    inv = _investigation(request.user, investigation_id)
    source = scope.original(source_id, inv, request.user)
    if request.method == "GET":
        found, _ = _read(source)
        saved = dict(scope.originals(inv, request.user).filter(attached_to=source).values_list("attachment_part", "pk"))
        return Response({"unreadable": found.get("unreadable", ""), "attachments": [
            {**item, "saved": saved.get(item["part"])} for item in found["items"]]})
    form = ChosenPart(data=request.data)
    form.is_valid(raise_exception=True)
    part = form.validated_data["part"]
    # One attachment is one import, however often it is requested.
    request_id = uuid5(NAMESPACE_URL, f"osint-attachment:{source.pk}:{part}")
    if Acquisition.objects.filter(investigation=inv, request_id=request_id, trashed_at__isnull=False).exists():
        return Response({"detail": "This attachment is in the Trash. Restore it there."}, status=409)
    found, payload = _read(source, part)
    number, item = next(((n, i) for n, i in enumerate(found["items"], 1) if i["part"] == part), (0, None))
    if item is None:
        raise Http404
    if item["size"] is None:
        raise serializers.ValidationError(item["note"] or "This attachment could not be extracted.")
    upload = BytesIO(payload)
    upload.name = item["filename"]
    receipt, new = acquisitions.capture(inv, request.user, upload, {
        "request_id": request_id, "attached_to": source.pk, "attachment_part": part,
        "origin_note": _origin(source, item, number), "captured_at": source.captured_at,
    })
    return Response(ReceiptSerializer(receipt).data, status=201 if new else 200)
