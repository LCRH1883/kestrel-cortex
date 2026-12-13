"""Case suggestions for chats still in the Evidence Inbox (plan §5.6 "Sorting a batch").

- ``GET  chats/inbox-suggestions`` (?acquisition=<id> for one) lists the chat copies no case holds yet, each with
  the proceedings it may belong to and why, a suggested title, the scripts its text is written in and who
  produced the export. Built on this machine from plain comparisons; no AI is asked.
- ``POST chats/inbox-suggestions/<acquisition_id>/file`` {proceeding, purpose?, audience?, title?} files the copy
  through ``review.services.assign`` (approved grant + review decision + "classified") with the defaults of the
  Inbox's own single assign, and returns the assign plan with its warnings. ``?dry_run=1`` returns the same plan
  and changes nothing, so the warnings are read before confirming.

Like the Inbox itself this is the signed-in reviewer's private intake view, not proceeding-scoped case work. A
suggestion is never applied on its own: nothing is filed until this POST.
"""

from __future__ import annotations

from django.db import transaction
from django.http import Http404
from rest_framework import serializers
from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import JSONParser
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.review import api as review_api
from caseorg_core.review import services as review

from .services import case_suggest


class FileIn(review_api.AssignForm):
    """The Inbox's assign form (same fields and defaults) plus an optional title for the chat."""

    title = serializers.CharField(required=False, allow_blank=True, max_length=300, default="")


def _proceedings() -> list[dict]:
    return [{"code": p.code, "label": p.display_label, "status": p.status, "status_label": p.get_status_display()}
            for p in case_suggest.fileable_proceedings()]


@api_view(["GET"])
def inbox_suggestions(request: Request) -> Response:
    only = request.query_params.get("acquisition")
    if only is not None and not only.isdigit():
        raise Http404("No such Inbox chat")
    chats = case_suggest.inbox_chats(request.user, int(only) if only else None)
    context = case_suggest.Context.load() if chats else case_suggest.Context()
    rows = [case_suggest.row(acq, source, context) for acq, source in chats]
    return Response({"results": rows, "total": len(rows), "proceedings": _proceedings()})


@api_view(["POST"])
@parser_classes([JSONParser])
def inbox_suggestion_file(request: Request, acquisition_id: int) -> Response:
    form = FileIn(data=request.data)
    form.is_valid(raise_exception=True)
    data = form.validated_data
    found = case_suggest.inbox_chats(request.user, acquisition_id)
    if not found:
        raise Http404("No such Inbox chat")  # unknown, not a chat, or already filed into a case
    acq, source = found[0]
    proceeding = next((p for p in case_suggest.fileable_proceedings() if p.code == data["proceeding"]), None)
    if proceeding is None:
        raise Http404("No such proceeding")
    title = data["title"].strip()
    if request.query_params.get("dry_run", "").lower() in review_api.TRUE:
        plan = review.plan_assign([acq], proceeding, data["purpose"], data["audience"])
        return Response({"dry_run": True, "proceeding": proceeding.code, "items": plan, "count": len(plan),
                         "title": title or source.title})
    with transaction.atomic():
        plan = review.assign(
            [acq], proceeding, purpose=data["purpose"], audience=data["audience"], user=request.user,
            basis=data["basis"] or "Filed from the Evidence Inbox (case suggestion)",
            relevance=data["relevance"], rationale=data["rationale"],
        )
        if title and title != source.title:
            source.title = title
            source.save(update_fields=["title", "updated_at"])
    return Response({"dry_run": False, "proceeding": proceeding.code, "items": plan, "count": len(plan),
                     "title": source.title, "label": acq.evidence_item.label})
