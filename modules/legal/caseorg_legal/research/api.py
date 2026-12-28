"""Research API: A2AJ settings, coverage, search, read and save; review of AI-proposed authorities;
treatment checks (later cases citing an authority) and the user's reviews of them.

Outbound endpoints return 403 research_disabled while the setting is off, 429
rate_limited over budget, 502 upstream_error on network trouble, 400 {detail}
on bad input.
"""

from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_legal.authorities import copies
from caseorg_legal.authorities import services as authority_services
from caseorg_legal.authorities.models import Authority
from caseorg_core.cases.models import Proceeding

from . import a2aj, decision_copy, proposals, services, treatment
from .models import CitingCaseReview, ResearchSettings

DOC_TYPES = [("cases", "Cases"), ("laws", "Laws")]
LANGS = [("en", "English"), ("fr", "French")]


def _no_controls(value: str) -> str:
    if any(ord(ch) < 32 and ch not in "\t" for ch in value):
        raise serializers.ValidationError("Use a single line of text.")
    return value


class SettingsIn(serializers.Serializer):
    a2aj_enabled = serializers.BooleanField(required=False)
    ai_research_enabled = serializers.BooleanField(required=False)

    def validate(self, data):
        if not data:
            raise serializers.ValidationError("Send a2aj_enabled or ai_research_enabled.")
        return data


class CoverageIn(serializers.Serializer):
    doc_type = serializers.ChoiceField(DOC_TYPES, required=False, default="cases")


class SearchIn(serializers.Serializer):
    q = serializers.CharField(max_length=500, validators=[_no_controls])
    search_type = serializers.ChoiceField([("full_text", "Full text"), ("name", "Name")], required=False,
                                          default="full_text")
    doc_type = serializers.ChoiceField(DOC_TYPES, required=False, default="cases")
    # Dataset codes from coverage: SCC,ONCA or LEGISLATION-FED (laws use a hyphen).
    dataset = serializers.RegexField(r"^[A-Z0-9,\-]{0,200}$", required=False, allow_blank=True, default="",
                                     error_messages={"invalid": "Datasets are codes such as SCC,ONCA."})
    start_date = serializers.DateField(required=False, allow_null=True, default=None)
    end_date = serializers.DateField(required=False, allow_null=True, default=None)
    sort = serializers.ChoiceField([("default", "Relevance"), ("newest_first", "Newest first"),
                                    ("oldest_first", "Oldest first")], required=False, default="default")
    lang = serializers.ChoiceField(LANGS, required=False, default="en")
    size = serializers.IntegerField(min_value=1, max_value=50, required=False, default=20)

    def to_internal_value(self, data):
        data = {k: (v.strip() if isinstance(v, str) else v) for k, v in data.items()}
        if isinstance(data.get("dataset"), str):
            data["dataset"] = data["dataset"].upper().replace(" ", "")
        for k in ("start_date", "end_date"):
            if data.get(k) == "":
                data[k] = None
        return super().to_internal_value(data)

    def validate(self, data):
        if data.get("start_date") and data.get("end_date") and data["start_date"] > data["end_date"]:
            raise serializers.ValidationError("The start date is after the end date.")
        return data


class DocumentIn(serializers.Serializer):
    citation = serializers.CharField(max_length=200, validators=[_no_controls])
    doc_type = serializers.ChoiceField(DOC_TYPES, required=False, default="cases")
    lang = serializers.ChoiceField(LANGS, required=False, default="en")
    start = serializers.IntegerField(min_value=0, max_value=50_000_000, required=False, default=0)
    length = serializers.IntegerField(min_value=1, max_value=50_000, required=False, default=20_000)


class SaveIn(serializers.Serializer):
    citation = serializers.CharField(max_length=200, validators=[_no_controls])
    doc_type = serializers.ChoiceField(DOC_TYPES, required=False, default="cases")
    case_note = serializers.CharField(max_length=20000, required=False, allow_blank=True, default="")
    general_notes = serializers.CharField(max_length=10000, required=False, allow_blank=True, default="")
    import_copy = serializers.BooleanField(required=False, default=True)
    lang = serializers.ChoiceField(LANGS, required=False, default="en")


class ProposalsIn(serializers.Serializer):
    status = serializers.ChoiceField([(s, s) for s in proposals.STATUSES], required=False, default="pending")


