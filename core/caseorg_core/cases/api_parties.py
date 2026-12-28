"""Parties of a proceeding: list, add (with a similar-name check), edit, remove and restore."""

from datetime import date

from django.db import IntegrityError, transaction
from django.shortcuts import get_object_or_404
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from . import parties as party_services
from .api import (
    ProceedingSerializer,
    _attach_party,
    _clean_text,
    _proceedings_queryset,
    _validate_party_payload,
)
from .models import Party, Proceeding, ProceedingParty
from .roles import counted

EDITABLE_STATUSES = {
    ProceedingParty.Status.PROPOSED,
    ProceedingParty.Status.NAMED,
    ProceedingParty.Status.ADDED_BY_AMENDMENT,
}


def party_payload(pp: ProceedingParty, *, with_references: bool = True) -> dict:
    party = pp.party
    other_roles = [
        {"id": r.id, "role": r.role, "role_label": r.get_role_display(), "status": r.status}
        for r in party.roles.filter(proceeding_id=pp.proceeding_id).exclude(pk=pp.pk)
    ]
    other_cases = [
        {"code": r.proceeding.code, "label": r.proceeding.display_label, "role_label": r.get_role_display()}
        for r in party.roles.exclude(proceeding_id=pp.proceeding_id).select_related("proceeding")
    ]
    return {
        "id": pp.id,
        "party_id": party.id,
        "name": party.name,
        "short_name": party.display_name,
        "short_name_raw": party.short_name,
        "kind": party.kind,
        "role": pp.role,
        "role_label": pp.get_role_display(),
        "side": pp.side,
        "order": pp.order,
        "status": pp.status,
        "added_on": pp.added_on,
        "removed_on": pp.removed_on,
        "representative": pp.representative,
        "notes": pp.notes,
        "party_notes": party.notes,
        "other_roles": other_roles,
        "other_cases": other_cases,
        "references": party_services.party_references(pp) if with_references else None,
    }


def _get(code: str, pp_id: int) -> ProceedingParty:
    return get_object_or_404(
        ProceedingParty.objects.select_related("party", "proceeding"), pk=pp_id, proceeding__code=code
    )


@api_view(["GET", "POST"])
def proceeding_parties(request: Request, code: str) -> Response:
    """GET: the case's parties with details. POST: add one, as an existing person or organization
    (party_id) or a new one (name, kind). A new name close to one already recorded gets a 409 with
    the candidates, unless create_new is true."""
    proceeding = get_object_or_404(Proceeding, code=code)
    if request.method == "GET":
        rows = (counted(proceeding.parties.select_related("party").exclude(role__in=party_services.NOT_A_PARTY_ROLES))
                .order_by("role", "order", "party__name"))
        return Response([party_payload(pp) for pp in rows])

    spec, err = _validate_party_payload(request.data)
    if err:
        return Response({"detail": err}, status=400)
    if not spec["party_id"] and not spec["create_new"]:
        # Each case is independent by default: check similar names only within this case unless the
        # caller explicitly asks to search across other cases.
        include_other = request.data.get("include_other_cases") is True
        similar = party_services.similar_parties(
            spec["name"], kind=spec["kind"], proceeding=None if include_other else proceeding
        )
        if similar:
            return Response(
                {
                    "detail": "Someone with a similar name is already recorded.",
                    "code": "similar_parties",
                    "candidates": [
                        {
                            "party_id": p.id, "name": p.name, "kind": p.kind, "score": round(score, 2),
                            "cases": sorted({r.proceeding.display_label for r in p.roles.select_related("proceeding")}),
                        }
                        for p, score in similar
                    ],
                },
                status=409,
            )
    try:
        with transaction.atomic():
            link, err = _attach_party(proceeding, spec)
            if err:
                return Response({"detail": err}, status=400)
    except IntegrityError:
        return Response({"detail": "That party already has that role in this proceeding."}, status=400)
    data = ProceedingSerializer(_proceedings_queryset().get(pk=proceeding.pk)).data
    data["added_id"] = link.id
    return Response(data, status=201)


@api_view(["GET"])
def similar_parties(request: Request) -> Response:
    """GET ?name=&kind=&proceeding=: recorded people and organizations with a close name, for the add form."""
    name = (request.query_params.get("name") or "").strip()[:200]
    kind = request.query_params.get("kind") or None
    proc_code = (request.query_params.get("proceeding") or "").strip()
    proceeding = get_object_or_404(Proceeding, code=proc_code) if proc_code else None
    return Response(
        [
            {"party_id": p.id, "name": p.name, "kind": p.kind, "score": round(score, 2)}
            for p, score in party_services.similar_parties(name, kind=kind, proceeding=proceeding)
        ]
    )


