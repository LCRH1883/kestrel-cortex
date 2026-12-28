"""PATCH proceedings/<code>/correspondence/<label>/custodian {custodian}: change whose mailbox an email came from.

Answers ``{custodian, direction}``. The email is found through the case's scope (``api._message_or_404``), so a
message outside the case's permitted evidence answers 404.
"""

from __future__ import annotations

from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from . import api
from .services.custodian import set_custodian


class CustodianForm(serializers.Serializer):
    custodian = serializers.CharField(allow_blank=True, max_length=200, trim_whitespace=True)


@api_view(["PATCH"])
def correspondence_custodian(request: Request, code: str, label: str) -> Response:
    proceeding = api._proceeding(code)
    corr = api._message_or_404(proceeding, label).correspondence
    form = CustodianForm(data=request.data)
    form.is_valid(raise_exception=True)
    set_custodian(corr, form.validated_data["custodian"], user=request.user, proceeding=proceeding, request=request)
    return Response({"custodian": corr.custodian, "direction": corr.direction})