class AcceptIn(serializers.Serializer):
    pinpoints = serializers.ListField(child=serializers.IntegerField(min_value=0), required=False, default=list,
                                      max_length=20)
    case_note = serializers.CharField(max_length=20000, required=False, allow_blank=True, default="")
    general_notes = serializers.CharField(max_length=10000, required=False, allow_blank=True, default="")
    import_copy = serializers.BooleanField(required=False, default=True)
    attach = serializers.BooleanField(required=False, default=True)


class RejectIn(serializers.Serializer):
    reason = serializers.CharField(max_length=2000, required=False, allow_blank=True, default="")


def _first_error(errors) -> str:
    if isinstance(errors, dict):
        for field, value in errors.items():
            msg = _first_error(value)
            if msg:
                return msg if field == "non_field_errors" else f"{field}: {msg}"
    if isinstance(errors, list):
        for value in errors:
            msg = _first_error(value)
            if msg:
                return msg
    return str(errors) if errors else ""


def _validated(form_class, data) -> dict | Response:
    form = form_class(data=data)
    if not form.is_valid():
        return Response({"detail": _first_error(form.errors) or "Check the request."}, status=400)
    return dict(form.validated_data)


def _error(exc: a2aj.ResearchError) -> Response:
    return Response(exc.payload(), status=exc.status)


def _settings_payload(obj: ResearchSettings) -> dict:
    return {"a2aj_enabled": obj.a2aj_enabled, "ai_research_enabled": obj.ai_research_enabled,
            "provider": services.PROVIDER_INFO}


@api_view(["GET", "PATCH"])
def settings_view(request: Request) -> Response:
    obj = ResearchSettings.load()
    if request.method == "PATCH":
        data = _validated(SettingsIn, request.data)
        if isinstance(data, Response):
            return data
        for k, v in data.items():
            setattr(obj, k, v)
        obj.updated_by = request.user
        obj.save()
    return Response(_settings_payload(obj))


@api_view(["GET"])
def coverage(request: Request) -> Response:
    data = _validated(CoverageIn, request.query_params.dict())
    if isinstance(data, Response):
        return data
    try:
        a2aj.require_enabled()
        rows = services.coverage(data["doc_type"], user=request.user)
    except a2aj.ResearchError as exc:
        return _error(exc)
    return Response({"results": [{k: r[k] for k in ("dataset", "name", "earliest", "latest", "count")}
                                 for r in rows]})


@api_view(["GET"])
def search(request: Request, code: str) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    try:
        a2aj.require_enabled()
    except a2aj.ResearchError as exc:
        return _error(exc)
    data = _validated(SearchIn, request.query_params.dict())
    if isinstance(data, Response):
        return data
    for k in ("start_date", "end_date"):
        data[k] = data[k].isoformat() if data[k] else ""
    try:
        return Response(services.search(user=request.user, proceeding=proceeding, **data))
    except a2aj.ResearchError as exc:
        return _error(exc)


@api_view(["GET"])
def document(request: Request, code: str) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    try:
        a2aj.require_enabled()
    except a2aj.ResearchError as exc:
        return _error(exc)
    data = _validated(DocumentIn, request.query_params.dict())
    if isinstance(data, Response):
        return data
    try:
        return Response(services.document(user=request.user, proceeding=proceeding, **data))
    except a2aj.ResearchError as exc:
        return _error(exc)


@api_view(["POST"])
def save(request: Request, code: str) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    try:
        a2aj.require_enabled()
    except a2aj.ResearchError as exc:
        return _error(exc)
    data = _validated(SaveIn, request.data)
    if isinstance(data, Response):
        return data
    try:
        payload, created = services.save(user=request.user, proceeding=proceeding, **data)
    except a2aj.ResearchError as exc:
        return _error(exc)
    return Response(payload, status=201 if created else 200)


@api_view(["POST"])
def decision_copy_view(request: Request, code: str, authority_id: int) -> Response:
    """Get the text of a saved decision, or a newer one. Sends its citation to A2AJ and nothing else."""
    proceeding = get_object_or_404(Proceeding, code=code)
    authority = get_object_or_404(Authority.objects.select_related("evidence_item"), id=authority_id)
    try:
        result = decision_copy.get_copy(authority=authority, user=request.user, proceeding=proceeding)
    except a2aj.ResearchError as exc:
        return _error(exc)
    detail = copies.with_copy_states(
        authority_services.authority_detail(authority, proceeding), authority, proceeding, request.user)
    return Response({"result": result, "authority": detail})


