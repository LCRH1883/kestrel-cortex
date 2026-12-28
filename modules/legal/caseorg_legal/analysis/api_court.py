"""Relief and court rulings for the proof map: what can be added, and the links that add it.

A ruling's document, page or paragraph and scope belong to the order term (``applications/<id>/terms/<id>``); a link
to a term without them is refused with code ``pinpoint_required``."""

from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from .api import _error, _proceeding, _valid
from .api_proof import RefField
from .models import ReviewStatus
from .services import court
from .services.common import AnalysisError


class TargetIn(serializers.Serializer):
    kind = serializers.CharField(max_length=20)
    id = RefField()


class NoteIn(serializers.Serializer):
    note = serializers.CharField(max_length=5000, required=False, allow_blank=True)
    review_status = serializers.ChoiceField(ReviewStatus.choices, required=False)


class BasisIn(NoteIn):
    relief = RefField()
    target = TargetIn()


class RulingLinkIn(NoteIn):
    term_id = serializers.IntegerField(min_value=1)
    target = TargetIn()


class UpdateIn(NoteIn):
    revision = serializers.IntegerField(min_value=1, required=False)


@api_view(["GET"])
def court_records(request: Request, code: str) -> Response:
    """Relief items with what they depend on, and recorded court rulings (``missing`` says what one still needs)."""
    return Response(court.court_records(_proceeding(code)))


def _create(request: Request, code: str, form, create, payload) -> Response:
    proceeding = _proceeding(code)
    data = _valid(form, request.data)
    try:
        row = create(proceeding=proceeding, user=request.user, data=data)
    except AnalysisError as exc:
        return _error(exc)
    return Response(payload(row), status=201)


def _detail(request: Request, code: str, row_id: int, find, payload) -> Response:
    proceeding = _proceeding(code)
    try:
        row = find(proceeding, row_id)
        if request.method == "DELETE":
            row.delete()
            return Response(status=204)
        row = court.update_row(row, _valid(UpdateIn, request.data))
    except AnalysisError as exc:
        return _error(exc)
    return Response(payload(row))


@api_view(["POST"])
def relief_bases(request: Request, code: str) -> Response:
    """POST {relief: "R1"|id, target: {kind: element|prop, id}, note?}."""
    return _create(request, code, BasisIn, court.create_basis, court.basis_payload)


@api_view(["PATCH", "DELETE"])
def relief_basis_detail(request: Request, code: str, basis_id: int) -> Response:
    return _detail(request, code, basis_id, court.basis_or_404, court.basis_payload)


@api_view(["POST"])
def ruling_links(request: Request, code: str) -> Response:
    """POST {term_id, target: {kind: claim|element|prop|inference|relief, id}, note?}."""
    return _create(request, code, RulingLinkIn, court.create_link, court.link_payload)


@api_view(["PATCH", "DELETE"])
def ruling_link_detail(request: Request, code: str, link_id: int) -> Response:
    return _detail(request, code, link_id, court.link_or_404, court.link_payload)
