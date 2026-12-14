"""People and organizations, across cases: find, create, edit, and their contact details,
addresses and links to each other. Case roles (parties, lawyers, witnesses) are elsewhere."""

from datetime import date

from django.db.models import Q
from django.shortcuts import get_object_or_404
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from . import parties as party_services
from .api import _clean_text
from .models import Party, PartyAddress, PartyIdentifier, PartyLink, Proceeding, merged_ids, merged_into


def _date(raw) -> tuple[date | None, str | None]:
    if raw in (None, ""):
        return None, None
    try:
        return date.fromisoformat(str(raw)), None
    except ValueError:
        return None, "Dates must look like 2026-12-07."


def _brief(p: Party) -> dict:
    return {"party_id": p.id, "name": p.name, "short_name": p.short_name, "kind": p.kind}


def identifier_payload(i: PartyIdentifier) -> dict:
    return {
        "id": i.id, "kind": i.kind, "kind_label": i.get_kind_display(), "value": i.value, "label": i.label,
        "is_contact": i.is_contact, "source": i.source, "verified": i.verified, "note": i.note,
    }


def address_payload(a: PartyAddress) -> dict:
    return {
        "id": a.id, "kind": a.kind, "kind_label": a.get_kind_display(),
        "proceeding": a.proceeding.code if a.proceeding_id else None,
        "line1": a.line1, "line2": a.line2, "city": a.city, "region": a.region,
        "postal_code": a.postal_code, "country": a.country,
        "valid_from": a.valid_from, "valid_to": a.valid_to, "source": a.source, "note": a.note,
    }


def link_payload(link: PartyLink, me: Party) -> dict:
    outgoing = link.from_party_id == me.id
    other = link.to_party if outgoing else link.from_party
    return {
        "id": link.id, "kind": link.kind, "kind_label": link.get_kind_display(),
        "direction": "out" if outgoing else "in", "other": _brief(other),
        "description": link.description, "valid_from": link.valid_from, "valid_to": link.valid_to, "note": link.note,
    }


def person_payload(p: Party, *, proceeding: Proceeding | None = None) -> dict:
    """A person or organization with everything recorded about them. With a proceeding, addresses
    for other cases are left out (general addresses and this case's are kept), and links to people
    who belong only to other cases are left out."""
    addresses = p.addresses.select_related("proceeding")
    if proceeding:
        addresses = addresses.filter(Q(proceeding__isnull=True) | Q(proceeding=proceeding))
    links = list(PartyLink.objects.filter(Q(from_party=p) | Q(to_party=p)).select_related("from_party", "to_party"))
    if proceeding:
        from . import case_people

        in_this_case = case_people.party_ids(proceeding)
        other_ids = {
            (link.to_party_id if link.from_party_id == p.id else link.from_party_id)
            for link in links
        }
        # Keep links to anyone in this case, or to standalone records (e.g. a firm/org not attached
        # to any proceeding yet), while hiding people who belong exclusively to other cases.
        candidates = other_ids - in_this_case
        external_only: set[int] = set()
        if candidates:
            for other_proc in Proceeding.objects.exclude(pk=proceeding.pk):
                external_only |= candidates & case_people.party_ids(other_proc)
                if external_only == candidates:
                    break
        if external_only:
            links = [
                link for link in links
                if (link.to_party_id if link.from_party_id == p.id else link.from_party_id) not in external_only
            ]
    return {
        **_brief(p),
        "merged_into": merged_into(p.id),
        "notes": p.notes,
        "identifiers": [identifier_payload(i) for i in p.identifiers.all()],
        "addresses": [address_payload(a) for a in addresses],
        "links": [link_payload(link, p) for link in links],
    }


def _proceeding_from(request: Request) -> Proceeding | None:
    code = request.query_params.get("proceeding") or (
        request.data.get("proceeding") if isinstance(request.data, dict) else None
    )
    return Proceeding.objects.filter(code=code).first() if code else None


