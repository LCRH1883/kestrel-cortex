"""Export only reviewed raster pages. No original PDF objects or searchable text are copied."""
from io import BytesIO

from django.core import signing
from django.http import HttpResponse
from django.views.decorators.cache import never_cache
from fpdf import FPDF
from PIL import Image
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.response import Response

from .api import _investigation
from .documents import scope
from .original_models import SourcePage, VisualReading
from .visual_api import _render


class Page(serializers.Serializer):
    number = serializers.IntegerField(min_value=1, max_value=100000)
    digest = serializers.RegexField(r"^[a-f0-9]{64}$")
    boxes = serializers.ListField(max_length=40, child=serializers.ListField(
        child=serializers.IntegerField(min_value=0, max_value=2048), min_length=4, max_length=4))


@never_cache
@api_view(["POST"])
def prepare(request, investigation_id, source_id):
    inv = _investigation(request.user, investigation_id)
    source = scope.original(source_id, inv, request.user, for_report=True)
    if not isinstance(request.data, dict):
        raise serializers.ValidationError("Choose pages or enter search text.")
    if "term" in request.data:
        term = serializers.CharField(max_length=160).run_validation(request.data["term"])
        with scope.verified_stream(source):
            numbers = set()
            for model in (SourcePage, VisualReading):
                numbers.update(model.objects.filter(acquisition=source, text__icontains=term)
                               .values_list("number", flat=True))
        return Response({"pages": sorted(numbers)})
    form = Page(data=request.data.get("pages"), many=True, max_length=20, allow_empty=False)
    form.is_valid(raise_exception=True)
    pages = form.validated_data
    if len(set(p["number"] for p in pages)) != len(pages) or not any(p["boxes"] for p in pages):
        raise serializers.ValidationError("Mark at least one redaction and select each page only once.")
    token = signing.dumps([request.user.pk, inv.pk, source.pk, pages], salt="osint.redacted", compress=True)
    if len(token) > 6100:
        raise serializers.ValidationError("Export fewer pages or masks at a time.")
    return Response({"ticket": token})


@never_cache
@api_view(["GET"])
def export(request, investigation_id, source_id):
    inv = _investigation(request.user, investigation_id)
    source = scope.original(source_id, inv, request.user, for_report=True)
    try:
        owner, project, original, pages = signing.loads(request.query_params.get("ticket", ""),
                                                       salt="osint.redacted", max_age=300)
    except signing.BadSignature as exc:
        raise serializers.ValidationError("Prepare the redacted copy again.") from exc
    if (owner, project, original) != (request.user.pk, inv.pk, source.pk):
        raise serializers.ValidationError("The selected evidence changed.")
    pdf = FPDF(unit="pt")
    pdf.set_auto_page_break(False)
    pixels = 0
    for page in sorted(pages, key=lambda p: p["number"]):
        info, png = _render(source, page["number"])
        if info["preview_sha256"] != page["digest"]:
            return Response({"detail": "Preview changed. Review the page again."}, status=409)
        image = Image.open(BytesIO(png)).convert("RGB")
        image.info.clear()
        pixels += image.width * image.height
        if pixels > 40_000_000:
            raise serializers.ValidationError("Export fewer pages at a time.")
        for x, y, w, h in page["boxes"]:
            if not (0 <= x < x + w <= image.width and 0 <= y < y + h <= image.height):
                raise serializers.ValidationError("A redaction is outside the page.")
            image.paste((0, 0, 0), (x, y, x + w, y + h))
        clean = BytesIO()
        image.save(clean, format="PNG")
        width, height = image.width / 2, image.height / 2
        pdf.add_page(format=(width, height))
        pdf.image(clean, x=0, y=0, w=width, h=height)
    scope.original(source_id, inv, request.user, for_report=True)
    response = HttpResponse(bytes(pdf.output()), content_type="application/pdf")
    response["Content-Disposition"] = 'attachment; filename="redacted-pages.pdf"'
    response["X-Content-Type-Options"] = "nosniff"
    return response
