"""Lawyers, witnesses and other people in a case (beside the parties to the claim)."""

from datetime import date

from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.cases.models import Party, Proceeding, ProceedingParty
from caseorg_core.cases.roles import kept_roles, standing

from . import across
from .models import CaseRole


def _brief(p: Party | None) -> dict | None:
    if p is None:
        return None
    return {"party_id": p.id, "name": p.name, "short_name": p.short_name, "kind": p.kind}


def role_payload(r: CaseRole, kept: dict | None = None) -> dict:
    return {
        "id": r.id,
        "role": r.role,
        "role_label": r.get_role_display(),
        "title": r.title,
        "side": r.side,
        "connection": r.connection,
        "status": r.status,
        "valid_from": r.valid_from,
        "valid_to": r.valid_to,
        "is_current": r.is_current,
        "note": r.note,
        "person": _brief(r.party),
        "firm": _brief(r.firm),
        "acts_for": [
            {"id": pp.id, "name": pp.party.name, "role_label": pp.get_role_display()}
            for pp in standing(r.acts_for.all() if kept is not None else r.acts_for.select_related("party"), kept)
        ],
    }


def _text(data: dict, field: str, max_len: int) -> tuple[str, str | None]:
    raw = data.get(field)
    if raw is None:
        return "", None
    if not isinstance(raw, str):
        return "", f"{field} must be text."
    raw = raw.strip()
    if len(raw) > max_len:
        return "", f"{field} must be at most {max_len} characters."
    return raw, None


def _date(raw) -> tuple[date | None, str | None]:
    if raw in (None, ""):
        return None, None
    try:
        return date.fromisoformat(str(raw)), None
    except ValueError:
        return None, "Dates must look like 2026-12-07."


def _apply(r: CaseRole, data: dict, proceeding: Proceeding) -> tuple[list[int] | None, str | None]:
    """Copy fields from data onto r. Returns the acts_for ids to set (None = unchanged)."""
    if "party_id" in data or not r.pk:
        party = Party.objects.filter(pk=data.get("party_id")).first()
        if party is None:
            return None, "Choose the person or organization."
        r.party = party
    for field, choices in (
        ("role", CaseRole.Role.values), ("side", CaseRole.Side.values),
        ("connection", CaseRole.Connection.values), ("status", CaseRole.Status.values),
    ):
        if field in data or (field == "role" and not r.pk):
            if data.get(field) not in choices:
                return None, f"{field} must be one of: {', '.join(choices)}."
            setattr(r, field, data[field])
    for field, max_len in (("title", 120), ("note", 20000)):
        if field in data:
            val, err = _text(data, field, max_len)
            if err:
                return None, err
            setattr(r, field, val)
    for field in ("valid_from", "valid_to"):
        if field in data:
            val, err = _date(data[field])
            if err:
                return None, err
            setattr(r, field, val)
    if r.valid_from and r.valid_to and r.valid_to < r.valid_from:
        return None, "The end date is before the start date."
    if "firm_id" in data:
        firm_id = data["firm_id"]
        r.firm = Party.objects.filter(pk=firm_id, kind=Party.Kind.ORGANIZATION).first() if firm_id else None
        if firm_id and r.firm is None:
            return None, "The firm must be an organization."
    acts_for = None
    if "acts_for" in data:
        ids = data["acts_for"]
        if not isinstance(ids, list) or not all(isinstance(i, int) for i in ids):
            return None, "acts_for must be a list of party ids."
        found = set(ProceedingParty.objects.filter(proceeding=proceeding, pk__in=ids).values_list("pk", flat=True))
        if found != set(ids):
            return None, "Lawyers can only act for parties of this case."
        acts_for = sorted(found)
    return acts_for, None


@api_view(["GET", "POST"])
def case_roles(request: Request, code: str) -> Response:
    """GET ?role=lawyer or ?exclude=lawyer. POST {party_id, role, title?, side?, connection?,
    acts_for?: [party ids], firm_id?, valid_from?, valid_to?, note?}."""
    proceeding = get_object_or_404(Proceeding, code=code)
    if request.method == "GET":
        qs = proceeding.case_roles.select_related("party", "firm")
        if role := request.query_params.get("role"):
            qs = qs.filter(role=role)
        if exclude := request.query_params.get("exclude"):
            qs = qs.exclude(role=exclude)
        rows = list(qs.prefetch_related("acts_for__party"))
        kept = kept_roles(pp for r in rows for pp in r.acts_for.all())
        return Response([role_payload(r, kept) for r in rows])
    data = request.data if isinstance(request.data, dict) else {}
    r = CaseRole(proceeding=proceeding)
    acts_for, err = _apply(r, data, proceeding)
    if err:
        return Response({"detail": err}, status=400)
    with transaction.atomic():
        r.save()
        if acts_for is not None:
            r.acts_for.set(acts_for)
    return Response(role_payload(r), status=201)


@api_view(["GET", "PATCH", "DELETE"])
def case_role_detail(request: Request, code: str, role_id: int) -> Response:
    r = get_object_or_404(CaseRole.objects.select_related("party", "firm", "proceeding"), pk=role_id, proceeding__code=code)
    if request.method == "DELETE":
        r.delete()
        return Response(status=204)
    if request.method == "PATCH":
        acts_for, err = _apply(r, request.data if isinstance(request.data, dict) else {}, r.proceeding)
        if err:
            return Response({"detail": err}, status=400)
        with transaction.atomic():
            r.save()
            if acts_for is not None:
                r.acts_for.set(acts_for)
    return Response(role_payload(r))


@api_view(["GET"])
def people_across_cases(request: Request) -> Response:
    """Everyone who is a person of any case, with their roles in each: ?q= (names and identifiers), ?case=<code>,
    ?role=, ?side=, ?kind=person|organization. Also the cases, roles and sides there are to choose from."""
    qp = request.query_params
    kind = qp.get("kind", "")
    if kind and kind not in Party.Kind.values:
        return Response({"detail": "Unknown kind."}, status=400)
    return Response(across.listing(q=(qp.get("q") or "").strip()[:100], case=qp.get("case", ""),
                                   role=qp.get("role", ""), side=qp.get("side", ""), kind=kind))
