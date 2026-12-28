"""Relief sought in a case: list, add, edit, link to claims, choose parties, reorder, delete."""

from decimal import Decimal, InvalidOperation

from django.shortcuts import get_object_or_404
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding

from . import services
from .models import ReliefSought

TEXT_LIMITS = {"wording": 5000, "notes": 5000, "calculation": 10000}


def _read(data: dict, *, creating: bool) -> tuple[dict, list[str] | None, str | None]:
    """Fields to save, claim IDs to link (None = leave as is), and an error."""
    fields: dict = {}
    for name, limit in TEXT_LIMITS.items():
        if name not in data:
            continue
        value = data[name]
        if not isinstance(value, str):
            return {}, None, f"{name} must be text."
        value = value.strip()
        if len(value) > limit:
            return {}, None, f"{name} must be at most {limit} characters."
        fields[name] = value
    if creating and not fields.get("wording"):
        return {}, None, "Write the relief as it should read in the pleading."
    if "wording" in fields and not fields["wording"]:
        return {}, None, "The wording can't be empty."
    for name, choices in (("kind", ReliefSought.Kind.values), ("status", ReliefSought.Status.values)):
        if name in data:
            if data[name] not in choices:
                return {}, None, f"Unknown {name}."
            fields[name] = data[name]
    if "amount" in data:
        raw = data["amount"]
        if raw in (None, ""):
            fields["amount"] = None
        else:
            try:
                amount = Decimal(str(raw))
            except InvalidOperation:
                return {}, None, "The amount must be a number."
            if not amount.is_finite() or amount < 0 or amount >= Decimal("1e12"):
                return {}, None, "The amount must be zero or more."
            fields["amount"] = amount.quantize(Decimal("0.01"))
    if "currency" in data:
        cur = data["currency"]
        if not isinstance(cur, str) or not (cur == "" or (len(cur) == 3 and cur.isalpha())):
            return {}, None, "The currency must be a three-letter code, e.g. CAD."
        fields["currency"] = cur.upper()
    claims = data.get("claims")
    if claims is not None and (not isinstance(claims, list) or not all(isinstance(c, str) for c in claims)):
        return {}, None, "claims must be a list of claim IDs."
    return fields, claims, None


@api_view(["GET", "POST"])
def relief_list(request: Request, code: str) -> Response:
    """GET: relief in pleading order (?claim=A1 for one claim's relief; ?scope=general|linked).
    POST {wording, kind?, amount?, currency?, status?, notes?, calculation?, claims?}: a new item with the next R-number."""
    proceeding = get_object_or_404(Proceeding, code=code)
    if request.method == "POST":
        data = request.data if isinstance(request.data, dict) else {}
        fields, claims, err = _read(data, creating=True)
        if err:
            return Response({"detail": err}, status=400)
        try:
            item = services.create_relief(proceeding, fields, claims or [])
        except services.ReliefError as exc:
            return Response({"detail": str(exc)}, status=400)
        return Response(services.relief_payload(item), status=201)
    qs = ReliefSought.objects.filter(proceeding=proceeding)
    if claim := request.query_params.get("claim"):
        qs = qs.filter(claim_links__claim__local_id=claim)
    scope = request.query_params.get("scope")
    if scope == "general":
        qs = qs.filter(claim_links__isnull=True)
    elif scope == "linked":
        qs = qs.filter(claim_links__isnull=False)
    return Response([services.relief_payload(r) for r in qs.distinct()])


def _item(code: str, local_id: str) -> ReliefSought:
    return get_object_or_404(ReliefSought.objects.select_related("proceeding"), proceeding__code=code, local_id=local_id)


@api_view(["GET", "PATCH", "DELETE"])
def relief_detail(request: Request, code: str, local_id: str) -> Response:
    item = _item(code, local_id)
    if request.method == "DELETE":
        try:
            services.delete_relief(item)
        except services.ReliefError as exc:
            return Response({"detail": str(exc)}, status=409)
        return Response(status=204)
    if request.method == "PATCH":
        data = request.data if isinstance(request.data, dict) else {}
        fields, claims, err = _read(data, creating=False)
        if err:
            return Response({"detail": err}, status=400)
        try:
            services.update_relief(item, fields, claims)
        except services.ReliefError as exc:
            return Response({"detail": str(exc)}, status=400)
        item.refresh_from_db()
    return Response(services.relief_payload(item))


def _ids(raw) -> list[int] | None:
    if isinstance(raw, list) and all(isinstance(x, int) and not isinstance(x, bool) for x in raw):
        return raw
    return None


@api_view(["PUT"])
def relief_parties(request: Request, code: str, local_id: str) -> Response:
    """PUT {relation: sought_by|against, party_ids, group_ids, joinder?}: replace one side."""
    item = _item(code, local_id)
    data = request.data if isinstance(request.data, dict) else {}
    party_ids, group_ids = _ids(data.get("party_ids", [])), _ids(data.get("group_ids", []))
    if party_ids is None or group_ids is None:
        return Response({"detail": "party_ids and group_ids must be lists of IDs."}, status=400)
    try:
        services.set_side(
            item, str(data.get("relation", "")), party_ids=party_ids, group_ids=group_ids, joinder=data.get("joinder")
        )
    except services.ReliefError as exc:
        return Response({"detail": str(exc)}, status=400)
    item.refresh_from_db()
    return Response(services.relief_payload(item))


@api_view(["POST"])
def relief_reorder(request: Request, code: str) -> Response:
    """POST {order: ["R2", "R1", …]}: the new pleading order. R-numbers don't change."""
    proceeding = get_object_or_404(Proceeding, code=code)
    data = request.data if isinstance(request.data, dict) else {}
    order = data.get("order")
    if not isinstance(order, list) or not all(isinstance(x, str) for x in order):
        return Response({"detail": "order must be a list of relief IDs."}, status=400)
    try:
        services.reorder(proceeding, order)
    except services.ReliefError as exc:
        return Response({"detail": str(exc)}, status=400)
    return Response([services.relief_payload(r) for r in ReliefSought.objects.filter(proceeding=proceeding)])
