"""Authorities API. Authorities are shared; every response is computed for the proceeding in the URL."""

from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_legal.arguments.models import Argument
from caseorg_legal.arguments.sources import SourceScope
from caseorg_core.cases.models import ClaimIssue, Proceeding

from . import services
from .models import Authority, AuthorityPinpoint, PinpointUse


class AuthorityIn(serializers.Serializer):
    style_of_cause = serializers.CharField(max_length=300)
    neutral_citation = serializers.CharField(max_length=80, required=False, allow_blank=True)
    reporter_citation = serializers.CharField(max_length=200, required=False, allow_blank=True)
    court = serializers.CharField(max_length=160, required=False, allow_blank=True)
    year = serializers.IntegerField(min_value=1600, max_value=2200, required=False, allow_null=True)
    jurisdiction = serializers.CharField(max_length=80, required=False, allow_blank=True)
    url = serializers.CharField(max_length=500, required=False, allow_blank=True)
    evidence_label = serializers.CharField(max_length=30, required=False, allow_blank=True, allow_null=True)
    notes = serializers.CharField(max_length=10000, required=False, allow_blank=True)
    source = serializers.ChoiceField(Authority.Source.choices, required=False)
    canlii_db = serializers.RegexField(r"^[A-Za-z0-9]*$", max_length=40, required=False, allow_blank=True)
    canlii_case_id = serializers.RegexField(r"^[A-Za-z0-9\-]*$", max_length=60, required=False, allow_blank=True)
    decision_date = serializers.DateField(required=False, allow_null=True)
    docket_number = serializers.CharField(max_length=120, required=False, allow_blank=True)
    language = serializers.ChoiceField([("en", "English"), ("fr", "French"), ("", "Not set")], required=False,
                                       allow_blank=True)

    def validate_url(self, value: str) -> str:
        try:
            return services.validate_authority_url(value)
        except services.AuthorityError as exc:
            raise serializers.ValidationError(str(exc)) from exc

    def validate(self, data):
        for k in ("style_of_cause", "neutral_citation", "reporter_citation", "court", "jurisdiction", "url",
                  "docket_number", "canlii_db", "canlii_case_id"):
            if k in data and isinstance(data[k], str):
                data[k] = data[k].strip()
        for k in ("canlii_db", "canlii_case_id"):
            if k in data:
                data[k] = data[k].lower()
        return data


class ParseReferenceIn(serializers.Serializer):
    text = serializers.CharField(max_length=2000)


class CapturePreviewIn(serializers.Serializer):
    url = serializers.CharField(max_length=2000, required=False, allow_blank=True, default="")
    title = serializers.CharField(max_length=300, required=False, allow_blank=True, default="")
    selection = serializers.CharField(max_length=4000, required=False, allow_blank=True, default="",
                                      trim_whitespace=False)


class CapturePinpointIn(serializers.Serializer):
    kind = serializers.ChoiceField(AuthorityPinpoint.Kind.choices, required=False)
    start = serializers.CharField(max_length=20)
    end = serializers.CharField(max_length=20, required=False, allow_blank=True)
    proposition = serializers.CharField(max_length=5000)
    quote = serializers.CharField(max_length=1000, required=False, allow_blank=True)


class CaptureAttachIn(serializers.Serializer):
    claim = serializers.CharField(max_length=20, required=False, allow_blank=True)
    argument_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    role = serializers.ChoiceField(PinpointUse.Role.choices, required=False)


class CaptureIn(serializers.Serializer):
    authority_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    authority = AuthorityIn(required=False, allow_null=True)
    pinpoint = CapturePinpointIn(required=False, allow_null=True)
    case_note = serializers.CharField(max_length=20000, required=False, allow_blank=True)
    attach = CaptureAttachIn(required=False, allow_null=True)

    def validate(self, data):
        if not data.get("authority_id") and not data.get("authority"):
            raise serializers.ValidationError("Choose an existing authority or fill in the case details.")
        return data


class NoteIn(serializers.Serializer):
    body = serializers.CharField(max_length=20000)


class PinpointIn(serializers.Serializer):
    kind = serializers.ChoiceField(AuthorityPinpoint.Kind.choices, required=False)
    start = serializers.CharField(max_length=20)
    end = serializers.CharField(max_length=20, required=False, allow_blank=True)
    proposition = serializers.CharField(max_length=5000)
    quote = serializers.CharField(max_length=1000, required=False, allow_blank=True)
    anchor_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    verified_on = serializers.DateField(required=False, allow_null=True)
    treatment_checked_on = serializers.DateField(required=False, allow_null=True)


