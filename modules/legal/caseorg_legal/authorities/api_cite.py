"""Citing from the decision's own text, checking a quotation, and pinpoints left on an earlier copy."""

from django.shortcuts import get_object_or_404
from django.views.decorators.cache import never_cache
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.cases.models import ClaimIssue, Proceeding
from caseorg_legal.arguments.models import Argument

from . import cite, copies, services
from .api import _error
from .models import Authority, AuthorityPinpoint, PinpointUse


class WordsIn(serializers.Serializer):
    from_part = serializers.IntegerField(min_value=0, max_value=100_000)
    from_offset = serializers.IntegerField(min_value=0)
    to_part = serializers.IntegerField(min_value=0, max_value=100_000)
    to_offset = serializers.IntegerField(min_value=0)


class PlaceIn(serializers.Serializer):
    """Which text the person was looking at, and where in it."""

    version = serializers.IntegerField(min_value=1)
    run_id = serializers.IntegerField(min_value=1)
    kind = serializers.ChoiceField(AuthorityPinpoint.Kind.choices, required=False, default=AuthorityPinpoint.Kind.PARA)
    from_key = serializers.CharField(max_length=40, required=False, allow_blank=True, default="")
    to_key = serializers.CharField(max_length=40, required=False, allow_blank=True, default="")
    words = WordsIn(required=False, allow_null=True, default=None)
    quote = serializers.CharField(max_length=1000, required=False, allow_blank=True, default="")


class CiteIn(PlaceIn):
    start = serializers.CharField(max_length=20)
    end = serializers.CharField(max_length=20, required=False, allow_blank=True, default="")
    typed = serializers.BooleanField(required=False, default=False)
    proposition = serializers.CharField(max_length=5000)
    checked = serializers.BooleanField(required=False, default=False)
    claim = serializers.CharField(max_length=20, required=False, allow_blank=True, default="")
    argument_id = serializers.IntegerField(min_value=1, required=False, allow_null=True, default=None)
    role = serializers.ChoiceField(PinpointUse.Role.choices, required=False, default=PinpointUse.Role.SUPPORTING)
    note = serializers.CharField(max_length=5000, required=False, allow_blank=True, default="")


class CopyIn(serializers.Serializer):
    action = serializers.ChoiceField([("use_new", "Use the new copy"), ("keep_old", "Keep the old one")])
    anchor_id = serializers.IntegerField(min_value=1)
    run_id = serializers.IntegerField(min_value=1)
    start = serializers.CharField(max_length=20, required=False, allow_blank=True, default="")
    end = serializers.CharField(max_length=20, required=False, allow_blank=True, default="")


def _open(code: str, authority_id: int) -> tuple[Proceeding, Authority]:
    return (get_object_or_404(Proceeding, code=code),
            get_object_or_404(Authority.objects.select_related("evidence_item"), id=authority_id))


def _read(form_class, request: Request) -> dict:
    form = form_class(data=request.data)
    form.is_valid(raise_exception=True)
    return dict(form.validated_data)


@api_view(["POST"])
def cite_from_text(request: Request, code: str, authority_id: int) -> Response:
    """Save the passage, its pinpoint and, with an allegation or argument, its use. All or nothing."""
    proceeding, authority = _open(code, authority_id)
    data = _read(CiteIn, request)
    claim = get_object_or_404(ClaimIssue, proceeding=proceeding, local_id=data["claim"]) if data["claim"] else None
    argument = (get_object_or_404(Argument, id=data["argument_id"], proceeding=proceeding)
                if data["argument_id"] else None)
    try:
        pin, use = cite.cite(authority=authority, proceeding=proceeding, user=request.user, data=data, claim=claim,
                             argument=argument)
    except services.AuthorityError as exc:
        return _error(exc)
    detail = copies.with_copy_states(services.authority_detail(authority, proceeding), authority, proceeding, request.user)
    return Response({"authority": detail, "pinpoint_id": pin.id, "use_id": use.id if use else None}, status=201)


@api_view(["POST"])
def quote_check(request: Request, code: str, authority_id: int) -> Response:
    """Are these the same words as the passage? Reads only; POST because a quotation does not belong in an address."""
    proceeding, authority = _open(code, authority_id)
    try:
        return Response(cite.check_quote(authority, proceeding, request.user, _read(PlaceIn, request)))
    except services.AuthorityError as exc:
        return _error(exc)


@never_cache
@api_view(["GET", "POST"])
def pinpoint_copy(request: Request, code: str, pinpoint_id: int) -> Response:
    """GET: the passage on the earlier copy beside the newest one. POST: use the new copy, or keep the old one."""
    proceeding = get_object_or_404(Proceeding, code=code)
    pin = get_object_or_404(AuthorityPinpoint.objects.select_related(
        "authority__evidence_item", "anchor__version__evidence_item", "anchor__run"), id=pinpoint_id)
    try:
        if request.method == "GET":
            return Response(copies.comparison(pin, proceeding, request.user))
        data = _read(CopyIn, request)
        if data.pop("action") == "use_new":
            authority = copies.use_new(pin.id, proceeding, request.user, **data)
        else:
            authority = copies.keep_old(pin.id, proceeding, request.user, anchor_id=data["anchor_id"], run_id=data["run_id"])
    except services.AuthorityError as exc:
        return _error(exc)
    return Response(copies.with_copy_states(services.authority_detail(authority, proceeding), authority, proceeding, request.user))
