"""Where a person appears in chats, by case (plan §10.4).

- ``GET people/<id>/chat-appearances`` for each case the person is a person of: the chats that case can see in
  which they sent messages (count, first and last date, per month) or are named in message text (confirmed, and
  candidates to review). Chats a case cannot see are never counted or named (``services.appearances``).
"""

from __future__ import annotations

from django.shortcuts import get_object_or_404
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.cases.merge_models import kept_id
from caseorg_core.cases.models import Party, Proceeding

from .services import appearances


@api_view(["GET"])
def chat_appearances(request: Request, party_id: int) -> Response:
    party = get_object_or_404(Party, pk=kept_id(party_id))
    code = (request.query_params.get("case") or "").strip()
    proceeding = get_object_or_404(Proceeding, code=code) if code else None
    return Response(appearances.for_person(party, proceeding=proceeding))
