"""Cite chat messages: anchor whole messages and list the anchors noted in this proceeding.

Both views resolve the chat through api._source (documents.scope for the proceeding in the URL, with
?v=), so an Inbox chat, a sealed one or one from another proceeding is a 404. Notes are created with
the ordinary comments endpoint and evidence uses with the product's own endpoint, using the anchor id.
"""

from __future__ import annotations

from django.http import Http404
from rest_framework import serializers
from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import JSONParser
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.citations import services as citations
from caseorg_core.extraction.models import ExtractionRun

from .api import _positive_id, _source
from .models import ChatSource
from .services import anchors as chat_anchors

MAX_INCLUDE = 500


class MessageRangeIn(serializers.Serializer):
    from_seq = serializers.IntegerField(min_value=1)
    to_seq = serializers.IntegerField(min_value=1)
    gen = serializers.IntegerField(min_value=1, required=False, allow_null=True)


def _run_for(source: ChatSource, gen: int | None) -> ExtractionRun | None:
    if gen is None:
        return source.current_run
    run = source.version.extraction_runs.filter(generation=gen, status__in=citations.PINNABLE).first()
    if run is None:
        raise Http404("No such parse")
    return run


def _gen_param(request: Request) -> int | None:
    gen = request.query_params.get("gen")
    if gen is None or gen == "":
        return None
    return _positive_id(gen, "parse")


@api_view(["POST"])
@parser_classes([JSONParser])
def chat_anchor(request: Request, code: str, label: str) -> Response:
    """JSON {from_seq, to_seq, gen?}: the text anchor over those whole messages (201 new, 200 existing)."""
    _, source = _source(code, label, request)
    form = MessageRangeIn(data=request.data)
    form.is_valid(raise_exception=True)
    data = form.validated_data
    run = _run_for(source, data.get("gen"))
    if run is None:
        return Response({"detail": "This chat has not been read yet. Try again when processing finishes."},
                        status=409)
    try:
        anchor, created = chat_anchors.message_anchor(
            source=source, run=run, from_seq=data["from_seq"], to_seq=data["to_seq"], user=request.user,
        )
    except citations.AnchorError as exc:
        return Response({"detail": str(exc)}, status=exc.status)
    return Response({**citations.anchor_payload(anchor), "from_seq": data["from_seq"], "to_seq": data["to_seq"]},
                    status=201 if created else 200)


@api_view(["GET"])
def chat_annotations(request: Request, code: str, label: str) -> Response:
    """?gen= (default current parse), ?anchors=1,2 to also include those anchors of this chat."""
    proceeding, source = _source(code, label, request)
    run = _run_for(source, _gen_param(request))
    raw = request.query_params.get("anchors", "")
    ids = [p for p in raw.split(",") if p.strip()]
    if any(not p.strip().isascii() or not p.strip().isdecimal() or len(p.strip()) > 18 for p in ids):
        return Response({"detail": "anchors must be a comma-separated list of ids."}, status=400)
    if len(ids) > MAX_INCLUDE:
        return Response({"detail": f"Ask for at most {MAX_INCLUDE} anchors at a time."}, status=400)
    if run is None:
        return Response([])
    return Response(chat_anchors.annotations(proceeding=proceeding, source=source, run=run,
                                             include=[int(p) for p in ids]))
