"""Transcripts API (mounted under /api/).

- ``GET  proceedings/<code>/transcripts`` lists the transcripts readable in this proceeding.
- ``POST proceedings/<code>/transcripts/upload`` (multipart ``file``, ``request_id``) adds a .txt or PDF transcript
  file to the case's evidence; then it is checked and read like any other item.
- ``GET  proceedings/<code>/transcripts/check?label=EV-0001`` is the layout check: nothing is saved.
- ``POST proceedings/<code>/transcripts`` {label, title?, witness_id?, taken_on?} reads the item's newest version.
- ``GET / PATCH proceedings/<code>/transcripts/<id>`` the transcript with its lines; PATCH {title, witness_id,
  taken_on}.
- ``POST proceedings/<code>/transcripts/<id>/anchor`` {range: "45:12–46:3"} the anchor and cite for those lines.
- ``GET  proceedings/<code>/transcripts/<id>/cites`` events in this case that cite its lines.
- ``GET  proceedings/<code>/transcripts/<id>/exhibits`` exhibits named in the testimony.
- ``GET  proceedings/<code>/transcripts/mentions?person=<party id>`` or ``?thing=<id>`` lines that name that person
  or place or thing of this case by any of its names (the profiles' Testimony tabs).
"""

from __future__ import annotations

import uuid
from pathlib import Path

from django.http import Http404
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.cases.merge_models import kept_id
from caseorg_core.cases.models import Party, Proceeding
from caseorg_core.documents import scope
from caseorg_core.documents.detect import UnsupportedFile
from caseorg_core.documents.intake import ImportMeta, import_file
from caseorg_core.documents.models import Acquisition, DocumentVersion

from . import parser, services
from .models import Transcript


class CreateIn(serializers.Serializer):
    label = serializers.CharField(max_length=30)
    title = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")
    witness_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    taken_on = serializers.DateField(required=False, allow_null=True)


class PatchIn(serializers.Serializer):
    title = serializers.CharField(max_length=300, required=False, allow_blank=True)
    witness_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    taken_on = serializers.DateField(required=False, allow_null=True)


class RangeIn(serializers.Serializer):
    range = serializers.CharField(max_length=40)


def _error(exc: services.TranscriptError) -> Response:
    return Response({"detail": str(exc)}, status=exc.status)


def _latest(proceeding: Proceeding, label: str) -> DocumentVersion:
    item = scope.item_or_404(proceeding, label)
    version = scope.visible_versions(proceeding, item).select_related("blob", "evidence_item").order_by(
        "-number").first()
    if version is None:
        raise Http404("No such version")
    return version


def _witness(value):
    return None if not value else get_object_or_404(Party, pk=value)


@api_view(["GET", "POST"])
@parser_classes([JSONParser])
def transcripts(request: Request, code: str) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    if request.method == "GET":
        rows = services.visible(proceeding).select_related("evidence_item", "version", "witness")
        return Response([services.payload(t) for t in rows])
    form = CreateIn(data=request.data)
    form.is_valid(raise_exception=True)
    d = form.validated_data
    version = _latest(proceeding, d["label"])
    try:
        transcript = services.create(version=version, user=request.user, title=d["title"],
                                     witness=_witness(d.get("witness_id")), taken_on=d.get("taken_on"))
    except services.TranscriptError as exc:
        return _error(exc)
    return Response(services.payload(transcript), status=201)