class PinpointUseIn(serializers.Serializer):
    claim = serializers.CharField(max_length=20, required=False, allow_blank=True)
    argument_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    element_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    inference_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    role = serializers.ChoiceField(PinpointUse.Role.choices, required=False)
    note = serializers.CharField(max_length=5000, required=False, allow_blank=True)


def _detail(authority: Authority, proceeding: Proceeding, request: Request) -> dict:
    """What the screen gets: the detail, and whether each pinpoint still points to the newest copy."""
    from . import copies

    return copies.with_copy_states(services.authority_detail(authority, proceeding), authority, proceeding, request.user)


def _error(exc: services.AuthorityError) -> Response:
    body = {"detail": str(exc)}
    if exc.existing_id is not None:
        body["existing_id"] = exc.existing_id
    return Response(body, status=exc.status)


@api_view(["GET", "POST"])
def authorities(request: Request, code: str) -> Response:
    """GET ?q= lists all authorities (shared) with this proceeding's use counts."""
    proceeding = get_object_or_404(Proceeding, code=code)
    if request.method == "GET":
        return Response(services.list_authorities(proceeding, request.query_params.get("q", "")))
    form = AuthorityIn(data=request.data)
    form.is_valid(raise_exception=True)
    try:
        authority = services.create_authority(proceeding=proceeding, user=request.user, data=dict(form.validated_data))
    except services.AuthorityError as exc:
        return _error(exc)
    return Response(_detail(authority, proceeding, request), status=201)


