"""Party groups of a proceeding, and who each side of a claim is brought by or against."""

from django.shortcuts import get_object_or_404
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from . import groups as group_services
from .api import _clean_text
from .models import ClaimIssue, PartyGroup, Proceeding

TEXT_LIMITS = {"name": 200, "defined_term": 200, "notes": 5000}


def _ids(raw, field: str) -> tuple[list[int] | None, str | None]:
    if raw is None:
        return None, None
    if not isinstance(raw, list) or not all(isinstance(x, int) and not isinstance(x, bool) for x in raw):
        return None, f"{field} must be a list of IDs."
    return raw, None


def _read_changes(data: dict, proceeding: Proceeding, *, creating: bool) -> tuple[dict, str | None]:
    changes: dict = {}
    for field, limit in TEXT_LIMITS.items():
        value, err = _clean_text(data, field, required=creating and field == "name", max_length=limit)
        if err:
            return {}, err
        if value is not None:
            if field == "name" and not value:
                return {}, "name is required."
            changes[field] = value
    if "parent_id" in data:
        pid = data["parent_id"]
        if pid is None:
            changes["parent"] = None
        else:
            parent = PartyGroup.objects.filter(proceeding=proceeding, id=pid).first() if isinstance(pid, int) else None
            if parent is None:
                return {}, "The parent group is not in this case."
            changes["parent"] = parent
    ids, err = _ids(data.get("member_ids"), "member_ids")
    if err:
        return {}, err
    if ids is not None:
        changes["member_ids"] = ids
    return changes, None


@api_view(["GET", "POST"])
def proceeding_groups(request: Request, code: str) -> Response:
    """GET: role groups (stored on first listing) and custom groups, each with its current members.
    POST {name, defined_term?, parent_id?, notes?, member_ids?}: a custom group."""
    proceeding = get_object_or_404(Proceeding, code=code)
    if request.method == "GET":
        return Response(group_services.list_groups(proceeding))
    data = request.data if isinstance(request.data, dict) else {}
    changes, err = _read_changes(data, proceeding, creating=True)
    if err:
        return Response({"detail": err}, status=400)
    try:
        group = group_services.create_group(proceeding, **changes)
    except group_services.GroupError as exc:
        return Response({"detail": str(exc)}, status=400)
    return Response(group_services.group_payload(group), status=201)


@api_view(["GET", "PATCH", "DELETE"])
def group_detail(request: Request, code: str, group_id: int) -> Response:
    group = get_object_or_404(PartyGroup.objects.select_related("proceeding"), proceeding__code=code, id=group_id)
    if request.method == "GET":
        return Response(group_services.group_payload(group))
    if request.method == "DELETE":
        try:
            group_services.delete_group(group)
        except group_services.GroupError as exc:
            return Response({"detail": str(exc)}, status=409)
        return Response(status=204)
    data = request.data if isinstance(request.data, dict) else {}
    changes, err = _read_changes(data, group.proceeding, creating=False)
    if err:
        return Response({"detail": err}, status=400)
    try:
        group_services.update_group(group, changes)
    except group_services.GroupError as exc:
        return Response({"detail": str(exc)}, status=400)
    group.refresh_from_db()
    return Response(group_services.group_payload(group))


@api_view(["GET", "PUT"])
def claim_parties(request: Request, code: str, local_id: str) -> Response:
    """GET: both sides of a claim. PUT {relation, party_ids, group_ids, joinder?}: replace one side.

    Choosing a group means the group itself, so a party who joins it later is covered (and flagged)."""
    claim = get_object_or_404(ClaimIssue, proceeding__code=code, local_id=local_id)
    if request.method == "PUT":
        data = request.data if isinstance(request.data, dict) else {}
        party_ids, err = _ids(data.get("party_ids", []), "party_ids")
        group_ids, err2 = _ids(data.get("group_ids", []), "group_ids")
        if err or err2:
            return Response({"detail": err or err2}, status=400)
        try:
            group_services.set_claim_side(
                claim, str(data.get("relation", "")), party_ids=party_ids, group_ids=group_ids, joinder=data.get("joinder")
            )
        except group_services.GroupError as exc:
            return Response({"detail": str(exc)}, status=400)
        claim.refresh_from_db()
    return Response(group_services.claim_sides(claim))
