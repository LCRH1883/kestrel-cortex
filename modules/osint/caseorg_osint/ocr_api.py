"""Explicit local OCR of a verified, bounded page raster. Never use OCR for a verbatim quote."""

import io
import os
import subprocess

from django.db import transaction
from django.views.decorators.cache import never_cache
from PIL import Image
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.response import Response

from caseorg_core.extraction import page_ocr

from .api import _investigation
from .documents import scope
from .local_search import notify_readings
from .original_models import VisualReading
from .visual_api import _render


def recognize(png):
    try:
        if os.getenv("CASEORG_PAGE_OCR"):
            with Image.open(io.BytesIO(png), formats=["PNG"]) as image:
                reading = page_ocr.recognize(image)
            lines = reading["lines"]
            if lines:
                lines[0]["reader"] = {"engine": reading["engine"], "fingerprint": reading["fingerprint"],
                                      "worker": os.environ["CASEORG_PAGE_OCR_SHA256"]}
            return lines
        result = subprocess.run(
            ["tesseract", "stdin", "stdout", "-l", "eng+kor", "tsv"], input=png,
            env={**os.environ, "OMP_THREAD_LIMIT": "1"}, timeout=12,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True,
        )
        groups = {}
        for row in result.stdout.decode().splitlines():
            parts = row.split("\t", 11)
            if len(parts) != 12 or parts[0] != "5" or not parts[-1].strip():
                continue
            key = tuple(parts[1:5])
            x, y, w, h = map(int, parts[6:10])
            groups.setdefault(key, []).append((parts[-1], x, y, x + w, y + h))
        lines = []
        for words in groups.values():
            x, y = min(w[1] for w in words), min(w[2] for w in words)
            lines.append({"text": " ".join(w[0] for w in words), "x": x, "y": y,
                          "width": max(w[3] for w in words) - x, "height": max(w[4] for w in words) - y})
        return lines
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        raise serializers.ValidationError({"page": "Local recognition failed. Try a clearer or smaller page."}) from exc


def usable(lines):
    return bool(lines) and len(lines) <= 2000 and sum(len(line["text"]) + 1 for line in lines) <= 80001


def save_reading(inv, user, source, number, info, lines):
    """Caller holds the locks on the investigation and the original."""
    with scope.verified_stream(source):
        row, created = VisualReading.objects.get_or_create(
            acquisition=source, number=number,
            defaults={"lines": lines, "text": "\n".join(line["text"] for line in lines),
                      "preview_sha256": info["preview_sha256"]},
        )
        if created:
            notify_readings(inv, user, source, [(row.text, {"visual_page": row.number})])
    return row, created


@never_cache
@api_view(["GET", "POST"])
def page_text(request, investigation_id, source_id, number):
    inv = _investigation(request.user, investigation_id)
    source = scope.original(source_id, inv, request.user)
    saved = VisualReading.objects.filter(acquisition=source, number=number)
    row = saved.first()
    if request.method == "POST" and "inspect" in request.data:
        if row is None or not os.getenv("CASEORG_PAGE_OCR"):
            raise serializers.ValidationError("Read this page first with the local reader enabled.")
        return _inspect(request, inv, source, number, row)
    if row or request.method == "GET":
        with scope.verified_stream(source):
            return Response(_reading(row) if row else {"lines": None})
    info, png = _render(source, number)
    if info["preview_sha256"] != request.data.get("preview_sha256"):
        return Response({"detail": "Reload the page before recognizing text."}, status=409)
    lines = recognize(png)
    if not usable(lines):
        raise serializers.ValidationError({"page": "No usable text found on this page. You can still cite a region."})
    with transaction.atomic():
        inv = _investigation(request.user, investigation_id, lock=True)
        source = scope.original(source_id, inv, request.user, lock=True)
        row, created = save_reading(inv, request.user, source, number, info, lines)
    return Response(_reading(row), status=201 if created else 200)


def _reading(row):
    return {"lines": row.lines, "preview_sha256": row.preview_sha256, "inspect": bool(os.getenv("CASEORG_PAGE_OCR"))}


def _inspect(request, inv, source, number, row):
    """A private second look. Never replace the saved search reading or create a citation."""
    info, png = _render(source, number)
    if row.preview_sha256 != info["preview_sha256"] or request.data.get("preview_sha256") != row.preview_sha256:
        return Response({"detail": "Reload the page before recognizing text."}, status=409)
    try:
        with Image.open(io.BytesIO(png), formats=["PNG"]) as image:
            crop = target = None
            if request.data["inspect"] != "fields":
                index = serializers.IntegerField(min_value=0, max_value=len(row.lines)-1).run_validation(request.data["inspect"])
                boxes = [(line["x"], line["y"], line["x"] + line["width"], line["y"] + line["height"])
                         for line in row.lines]
                target = boxes.pop(index)
                crop = page_ocr.line_crop(image.size, target, boxes, padding=6)
            output = page_ocr.recognize(image, region=crop, line_box=target, fields=crop is None, clean=bool(crop))
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise serializers.ValidationError("The local reader could not check this area.") from exc
    inv = _investigation(request.user, inv.pk)
    current = scope.original(source.pk, inv, request.user)
    with scope.verified_stream(current):
        return Response({"words": output["words"], "fields": output.get("fields", []), "tables": output.get("tables", [])})