@api_view(["POST"])
@parser_classes([MultiPartParser, FormParser])
def upload(request: Request, code: str) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    file = request.FILES.get("file")
    if file is None:
        return Response({"detail": "Choose a transcript file."}, status=400)
    suffix = Path(file.name).suffix.lower()
    if suffix not in (".txt", ".pdf"):
        return Response({"detail": "Transcripts are .txt or PDF files."}, status=400)
    text = suffix == ".txt"
    try:
        result = import_file(
            user=request.user, stream=file, filename=file.name, proceeding=proceeding,
            request_id=(request.data.get("request_id") or f"tr-{uuid.uuid4()}")[:64],
            meta=ImportMeta(title=request.data.get("title") or "", method=Acquisition.Method.OTHER),
            kind=DocumentVersion.Kind.OTHER if text else None, media_type="text/plain" if text else None,
        )
    except UnsupportedFile as exc:
        return Response({"detail": str(exc)}, status=400)
    return Response({"label": result.acquisition.evidence_item.label, "version": result.version.number,
                     "kind": result.version.kind}, status=201)


@api_view(["GET"])
def check(request: Request, code: str) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    version = _latest(proceeding, request.query_params.get("label") or "")
    try:
        body = services.check(version)
    except services.TranscriptError as exc:
        return _error(exc)
    body["label"] = version.evidence_item.label
    body["title"] = version.evidence_item.title
    body["already"] = list(Transcript.objects.filter(version=version).values_list("id", flat=True))
    return Response(body)


@api_view(["GET", "PATCH"])
@parser_classes([JSONParser])
def transcript_detail(request: Request, code: str, transcript_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    transcript = services.transcript_or_404(proceeding, transcript_id, request.user)
    if request.method == "PATCH":
        form = PatchIn(data=request.data, partial=True)
        form.is_valid(raise_exception=True)
        d = form.validated_data
        if "title" in d:
            transcript.title = d["title"].strip() or transcript.evidence_item.title
        if "witness_id" in d:
            transcript.witness = _witness(d["witness_id"])
        if "taken_on" in d:
            transcript.taken_on = d["taken_on"]
        transcript.save(update_fields=["title", "witness", "taken_on"])
    return Response(services.payload(transcript, lines=request.method == "GET"))


@api_view(["POST"])
@parser_classes([JSONParser])
def anchor(request: Request, code: str, transcript_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    transcript = services.transcript_or_404(proceeding, transcript_id, request.user)
    form = RangeIn(data=request.data)
    form.is_valid(raise_exception=True)
    span = parser.parse_range(form.validated_data["range"])
    if span is None:
        return Response({"detail": "Write a range as page:line, e.g. 45:12–46:3."}, status=400)
    try:
        made, lines = services.range_anchor(transcript, *span, request.user)
    except services.TranscriptError as exc:
        return _error(exc)
    return Response({"anchor_id": made.id, "cite": services.cite(transcript, *span), "from": list(span[0]),
                     "to": list(span[1]), "wording": "\n".join(ln.text for ln in lines)[:10000]})


@api_view(["GET"])
def cites(request: Request, code: str, transcript_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    transcript = services.transcript_or_404(proceeding, transcript_id, request.user)
    return Response(services.cites(proceeding, transcript))


@api_view(["GET"])
def exhibits(request: Request, code: str, transcript_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    transcript = services.transcript_or_404(proceeding, transcript_id, request.user)
    return Response(services.exhibit_mentions(transcript))


@api_view(["GET"])
def mentions(request: Request, code: str) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    person, thing = request.query_params.get("person") or "", request.query_params.get("thing") or ""
    if person.isascii() and person.isdigit():
        from caseorg_core.cases import case_people

        party = get_object_or_404(Party, pk=kept_id(int(person)))
        if not case_people.is_member(proceeding, party.pk):
            raise Http404("No such person in this case")
        names = [party.name, party.short_name,
                 *case_people.name_identifiers([party.id]).values_list("value", flat=True)]
    elif thing.isascii() and thing.isdigit():
        from caseorg_core.cases import things

        try:
            names = things.thing_or_404(proceeding, int(thing)).names()
        except things.ThingError as exc:
            raise Http404(str(exc)) from exc
    else:
        return Response({"detail": "Ask about a person (?person=<id>) or a place or thing (?thing=<id>)."},
                        status=400)
    return Response(services.mentions(proceeding, names, request.user))
