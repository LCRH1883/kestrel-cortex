"""Visual evidence pages and write-once pixel selections from the same verified renderer."""

from hashlib import sha256
from io import BytesIO
import json

from PIL import Image
from pathlib import Path
import subprocess
import sys

from django.db import transaction
from django.http import Http404, HttpResponse
from django.views.decorators.cache import never_cache
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.response import Response

from .api import _investigation
from .browser_packet import read_packet
from .documents import scope
from .evidence_api import AnchorSerializer
from .original_models import Acquisition, SourceAnchor


class Selection(serializers.Serializer):
    preview_sha256 = serializers.RegexField(r"^[a-f0-9]{64}$")
    x = serializers.IntegerField(min_value=0, max_value=2047)
    y = serializers.IntegerField(min_value=0, max_value=2047)
    width = serializers.IntegerField(min_value=1, max_value=2048)
    height = serializers.IntegerField(min_value=1, max_value=2048)


def _render(source, number, box=None):
    if source.kind not in (Acquisition.Kind.FILE, Acquisition.Kind.BROWSER):
        raise Http404
    args = [sys.executable, "-m", "caseorg_osint.visual_reading", str(number)]
    if box:
        args.extend(str(box[key]) for key in ("x", "y", "width", "height"))
    with scope.verified_stream(source) as stream:
        if source.kind == Acquisition.Kind.BROWSER:
            screenshot = read_packet(stream, verify_image=False).screenshot
            if not screenshot:
                raise serializers.ValidationError("This capture has no viewport screenshot.")
            source_input = {"input": screenshot}
        else:
            source_input = {"stdin": stream}
        try:
            result = subprocess.run(
                args, **source_input, cwd=Path(__file__).resolve().parent.parent,
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=10, check=True,
            )
            header, png = result.stdout.split(b"\n", 1)
            return json.loads(header), png
        except (ValueError, OSError, subprocess.SubprocessError) as exc:
            raise serializers.ValidationError(
                "Could not render this page or selection. Use an accessible PDF, a still image up to 50 megapixels "
                "or a browser capture with a screenshot."
            ) from exc


def _image(png):
    response = HttpResponse(png, content_type="image/png")
    response["X-Content-Type-Options"] = "nosniff"
    return response


@never_cache
@api_view(["GET", "POST"])
def visual_page(request, investigation_id, source_id, number):
    inv = _investigation(request.user, investigation_id)
    if request.method == "GET":
        source = scope.original(source_id, inv, request.user)
        info, png = _render(source, number)
        response = _image(png)
        response["X-Page-Count"] = info["page_count"]
        response["X-Preview-SHA256"] = info["preview_sha256"]
        return response

    form = Selection(data=request.data)
    form.is_valid(raise_exception=True)
    box = form.validated_data
    with transaction.atomic():
        source = scope.original(source_id, inv, request.user, lock=True)
        anchor, created = pin_region(inv, request.user, source, number, box)
        if anchor is None:
            return Response({"detail": "The visible page changed. Reload before choosing a region."}, status=409)
        return Response(AnchorSerializer(anchor).data, status=201 if created else 200)


def pin_region(inv, user, source, number, box):
    """The caller locks the scoped original and validates the pixel coordinates."""
    info, png = _render(source, number, box)
    if info["preview_sha256"] != box["preview_sha256"]:
        return None, False
    info.update(sha256=sha256(png).hexdigest(), byte_count=len(png))
    criteria = {"acquisition": source, "kind": "region", "page": number, "region": info}
    prior = scope.source_anchors(inv, user).filter(**criteria).order_by("pk").first()
    if prior:
        return scope.verify_anchor(prior, inv, user), False
    return SourceAnchor.objects.create(**criteria, region_png=png), True


@never_cache
@api_view(["GET"])
def region_image(request, investigation_id, source_id, anchor_id):
    inv = _investigation(request.user, investigation_id)
    report = request.query_params.get("report") == "1"
    allowed = scope.source_anchors(inv, request.user, for_report=report)
    if not allowed.filter(acquisition_id=source_id, kind="region", pk=anchor_id).exists():
        raise Http404
    anchor = scope.verify_anchor(anchor_id, inv, request.user, for_report=report)
    return _image(bytes(anchor.region_png))


@never_cache
@api_view(["GET"])
def redacted_page(request, investigation_id, source_id, number):
    """Return only fresh RGB pixels. No alpha, underlying text, metadata or other pages."""
    inv = _investigation(request.user, investigation_id)
    source = scope.original(source_id, inv, request.user, for_report=True)
    rectangles = request.query_params.getlist("box")
    if not 1 <= len(rectangles) <= 40:
        raise serializers.ValidationError("Mark between one and forty redactions.")
    info, png = _render(source, number)
    if info["preview_sha256"] != request.query_params.get("preview"):
        return Response({"detail": "The preview changed. Reload before redacting."}, status=409)
    image = Image.open(BytesIO(png)).convert("RGB")
    image.info.clear()
    for item in rectangles:
        try:
            x, y, width, height = map(int, item.split(","))
            if not (0 <= x < x + width <= image.width and 0 <= y < y + height <= image.height):
                raise ValueError
        except ValueError as exc:
            raise serializers.ValidationError("Keep every redaction inside the page.") from exc
        image.paste((0, 0, 0), (x, y, x + width, y + height))
    output = BytesIO()
    image.save(output, format="PNG")
    response = _image(output.getvalue())
    response["Content-Disposition"] = f'attachment; filename="redacted-page-{number}.png"'
    return response
