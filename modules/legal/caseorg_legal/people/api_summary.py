"""Counts and the latest date for every person of a case, the records behind those of one, and why they matter.

The People list loads first and these fill in."""

from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding

from . import case_note, profile, summary, why_proposals

PRIVATE = {"Cache-Control": "private, no-store"}


@api_view(["GET"])
def people_summary(request: Request, code: str) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    return Response({"people": summary.for_case(proceeding)})


def person_of(code: str, party_id: int) -> tuple[Proceeding, int]:
    proceeding = get_object_or_404(Proceeding, code=code)
    person = case_note.person_of_case(proceeding, party_id)
    if person is None:
        raise Http404("Not a person of this case.")
    return proceeding, person


@api_view(["GET"])
def person_profile(request: Request, code: str, party_id: int) -> Response:
    proceeding, person = person_of(code, party_id)
    return Response(profile.for_person(proceeding, person, user=request.user), headers=PRIVATE)


@api_view(["PUT"])
def person_why(request: Request, code: str, party_id: int) -> Response:
    """{why, was, added?}: ``was`` is the text the person started from; 409 when it is no longer the saved one."""
    proceeding, person = person_of(code, party_id)
    data = request.data if isinstance(request.data, dict) else {}
    why, was, added = data.get("why"), data.get("was"), data.get("added")
    if not isinstance(why, str) or not isinstance(was, str) or not (added is None or type(added) is int):
        return Response({"detail": "Send the text, and the text you started from."}, status=400)
    try:
        case_note.save(proceeding=proceeding, person=person, why=why, was=was, user=request.user, added=added)
    except case_note.NoteError as err:
        return Response({"detail": str(err)}, status=err.status)
    return Response(case_note.payload(proceeding, person), headers=PRIVATE)


@api_view(["GET", "POST"])
def why_suggestion(request: Request, code: str, party_id: int) -> Response:
    """GET: whether on-device AI can be asked, how far it is, and the suggestion that waits. POST asks it (202).
    A suggestion is accepted, edited and dismissed like every other one (``ai/proposals/<id>/accept`` and ``/reject``)."""
    proceeding, person = person_of(code, party_id)
    if request.method == "POST":
        try:
            with transaction.atomic():
                why_proposals.start(request.user, proceeding, person)
        except why_proposals.AskError as err:
            return Response({"detail": str(err)}, status=err.status)
    return Response(why_proposals.state(request.user, proceeding, person), headers=PRIVATE,
                    status=202 if request.method == "POST" else 200)
