"""Exhibit copies of chat messages (plan C7c).

- ``POST proceedings/<code>/chat-exhibits`` makes one and stores it as a new evidence item of the case. Body: either
  ``{excerpt: id}`` or one chat's run ``{label, version?, generation?, from_seq, to_seq}``; with
  ``translations: true`` and ``layers: {evidence label: translation layer id}`` the chosen translations are printed;
  ``transcripts: true`` prints the checked transcripts of voice notes and videos under them, and with both,
  ``transcript_translations: true`` prints the layer's approved translation of each printed transcript under it.
  201 with the copy (its new evidence label). 400 with ``refused: [{code, label, detail}]`` when the chat, a file
  added from it or a message in the run is not for court.
- ``GET proceedings/<code>/chat-exhibits?excerpt=<id>`` or ``?label=<chat label>`` lists the copies made, newest
  first: ``{exhibits, count, page, page_size}``, with ``?page=<n>&page_size=<1-200>`` for one page (default: the
  first 200). Each has ``made_from`` (its source chats: label, version, reading and run of messages, for a link),
  ``excerpt``, what it printed (``pages``, ``translations``, ``transcripts``, ``files``) and ``warnings``: what was
  tagged or marked not for court, restricted, sealed or taken out of the case in its sources since it was made
  (``chat_exhibit_links``).
- ``GET proceedings/<code>/chat-exhibits/of/<label>`` is for the evidence view of one item: ``copy`` (the record,
  when the item is an exhibit copy) and ``copies`` (the copies made from it, when it is a chat).

A copy is never made again in place: every POST makes a new item.
"""

from django.http import Http404
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import JSONParser
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding
from caseorg_core.chats.api import latest_source
from caseorg_core.chats.models import ChatExcerpt, ChatSource
from caseorg_core.documents import scope
from caseorg_core.extraction.models import ExtractionRun

from . import chat_exhibit as svc
from . import chat_exhibit_links as links


class ExhibitIn(serializers.Serializer):
    excerpt = serializers.IntegerField(required=False, min_value=1)
    label = serializers.CharField(required=False, max_length=40)
    version = serializers.IntegerField(required=False, min_value=1)
    generation = serializers.IntegerField(required=False, min_value=1)
    from_seq = serializers.IntegerField(required=False, min_value=1)
    to_seq = serializers.IntegerField(required=False, min_value=1)
    translations = serializers.BooleanField(required=False, default=False)
    transcripts = serializers.BooleanField(required=False, default=False)
    transcript_translations = serializers.BooleanField(required=False, default=False)
    layers = serializers.DictField(child=serializers.IntegerField(min_value=1), required=False, default=dict)
    title = serializers.CharField(required=False, allow_blank=True, max_length=200, default="")

    def validate(self, data):
        run = all(k in data for k in ("label", "from_seq", "to_seq"))
        if ("excerpt" in data) == run:
            raise serializers.ValidationError("Give an excerpt, or a chat with its first and last message.")
        return data


def _chat(proceeding: Proceeding, label: str, number: int | None) -> ChatSource:
    if number is None:
        return latest_source(proceeding, label)
    version = scope.version_or_404(proceeding, label, number)
    source = (ChatSource.objects.select_related("version__blob", "version__evidence_item", "current_run")
              .filter(version=version).first())
    if source is None:
        raise Http404("No such chat in this proceeding")
    return source


def _reading(source: ChatSource, generation: int | None) -> ExtractionRun | None:
    if generation is None:
        return source.current_run
    run = source.version.extraction_runs.filter(
        generation=generation, status__in=(ExtractionRun.Status.READY, ExtractionRun.Status.NEEDS_REVIEW)).first()
    if run is None:
        raise Http404("No such parse")
    return run


@api_view(["GET", "POST"])
@parser_classes([JSONParser])
def chat_exhibits(request: Request, code: str) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    if request.method == "GET":
        excerpt, label = request.query_params.get("excerpt"), request.query_params.get("label")
        if excerpt and not excerpt.isdigit():
            raise Http404("No such excerpt")
        source = latest_source(proceeding, label) if label else None
        page, size = (request.query_params.get(k, "") for k in ("page", "page_size"))
        return Response(links.listing(proceeding, excerpt_id=int(excerpt) if excerpt else None, source=source,
                                      page=int(page) if page.isdigit() else 1,
                                      page_size=int(size) if size.isdigit() else links.MAX_PAGE))
    form = ExhibitIn(data=request.data)
    form.is_valid(raise_exception=True)
    d = form.validated_data
    excerpt = None
    try:
        if "excerpt" in d:
            excerpt = get_object_or_404(ChatExcerpt, pk=d["excerpt"], proceeding=proceeding)
            parts = svc.parts_of_excerpt(proceeding, excerpt)
        else:
            source = _chat(proceeding, d["label"], d.get("version"))
            parts = svc.part_of_run(source, _reading(source, d.get("generation")), d["from_seq"], d["to_seq"])
        exhibit = svc.make(proceeding=proceeding, user=request.user, parts=parts, excerpt=excerpt,
                           with_translations=d["translations"], layers=d["layers"], title=d["title"],
                           with_transcripts=d["transcripts"], with_transcript_translations=d["transcript_translations"])
    except svc.Refused as exc:
        return Response({"detail": str(exc), "refused": exc.problems}, status=400)
    except svc.ExhibitError as exc:
        return Response({"detail": str(exc)}, status=exc.status)
    return Response(links.out(proceeding, exhibit), status=201)


@api_view(["GET"])
def chat_exhibits_of(request: Request, code: str, label: str) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    return Response(links.about(proceeding, scope.item_or_404(proceeding, label)))