@api_view(["GET", "PATCH"])
def authority_detail(request: Request, code: str, authority_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    authority = get_object_or_404(Authority.objects.select_related("evidence_item"), id=authority_id)
    if request.method == "PATCH":
        form = AuthorityIn(data=request.data, partial=True)
        form.is_valid(raise_exception=True)
        try:
            services.update_authority(authority=authority, proceeding=proceeding, data=dict(form.validated_data))
        except services.AuthorityError as exc:
            return _error(exc)
    return Response(_detail(authority, proceeding, request))


@api_view(["POST"])
def pinpoints(request: Request, code: str, authority_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    authority = get_object_or_404(Authority, id=authority_id)
    form = PinpointIn(data=request.data)
    form.is_valid(raise_exception=True)
    try:
        services.create_pinpoint(proceeding=proceeding, authority=authority, user=request.user,
                                 data=dict(form.validated_data))
    except services.AuthorityError as exc:
        return _error(exc)
    return Response(_detail(authority, proceeding, request), status=201)


@api_view(["PATCH", "DELETE"])
def pinpoint_detail(request: Request, code: str, pinpoint_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    pin = get_object_or_404(AuthorityPinpoint.objects.select_related("authority", "anchor__version"), id=pinpoint_id)
    if request.method == "DELETE":
        if pin.uses.exclude(proceeding=proceeding).exists():
            return Response({"detail": "Another proceeding uses this pinpoint; remove it there first."}, status=409)
        authority = pin.authority
        pin.delete()
        return Response(_detail(authority, proceeding, request))
    form = PinpointIn(data=request.data, partial=True)
    form.is_valid(raise_exception=True)
    try:
        services.update_pinpoint(proceeding=proceeding, pinpoint=pin, data=dict(form.validated_data))
    except services.AuthorityError as exc:
        return _error(exc)
    return Response(_detail(pin.authority, proceeding, request))


@api_view(["POST"])
def pinpoint_uses(request: Request, code: str, pinpoint_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    pin = get_object_or_404(AuthorityPinpoint.objects.select_related("authority"), id=pinpoint_id)
    form = PinpointUseIn(data=request.data)
    form.is_valid(raise_exception=True)
    data = form.validated_data
    claim = argument = None
    if data.get("claim"):
        claim = get_object_or_404(ClaimIssue, proceeding=proceeding, local_id=data["claim"])
    if data.get("argument_id"):
        argument = get_object_or_404(Argument, id=data["argument_id"], proceeding=proceeding)
    element = None
    if data.get("element_id"):
        from caseorg_legal.analysis.models import LegalElement

        element = get_object_or_404(
            LegalElement.objects.select_related("claim"), id=data["element_id"], claim__proceeding=proceeding
        )
    inference = None
    if data.get("inference_id"):
        from caseorg_legal.analysis.services.common import AnalysisError
        from caseorg_legal.analysis.services.inferences import inference_by_id

        try:
            inference = inference_by_id(proceeding, data["inference_id"])
        except AnalysisError:
            return Response({"detail": "No such record in this proceeding."}, status=404)
    try:
        use = services.attach_pinpoint(
            proceeding=proceeding, pinpoint=pin, user=request.user, claim=claim, argument=argument, element=element,
            inference=inference, role=data.get("role") or PinpointUse.Role.SUPPORTING, note=data.get("note") or "",
        )
    except services.AuthorityError as exc:
        return _error(exc)
    return Response(services.use_payload(use, SourceScope(proceeding)), status=201)


@api_view(["DELETE"])
def pinpoint_use_detail(request: Request, code: str, use_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    get_object_or_404(PinpointUse, id=use_id, proceeding=proceeding).delete()
    return Response(status=204)


@api_view(["POST"])
def parse_reference(request: Request, code: str) -> Response:
    """Offline read of a pasted CanLII address or citation; nothing is fetched."""
    proceeding = get_object_or_404(Proceeding, code=code)
    form = ParseReferenceIn(data=request.data)
    form.is_valid(raise_exception=True)
    return Response(services.parse_reference_for(proceeding, form.validated_data["text"]))


@api_view(["POST"])
def case_notes(request: Request, code: str, authority_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    authority = get_object_or_404(Authority.objects.select_related("evidence_item"), id=authority_id)
    form = NoteIn(data=request.data)
    form.is_valid(raise_exception=True)
    services.create_note(proceeding=proceeding, authority=authority, user=request.user,
                         body=form.validated_data["body"])
    return Response(_detail(authority, proceeding, request), status=201)


@api_view(["PATCH", "DELETE"])
def authority_note_detail(request: Request, code: str, note_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    try:
        if request.method == "DELETE":
            authority = services.delete_note(proceeding=proceeding, note_id=note_id)
        else:
            form = NoteIn(data=request.data)
            form.is_valid(raise_exception=True)
            authority = services.update_note(proceeding=proceeding, note_id=note_id,
                                             body=form.validated_data["body"])
    except services.AuthorityError as exc:
        return _error(exc)
    return Response(_detail(authority, proceeding, request))


@api_view(["POST"])
def capture_preview(request: Request, code: str) -> Response:
    """Offline read of what the browser button captured (address, title, selection); nothing is fetched or saved."""
    proceeding = get_object_or_404(Proceeding, code=code)
    form = CapturePreviewIn(data=request.data)
    form.is_valid(raise_exception=True)
    d = form.validated_data
    return Response(services.capture_preview(proceeding, url=d["url"], title=d["title"], selection=d["selection"]))


@api_view(["POST"])
def capture(request: Request, code: str) -> Response:
    """Save a captured passage: authority (existing or new) + pinpoint + case note + use, all or nothing."""
    proceeding = get_object_or_404(Proceeding, code=code)
    form = CaptureIn(data=request.data)
    form.is_valid(raise_exception=True)
    d = form.validated_data
    authority = None
    if d.get("authority_id"):
        authority = get_object_or_404(Authority.objects.select_related("evidence_item"), id=d["authority_id"])
    attach = d.get("attach") or {}
    claim = argument = None
    if attach.get("claim"):
        claim = get_object_or_404(ClaimIssue, proceeding=proceeding, local_id=attach["claim"])
    if attach.get("argument_id"):
        argument = get_object_or_404(Argument, id=attach["argument_id"], proceeding=proceeding)
    try:
        authority, pin, use = services.capture(
            proceeding=proceeding, user=request.user, authority=authority,
            authority_data=None if authority is not None else dict(d["authority"]),
            pinpoint_data=dict(d["pinpoint"]) if d.get("pinpoint") else None,
            case_note=d.get("case_note") or "", claim=claim, argument=argument,
            role=attach.get("role") or PinpointUse.Role.SUPPORTING,
        )
    except services.AuthorityError as exc:
        return _error(exc)
    return Response({
        "authority": _detail(authority, proceeding, request),
        "pinpoint_id": pin.id if pin else None,
        "use_id": use.id if use else None,
    }, status=201)