@api_view(["GET", "POST"])
def people(request: Request) -> Response:
    """GET ?q=&proceeding=: people and organizations whose name, short name or an identifier contains q.
    POST {name, kind, short_name?, proceeding?, create_new?}: record one; a close name gets a 409."""
    if request.method == "GET":
        q = (request.query_params.get("q") or "").strip()[:100]
        qs = Party.objects.exclude(id__in=merged_ids())  # a merged record is found as the one it joined
        proc_code = (request.query_params.get("proceeding") or "").strip()
        if proc_code:
            from . import case_people

            proc = get_object_or_404(Proceeding, code=proc_code)
            qs = qs.filter(id__in=case_people.party_ids(proc))
        if q:
            qs = qs.filter(
                Q(name__icontains=q) | Q(short_name__icontains=q) | Q(identifiers__value__icontains=q)
            ).distinct()
        kind = request.query_params.get("kind")
        if kind in Party.Kind.values:
            qs = qs.filter(kind=kind)
        return Response([_brief(p) for p in qs.order_by("name")[:25]])

    data = request.data if isinstance(request.data, dict) else {}
    name, err = _clean_text(data, "name", required=True, max_length=200)
    if err:
        return Response({"detail": err}, status=400)
    short_name, err = _clean_text(data, "short_name", required=False, max_length=60)
    if err:
        return Response({"detail": err}, status=400)
    kind = data.get("kind") or Party.Kind.PERSON
    if kind not in Party.Kind.values:
        return Response({"detail": f"kind must be one of: {', '.join(Party.Kind.values)}."}, status=400)
    if data.get("create_new") is not True:
        proc = _proceeding_from(request)
        similar = party_services.similar_parties(name, kind=kind, proceeding=proc)
        if similar:
            return Response(
                {
                    "detail": "Someone with a similar name is already recorded.",
                    "code": "similar_parties",
                    "candidates": [{**_brief(p), "score": round(s, 2)} for p, s in similar],
                },
                status=409,
            )
    p = Party.objects.create(name=name, kind=kind, short_name=short_name or "")
    return Response(person_payload(p), status=201)


@api_view(["GET", "PATCH"])
def person_detail(request: Request, party_id: int) -> Response:
    p = get_object_or_404(Party, pk=party_id)
    if request.method == "PATCH":
        data = request.data if isinstance(request.data, dict) else {}
        fields = []
        for field, max_len, required in (("name", 200, True), ("short_name", 60, False), ("notes", 20000, False)):
            if field in data:
                val, err = _clean_text(data, field, required=required, max_length=max_len)
                if err:
                    return Response({"detail": err}, status=400)
                setattr(p, field, val or "")
                fields.append(field)
        if "kind" in data:
            if data["kind"] not in Party.Kind.values:
                return Response({"detail": "Unknown kind."}, status=400)
            p.kind = data["kind"]
            fields.append("kind")
        if fields:
            p.save(update_fields=fields)
            for pp in p.roles.select_related("proceeding"):
                party_services.refresh_title(pp.proceeding)
    return Response(person_payload(p, proceeding=_proceeding_from(request)))


# --- identifiers (contact details and other names) ------------------------------------------


def _apply_identifier(i: PartyIdentifier, data: dict) -> str | None:
    if "kind" in data:
        if data["kind"] not in PartyIdentifier.Kind.values:
            return "Unknown kind."
        i.kind = data["kind"]
    if "value" in data or not i.pk:
        val, err = _clean_text(data, "value", required=True, max_length=300)
        if err:
            return err
        i.value = val
    if "label" in data:
        if data["label"] not in PartyIdentifier.Label.values:
            return "Unknown label."
        i.label = data["label"]
    if "note" in data:
        val, err = _clean_text(data, "note", required=False, max_length=300)
        if err:
            return err
        i.note = val or ""
    for flag in ("is_contact", "verified"):
        if flag in data:
            if not isinstance(data[flag], bool):
                return f"{flag} must be true or false."
            setattr(i, flag, data[flag])
    return None


def _save_unique(obj) -> str | None:
    from django.db import IntegrityError, transaction

    try:
        with transaction.atomic():
            obj.save()
    except IntegrityError:
        return "That is already recorded for this person."
    return None


@api_view(["POST"])
def identifiers(request: Request, party_id: int) -> Response:
    p = get_object_or_404(Party, pk=party_id)
    data = request.data if isinstance(request.data, dict) else {}
    i = PartyIdentifier(party=p, kind=data.get("kind") or PartyIdentifier.Kind.EMAIL, is_contact=True)
    err = _apply_identifier(i, data) or _save_unique(i)
    if err:
        return Response({"detail": err}, status=400)
    return Response(identifier_payload(i), status=201)


@api_view(["PATCH", "DELETE"])
def identifier_detail(request: Request, party_id: int, identifier_id: int) -> Response:
    i = get_object_or_404(PartyIdentifier, pk=identifier_id, party_id=party_id)
    if request.method == "DELETE":
        i.delete()
        return Response(status=204)
    err = _apply_identifier(i, request.data if isinstance(request.data, dict) else {}) or _save_unique(i)
    if err:
        return Response({"detail": err}, status=400)
    return Response(identifier_payload(i))


