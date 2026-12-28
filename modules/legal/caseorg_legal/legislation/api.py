"""Legislation API. The text is shared; notes and uses are computed for the proceeding in the URL."""

from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import MultiPartParser
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_legal.arguments.models import Argument
from caseorg_core.cases.models import ClaimIssue, Proceeding

from . import fetch, importer, provincial, services
from .models import Instrument, Section, SectionUse


class ImportIn(serializers.Serializer):
    include_regulations = serializers.BooleanField(required=False, default=False)


class NoteIn(serializers.Serializer):
    body = serializers.CharField(max_length=20000)


class UseIn(serializers.Serializer):
    claim = serializers.CharField(max_length=20, required=False, allow_blank=True)
    argument_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    element_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    role = serializers.ChoiceField(SectionUse.Role.choices, required=False)
    proposition = serializers.CharField(max_length=5000)
    note = serializers.CharField(max_length=5000, required=False, allow_blank=True)


def _error(exc: services.LegislationError) -> Response:
    if isinstance(exc, provincial.ProvincialError):
        return Response(exc.payload(), status=exc.status)
    return Response({"detail": str(exc)}, status=exc.status)


class ProvinceIn(serializers.Serializer):
    jurisdiction = serializers.CharField(max_length=4)


class ProvincialImportIn(ProvinceIn):
    ref = serializers.CharField(max_length=80, required=False, allow_blank=True)
    citation = serializers.CharField(max_length=200, required=False, allow_blank=True)
    prefer = serializers.ChoiceField(["official", "a2aj"], required=False)
    kind = serializers.ChoiceField(Instrument.Kind.choices, required=False)


class UploadIn(ProvinceIn):
    preview_key = serializers.CharField(min_length=64, max_length=64, required=False)
    kind = serializers.ChoiceField(Instrument.Kind.choices)
    title = serializers.CharField(max_length=500)
    citation = serializers.CharField(max_length=200, required=False, allow_blank=True)
    official_url = serializers.CharField(max_length=300, required=False, allow_blank=True)
    file = serializers.FileField(max_length=255, allow_empty_file=False)


# ------------------------------------------------------------------ library (shared, offline)


@api_view(["GET"])
def status_view(request: Request) -> Response:
    return Response(services.status_payload())


@api_view(["POST"])
def import_view(request: Request) -> Response:
    """Queue a download of the public XML from GitHub (the only network use). 409 while one is running."""
    form = ImportIn(data=request.data)
    form.is_valid(raise_exception=True)
    try:
        importer.queue_import(user=request.user, include_regulations=form.validated_data["include_regulations"])
    except importer.ImportBusy:
        return Response({"detail": "An import is already running.", **services.status_payload()}, status=409)
    return Response(services.status_payload(), status=202)


@api_view(["POST"])
def check_update(request: Request) -> Response:
    try:
        return Response(services.check_update(user=request.user))
    except fetch.FetchError as exc:
        return Response({"detail": str(exc)}, status=502)


@api_view(["GET"])
def instruments(request: Request) -> Response:
    p = request.query_params
    return Response(services.list_instruments(q=p.get("q", ""), kind=p.get("kind", ""), page=p.get("page", 1),
                                              jurisdiction=p.get("jurisdiction", "")))


@api_view(["GET"])
def instrument_detail(request: Request, instrument_id: int) -> Response:
    return Response(services.instrument_detail(get_object_or_404(Instrument, id=instrument_id)))


@api_view(["GET"])
def section_detail(request: Request, section_id: int) -> Response:
    section = get_object_or_404(Section.objects.select_related("instrument"), id=section_id)
    return Response(services.section_detail(section))


# ------------------------------------------------------------------ per proceeding


@api_view(["GET"])
def search(request: Request, code: str) -> Response:
    get_object_or_404(Proceeding, code=code)
    p = request.query_params
    return Response(services.search_sections(p.get("q", ""), kind=p.get("kind", ""), instrument=p.get("instrument"),
                                             page=p.get("page", 1), jurisdiction=p.get("jurisdiction", "")))


