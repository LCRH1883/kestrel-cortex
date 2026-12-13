"""Import a whole Purview eDiscovery export folder from the import drive (services/purview.py)."""

from __future__ import annotations

from rest_framework import serializers
from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import JSONParser
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.documents.models import Acquisition

from .api import _meta, _proceeding_or_none
from .services import imports, purview


class PurviewImportForm(serializers.Serializer):
    path = serializers.CharField(max_length=2000)
    proceeding = serializers.CharField(required=False, allow_blank=True, max_length=50)
    method = serializers.ChoiceField(choices=Acquisition.Method.choices, required=False)
    received_from = serializers.CharField(required=False, allow_blank=True, max_length=200)
    received_on = serializers.DateField(required=False, allow_null=True)
    offset = serializers.IntegerField(required=False, min_value=0, default=0)
    limit = serializers.IntegerField(required=False, min_value=1, max_value=purview.PAGE_MAX,
                                     default=purview.PAGE_DEFAULT)


@api_view(["POST"])
@parser_classes([JSONParser])
def import_purview(request: Request) -> Response:
    """JSON: path (the export folder inside an import folder), proceeding ("" = Inbox), method, received_from,
    received_on, and offset/limit to read the export's files a page at a time (send ``next_offset`` back until
    it is null). Sending a page again stores nothing twice."""
    form = PurviewImportForm(data=request.data)
    form.is_valid(raise_exception=True)
    data = form.validated_data
    proceeding = _proceeding_or_none(data.get("proceeding", ""))
    try:
        out = purview.import_export(user=request.user, raw_path=data["path"], proceeding=proceeding,
                                    meta=_meta(data), offset=data["offset"], limit=data["limit"])
    except imports.ImportPathError as exc:
        return Response({"detail": str(exc)}, status=400)
    return Response({"proceeding": proceeding.code if proceeding else None, **out})