# --- addresses ------------------------------------------------------------------------------

ADDRESS_TEXT = (
    ("line1", 200), ("line2", 200), ("city", 100), ("region", 100), ("postal_code", 20), ("country", 100),
    ("source", 200), ("note", 5000),
)


def _apply_address(a: PartyAddress, data: dict) -> str | None:
    if "kind" in data or not a.pk:
        if data.get("kind") not in PartyAddress.Kind.values:
            return f"kind must be one of: {', '.join(PartyAddress.Kind.values)}."
        a.kind = data["kind"]
    for field, max_len in ADDRESS_TEXT:
        if field in data:
            val, err = _clean_text(data, field, required=False, max_length=max_len)
            if err:
                return err
            setattr(a, field, val or "")
    for field in ("valid_from", "valid_to"):
        if field in data:
            val, err = _date(data[field])
            if err:
                return err
            setattr(a, field, val)
    if "proceeding" in data:
        code = data["proceeding"]
        a.proceeding = Proceeding.objects.filter(code=code).first() if code else None
        if code and a.proceeding is None:
            return "Unknown case."
    if not any(getattr(a, f) for f in ("line1", "line2", "city", "postal_code")):
        return "Enter at least a street, city or postal code."
    return None


@api_view(["POST"])
def addresses(request: Request, party_id: int) -> Response:
    p = get_object_or_404(Party, pk=party_id)
    a = PartyAddress(party=p)
    err = _apply_address(a, request.data if isinstance(request.data, dict) else {})
    if err:
        return Response({"detail": err}, status=400)
    a.save()
    return Response(address_payload(a), status=201)


@api_view(["PATCH", "DELETE"])
def address_detail(request: Request, party_id: int, address_id: int) -> Response:
    a = get_object_or_404(PartyAddress, pk=address_id, party_id=party_id)
    if request.method == "DELETE":
        a.delete()
        return Response(status=204)
    err = _apply_address(a, request.data if isinstance(request.data, dict) else {})
    if err:
        return Response({"detail": err}, status=400)
    a.save()
    return Response(address_payload(a))


# --- links between people and organizations -------------------------------------------------


def _apply_link(link: PartyLink, data: dict) -> str | None:
    if "kind" in data or not link.pk:
        if data.get("kind") not in PartyLink.Kind.values:
            return f"kind must be one of: {', '.join(PartyLink.Kind.values)}."
        link.kind = data["kind"]
    for field, max_len in (("description", 200), ("note", 5000)):
        if field in data:
            val, err = _clean_text(data, field, required=False, max_length=max_len)
            if err:
                return err
            setattr(link, field, val or "")
    for field in ("valid_from", "valid_to"):
        if field in data:
            val, err = _date(data[field])
            if err:
                return err
            setattr(link, field, val)
    return None


@api_view(["POST"])
def links(request: Request, party_id: int) -> Response:
    """POST {other_party_id, kind, direction: "out" | "in", …}. "out": this person is <kind> the other
    (director of Acme); "in": the other is <kind> this one."""
    me = get_object_or_404(Party, pk=party_id)
    data = request.data if isinstance(request.data, dict) else {}
    other = Party.objects.filter(pk=data.get("other_party_id")).first()
    if other is None:
        return Response({"detail": "Choose the other person or organization."}, status=400)
    if other.pk == me.pk:
        return Response({"detail": "A link needs two different people or organizations."}, status=400)
    outgoing = data.get("direction", "out") == "out"
    link = PartyLink(from_party=me if outgoing else other, to_party=other if outgoing else me)
    err = _apply_link(link, data)
    if err:
        return Response({"detail": err}, status=400)
    link.save()
    return Response(link_payload(link, me), status=201)


@api_view(["PATCH", "DELETE"])
def link_detail(request: Request, party_id: int, link_id: int) -> Response:
    me = get_object_or_404(Party, pk=party_id)
    link = get_object_or_404(PartyLink.objects.filter(Q(from_party=me) | Q(to_party=me)), pk=link_id)
    if request.method == "DELETE":
        link.delete()
        return Response(status=204)
    err = _apply_link(link, request.data if isinstance(request.data, dict) else {})
    if err:
        return Response({"detail": err}, status=400)
    link.save()
    return Response(link_payload(link, me))