def _parse_date(raw) -> tuple[date | None, str | None]:
    if raw in (None, ""):
        return None, None
    try:
        return date.fromisoformat(str(raw)), None
    except ValueError:
        return None, "Dates must look like 2026-12-07."


@api_view(["GET", "PATCH"])
def party_detail(request: Request, code: str, pp_id: int) -> Response:
    """PATCH: name, short_name and kind change the person or organization everywhere; party_notes
    follow them to other cases; role, side, order, status, added_on, representative and notes are
    for this case only."""
    pp = _get(code, pp_id)
    if request.method == "GET":
        return Response(party_payload(pp))

    data = request.data if isinstance(request.data, dict) else {}
    party = pp.party
    party_fields: list[str] = []
    pp_fields: list[str] = []
    for field, max_len, required in (("name", 200, True), ("short_name", 60, False), ("party_notes", 20000, False)):
        if field in data:
            val, err = _clean_text(data, field, required=required, max_length=max_len)
            if err:
                return Response({"detail": err}, status=400)
            setattr(party, "notes" if field == "party_notes" else field, val or "")
            party_fields.append("notes" if field == "party_notes" else field)
    if "kind" in data:
        if data["kind"] not in Party.Kind.values:
            return Response({"detail": f"kind must be one of: {', '.join(Party.Kind.values)}."}, status=400)
        party.kind = data["kind"]
        party_fields.append("kind")
    for field, max_len in (("representative", 200), ("notes", 20000)):
        if field in data:
            val, err = _clean_text(data, field, required=False, max_length=max_len)
            if err:
                return Response({"detail": err}, status=400)
            setattr(pp, field, val or "")
            pp_fields.append(field)
    if data.get("role") in party_services.NOT_A_PARTY_ROLES and data["role"] != pp.role:
        return Response({"detail": party_services.WITNESS_MOVED}, status=400)
    for field, choices in (("role", ProceedingParty.Role.values), ("side", ProceedingParty.Side.values)):
        if field in data:
            if data[field] not in choices:
                return Response({"detail": f"{field} must be one of: {', '.join(choices)}."}, status=400)
            setattr(pp, field, data[field])
            pp_fields.append(field)
    if "status" in data:
        if data["status"] not in EDITABLE_STATUSES:
            return Response({"detail": "Use remove or restore to change whether a party is removed."}, status=400)
        if pp.status == ProceedingParty.Status.REMOVED:
            return Response({"detail": "Restore the party first."}, status=400)
        pp.status = data["status"]
        pp_fields.append("status")
    if "order" in data:
        if not isinstance(data["order"], int) or data["order"] < 0:
            return Response({"detail": "order must be a whole number."}, status=400)
        pp.order = data["order"]
        pp_fields.append("order")
    if "added_on" in data:
        pp.added_on, err = _parse_date(data["added_on"])
        if err:
            return Response({"detail": err}, status=400)
        pp_fields.append("added_on")

    try:
        with transaction.atomic():
            if party_fields:
                party.save(update_fields=party_fields)
            if pp_fields:
                pp.save(update_fields=pp_fields)
            party_services.refresh_title(pp.proceeding)
    except IntegrityError:
        return Response({"detail": "That party already has that role in this case."}, status=400)
    return Response(party_payload(_get(code, pp_id)))


@api_view(["POST"])
def party_remove(request: Request, code: str, pp_id: int) -> Response:
    """Take a party out of the case. A party anything refers to is kept and marked Removed (with the
    date), so earlier filings and claims still name it; otherwise the row is deleted."""
    pp = _get(code, pp_id)
    data = request.data if isinstance(request.data, dict) else {}
    on, err = _parse_date(data.get("removed_on"))
    if err:
        return Response({"detail": err}, status=400)
    result = party_services.remove_party(pp, on=on)
    body = {"result": result}
    if result == "removed":
        body["party"] = party_payload(_get(code, pp_id))
    return Response(body)


@api_view(["POST"])
def party_restore(request: Request, code: str, pp_id: int) -> Response:
    pp = _get(code, pp_id)
    if pp.status != ProceedingParty.Status.REMOVED:
        return Response({"detail": "That party is not removed."}, status=400)
    party_services.restore_party(pp)
    return Response(party_payload(_get(code, pp_id)))