@api_view(["GET"])
def section_context(request: Request, code: str, section_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    section = get_object_or_404(Section, id=section_id)
    return Response(services.section_context(proceeding, section))


@api_view(["POST"])
def section_notes(request: Request, code: str, section_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    section = get_object_or_404(Section, id=section_id)
    form = NoteIn(data=request.data)
    form.is_valid(raise_exception=True)
    services.create_note(proceeding=proceeding, section=section, user=request.user, body=form.validated_data["body"])
    return Response(services.section_context(proceeding, section), status=201)


@api_view(["PATCH", "DELETE"])
def note_detail(request: Request, code: str, note_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    try:
        note = services.note_in_scope(proceeding, note_id)
    except services.LegislationError as exc:
        return _error(exc)
    section = note.section
    if request.method == "DELETE":
        note.delete()
    else:
        form = NoteIn(data=request.data)
        form.is_valid(raise_exception=True)
        note.body = form.validated_data["body"].strip()
        note.save(update_fields=["body", "updated_at"])
    return Response(services.section_context(proceeding, section))


@api_view(["POST"])
def section_uses(request: Request, code: str, section_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    section = get_object_or_404(Section, id=section_id)
    form = UseIn(data=request.data)
    form.is_valid(raise_exception=True)
    data = form.validated_data
    claim = argument = element = None
    if data.get("claim"):
        claim = get_object_or_404(ClaimIssue, proceeding=proceeding, local_id=data["claim"])
    if data.get("argument_id"):
        argument = get_object_or_404(Argument, id=data["argument_id"], proceeding=proceeding)
    if data.get("element_id"):
        from caseorg_legal.analysis.models import LegalElement

        element = get_object_or_404(
            LegalElement.objects.select_related("claim"), id=data["element_id"], claim__proceeding=proceeding
        )
    try:
        use = services.attach_section(
            proceeding=proceeding, section=section, user=request.user, proposition=data["proposition"], claim=claim,
            argument=argument, element=element, role=data.get("role") or SectionUse.Role.SUPPORTING,
            note=data.get("note") or "",
        )
    except services.LegislationError as exc:
        return _error(exc)
    return Response(services.use_payload(use), status=201)


@api_view(["DELETE"])
def use_detail(request: Request, code: str, use_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    get_object_or_404(SectionUse, id=use_id, proceeding=proceeding).delete()
    return Response(status=204)


# ------------------------------------------------------------------ provincial laws (network only on these clicks)


@api_view(["GET"])
def province_catalogue(request: Request) -> Response:
    p = request.query_params
    try:
        return Response(provincial.catalogue(jurisdiction=p.get("jurisdiction", ""), q=p.get("q", ""),
                                             kind=p.get("kind", ""), page=p.get("page", 1), user=request.user))
    except services.LegislationError as exc:
        return _error(exc)


@api_view(["POST"])
def province_catalogue_refresh(request: Request) -> Response:
    form = ProvinceIn(data=request.data)
    form.is_valid(raise_exception=True)
    try:
        return Response(provincial.refresh_catalogue(jurisdiction=form.validated_data["jurisdiction"],
                                                     user=request.user))
    except services.LegislationError as exc:
        return _error(exc)


@api_view(["POST"])
def province_import(request: Request) -> Response:
    form = ProvincialImportIn(data=request.data)
    form.is_valid(raise_exception=True)
    d = form.validated_data
    try:
        out = provincial.import_law(jurisdiction=d["jurisdiction"], ref=d.get("ref") or "",
                                    citation=d.get("citation") or "", prefer=d.get("prefer") or "official",
                                    kind=d.get("kind") or "", user=request.user)
    except services.LegislationError as exc:
        return _error(exc)
    return Response(out, status=201)


@api_view(["POST"])
def instrument_refresh(request: Request, instrument_id: int) -> Response:
    inst = get_object_or_404(Instrument, id=instrument_id)
    try:
        return Response(provincial.refresh_instrument(inst, user=request.user))
    except services.LegislationError as exc:
        return _error(exc)


@api_view(["POST"])
@parser_classes([MultiPartParser])
def province_upload(request: Request, preview: bool = False) -> Response:
    form = UploadIn(data=request.data)
    form.is_valid(raise_exception=True)
    d = form.validated_data
    upload = d["file"]
    if upload.size > provincial.MAX_UPLOAD_BYTES:
        return Response({"detail": "The file is larger than 20 MB.", "code": "bad_file"}, status=400)
    data = upload.read(provincial.MAX_UPLOAD_BYTES + 1)
    try:
        out, created = provincial.upload_law(
            jurisdiction=d["jurisdiction"], kind=d["kind"], title=d["title"], citation=d.get("citation") or "",
            official_url=d.get("official_url") or "", filename=upload.name or "", data=data, user=request.user,
            preview=preview, preview_key=d.get("preview_key"),
        )
    except services.LegislationError as exc:
        return _error(exc)
    return Response(out, status=201 if created else 200)