# ------------------------------------------------------------------ AI-proposed authorities


@api_view(["GET"])
def proposal_list(request: Request, code: str) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    data = _validated(ProposalsIn, request.query_params.dict())
    if isinstance(data, Response):
        return data
    return Response({"results": proposals.list_proposals(proceeding, data["status"])})


@api_view(["GET"])
def proposal_count(request: Request, code: str) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    return Response({"pending": proposals.pending_count(proceeding)})


@api_view(["POST"])
def proposal_accept(request: Request, code: str, proposal_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    data = _validated(AcceptIn, request.data)
    if isinstance(data, Response):
        return data
    try:
        p, authority = proposals.accept(user=request.user, proceeding=proceeding, proposal_id=proposal_id, **data)
    except a2aj.ResearchError as exc:
        return _error(exc)
    return Response({"proposal": proposals.proposal_out(p), "authority": authority})


@api_view(["POST"])
def proposal_reject(request: Request, code: str, proposal_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    data = _validated(RejectIn, request.data)
    if isinstance(data, Response):
        return data
    try:
        p = proposals.reject(user=request.user, proceeding=proceeding, proposal_id=proposal_id, **data)
    except a2aj.ResearchError as exc:
        return _error(exc)
    return Response({"proposal": proposals.proposal_out(p)})


# ------------------------------------------------------------------ treatment check (citing cases)


class TreatmentIn(serializers.Serializer):
    filter = serializers.ChoiceField([(f, f) for f in treatment.FILTERS], required=False, default="all")
    court = serializers.RegexField(r"^[A-Za-z, ]{0,200}$", required=False, allow_blank=True, default="",
                                   error_messages={"invalid": "Courts are codes such as ONCA,SCC."})
    year_from = serializers.IntegerField(min_value=1800, max_value=2100, required=False, allow_null=True,
                                         default=None)
    page = serializers.IntegerField(min_value=1, max_value=10000, required=False, default=1)
    page_size = serializers.IntegerField(min_value=1, max_value=500, required=False, default=100)

    def to_internal_value(self, data):
        data = {k: v for k, v in data.items() if not (k == "year_from" and v == "")}
        return super().to_internal_value(data)


class ReviewIn(serializers.Serializer):
    citation = serializers.CharField(max_length=200, validators=[_no_controls])
    treatment = serializers.ChoiceField(CitingCaseReview.Treatment.choices)
    note = serializers.CharField(max_length=10000, required=False, allow_blank=True, default="")


class ReviewDeleteIn(serializers.Serializer):
    citation = serializers.CharField(max_length=200, validators=[_no_controls])


def _authority(code: str, authority_id: int):
    get_object_or_404(Proceeding, code=code)
    return get_object_or_404(Authority, id=authority_id)


@api_view(["POST"])
def treatment_check(request: Request, code: str, authority_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    authority = get_object_or_404(Authority, id=authority_id)
    try:
        treatment.check(authority=authority, user=request.user, proceeding=proceeding)
    except a2aj.ResearchError as exc:
        return _error(exc)
    return Response(treatment.treatment(authority))


@api_view(["GET"])
def treatment_view(request: Request, code: str, authority_id: int) -> Response:
    authority = _authority(code, authority_id)
    data = _validated(TreatmentIn, request.query_params.dict())
    if isinstance(data, Response):
        return data
    return Response(treatment.treatment(authority, **data))


@api_view(["PUT", "DELETE"])
def treatment_reviews(request: Request, code: str, authority_id: int) -> Response:
    authority = _authority(code, authority_id)
    try:
        if request.method == "DELETE":
            data = _validated(ReviewDeleteIn, request.query_params.dict())
            if isinstance(data, Response):
                return data
            treatment.delete_review(authority=authority, citation=data["citation"])
            return Response(status=204)
        data = _validated(ReviewIn, request.data)
        if isinstance(data, Response):
            return data
        return Response(treatment.set_review(authority=authority, user=request.user, **data))
    except a2aj.ResearchError as exc:
        return _error(exc)
