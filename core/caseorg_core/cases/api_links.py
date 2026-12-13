"""Linked cases of a proceeding (case settings)."""

from django.shortcuts import get_object_or_404
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from . import links
from .api import _clean_text
from .models import Proceeding

NOTE_LIMIT = 2000


def _kind(data: dict) -> tuple[str | None, str | None]:
    if "kind" not in data:
        return None, None
    kind = data["kind"]
    if kind is None:
        return "", None
    if not isinstance(kind, str):
        return None, "kind must be a string."
    return kind, None


@api_view(["GET", "POST"])
def linked_cases(request: Request, code: str) -> Response:
    """GET: this case's links, each with the case at the other end.
    POST {code, kind?, note?}: link another case (shows on both)."""
    proceeding = get_object_or_404(Proceeding, code=code)
    if request.method == "GET":
        return Response([links.link_payload(link, proceeding) for link in links.links_of(proceeding)])
    data = request.data if isinstance(request.data, dict) else {}
    other_code = data.get("code")
    other = Proceeding.objects.filter(code=other_code).first() if isinstance(other_code, str) else None
    if other is None:
        return Response({"detail": "Choose a case to link."}, status=400)
    kind, err = _kind(data)
    note, err2 = _clean_text(data, "note", required=False, max_length=NOTE_LIMIT)
    if err or err2:
        return Response({"detail": err or err2}, status=400)
    try:
        link = links.create_link(proceeding, other, kind=kind or "", note=note or "")
    except links.LinkError as exc:
        return Response({"detail": str(exc)}, status=400)
    return Response(links.link_payload(link, proceeding), status=201)


@api_view(["PATCH", "DELETE"])
def linked_case_detail(request: Request, code: str, link_id: int) -> Response:
    """PATCH {kind?, note?}. DELETE unlinks: the read-only view ends; evidence already used stays."""
    proceeding = get_object_or_404(Proceeding, code=code)
    link = links.links_of(proceeding).filter(id=link_id).first()
    if link is None:
        return Response({"detail": "No such link for this case."}, status=404)
    if request.method == "DELETE":
        links.remove_link(link)
        return Response(status=204)
    data = request.data if isinstance(request.data, dict) else {}
    kind, err = _kind(data)
    note, err2 = _clean_text(data, "note", required=False, max_length=NOTE_LIMIT)
    if err or err2:
        return Response({"detail": err or err2}, status=400)
    try:
        links.update_link(link, kind=kind, note=note)
    except links.LinkError as exc:
        return Response({"detail": str(exc)}, status=400)
    return Response(links.link_payload(link, proceeding))
