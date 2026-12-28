"""Testimony API (mounted under /api/): excerpts for court on one transcript.

- ``GET proceedings/<code>/testimony/counts`` {"<tid>": {"ours": 5, "theirs": 1}}; a transcript without excerpts, or one
  the user may not read, has no entry.
- ``GET proceedings/<code>/testimony/<tid>/links`` passages of this reading linked to claims, as page:line.
- ``GET / POST proceedings/<code>/testimony/<tid>/excerpts`` {range: "45:12–46:3", side?, note?, issues?: [A2]}.
- ``PATCH / DELETE proceedings/<code>/testimony/excerpts/<id>``; PATCH of an imported excerpt is refused (409).
- ``GET  proceedings/<code>/testimony/<tid>/excerpts.csv`` and ``POST .../excerpts/import`` (multipart file, side).
- ``GET  proceedings/<code>/testimony/<tid>/marked.pdf`` (``?only=marked`` for pages with excerpts only).
- ``GET  proceedings/<code>/testimony/<tid>/exhibits`` exhibits named in testimony, matched to court exhibits.
Every other route resolves the transcript through transcripts.services.transcript_or_404 (scope and policy).
"""

from __future__ import annotations

from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding
from caseorg_core.transcripts import parser
from caseorg_core.transcripts import services as transcripts

from . import pdf, services
from .models import Excerpt

MAX_CSV_BYTES = 2 * 1024 * 1024


class ExcerptIn(serializers.Serializer):
    range = serializers.CharField(max_length=40)
    side = serializers.ChoiceField(Excerpt.Side.choices, required=False, default=Excerpt.Side.OURS)
    note = serializers.CharField(max_length=10000, required=False, allow_blank=True, default="")
    issues = serializers.ListField(child=serializers.CharField(max_length=300), required=False, default=list)


class ExcerptPatch(serializers.Serializer):
    range = serializers.CharField(max_length=40, required=False)
    side = serializers.ChoiceField(Excerpt.Side.choices, required=False)
    note = serializers.CharField(max_length=10000, required=False, allow_blank=True)
    issues = serializers.ListField(child=serializers.CharField(max_length=300), required=False)


def _err(exc) -> Response:
    return Response({"detail": str(exc)}, status=exc.status)


def _transcript(request: Request, code: str, transcript_id: int):
    proceeding = get_object_or_404(Proceeding, code=code)
    return proceeding, transcripts.transcript_or_404(proceeding, transcript_id, request.user)


@api_view(["GET"])
def counts(request: Request, code: str) -> Response:
    return Response(services.counts(get_object_or_404(Proceeding, code=code), request.user))


@api_view(["GET"])
def links(request: Request, code: str, transcript_id: int) -> Response:
    return Response(services.links(*_transcript(request, code, transcript_id)))


@api_view(["GET", "POST"])
@parser_classes([JSONParser])
def excerpts(request: Request, code: str, transcript_id: int) -> Response:
    proceeding, transcript = _transcript(request, code, transcript_id)
    if request.method == "GET":
        return Response([services.payload(e) for e in services.listing(proceeding, transcript)])
    form = ExcerptIn(data=request.data)
    form.is_valid(raise_exception=True)
    d = form.validated_data
    span = parser.parse_range(d["range"])
    if span is None:
        return Response({"detail": "Write a range as page:line, e.g. 45:12–46:3."}, status=400)
    try:
        excerpt = services.create(proceeding=proceeding, transcript=transcript, a=span[0], b=span[1],
                                  user=request.user, side=d["side"], note=d["note"], issues=d["issues"])
    except services.ExcerptError as exc:
        return _err(exc)
    return Response(services.payload(excerpt), status=201)


@api_view(["PATCH", "DELETE"])
@parser_classes([JSONParser])
def excerpt_detail(request: Request, code: str, excerpt_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    excerpt = get_object_or_404(Excerpt, pk=excerpt_id, proceeding=proceeding)
    transcripts.transcript_or_404(proceeding, excerpt.transcript_id, request.user)
    if request.method == "DELETE":
        excerpt.delete()
        return Response(status=204)
    form = ExcerptPatch(data=request.data, partial=True)
    form.is_valid(raise_exception=True)
    try:
        services.update(excerpt, data=dict(form.validated_data))
    except services.ExcerptError as exc:
        return _err(exc)
    return Response(services.payload(excerpt))


@api_view(["GET"])
def excerpts_csv(request: Request, code: str, transcript_id: int) -> HttpResponse:
    proceeding, transcript = _transcript(request, code, transcript_id)
    response = HttpResponse(services.export_csv(proceeding, transcript), content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="{transcript.label} excerpts.csv"'
    return response


@api_view(["POST"])
@parser_classes([MultiPartParser, FormParser])
def excerpts_import(request: Request, code: str, transcript_id: int) -> Response:
    proceeding, transcript = _transcript(request, code, transcript_id)
    file = request.FILES.get("file")
    if file is None:
        return Response({"detail": "Choose a CSV file."}, status=400)
    if file.size > MAX_CSV_BYTES:
        return Response({"detail": "The CSV is larger than 2 MB."}, status=400)
    side = request.data.get("side") or Excerpt.Side.THEIRS
    if side not in Excerpt.Side.values:
        return Response({"detail": "Side must be ours or theirs."}, status=400)
    try:
        result = services.import_csv(proceeding=proceeding, transcript=transcript, data=file.read(),
                                     user=request.user, side=side)
    except services.ExcerptError as exc:
        return _err(exc)
    return Response(result, status=201 if result["imported"] else 200)


@api_view(["GET"])
def marked_pdf(request: Request, code: str, transcript_id: int) -> HttpResponse:
    proceeding, transcript = _transcript(request, code, transcript_id)
    rows = list(services.listing(proceeding, transcript))
    data = pdf.build(transcript, rows, only_marked=request.query_params.get("only") == "marked")
    response = HttpResponse(data, content_type="application/pdf")
    response["Content-Disposition"] = f'attachment; filename="{transcript.label} marked.pdf"'
    return response


@api_view(["GET"])
def exhibits(request: Request, code: str, transcript_id: int) -> Response:
    proceeding, transcript = _transcript(request, code, transcript_id)
    return Response(services.exhibits(proceeding, transcript))
