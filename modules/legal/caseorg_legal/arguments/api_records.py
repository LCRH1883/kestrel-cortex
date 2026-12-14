"""Scoped manual links and direct destinations for any supported case record."""

from itertools import islice

from django.db import transaction
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404
from rest_framework.decorators import api_view
from rest_framework.exceptions import ValidationError
from rest_framework.response import Response

from caseorg_core import audit
from caseorg_core.audit import actions
from caseorg_core.cases.models import Proceeding
from caseorg_core.chats.models import ChatReviewLink
from caseorg_core.sync.identity import pk_for_uuid, uuid_for

from .chat_records import copies
from .models import RecordLink
from .records import KINDS, Catalog
from .relationships import related


def endpoints(catalog, kind, obj):
    if kind == "review":
        yield from obj.record_links.values_list("target_kind", "target_uuid")
        return
    uid = uuid_for(obj)
    if not uid:
        return
    private = ChatReviewLink.objects.filter(review__in=catalog.query("review"), target_kind=kind, target_uuid=uid)
    for review_id in private.values_list("review_id", flat=True):
        yield "review", review_id
    pairs = catalog.case.record_links.filter(
        Q(first_kind=kind, first_uuid=uid) | Q(second_kind=kind, second_uuid=uid))
    for link in pairs:
        if (link.first_kind, link.first_uuid) == (kind, uid):
            yield link.second_kind, link.second_uuid
        else:
            yield link.first_kind, link.first_uuid


def manual_links(catalog, kind, obj):
    for other, identifier in endpoints(catalog, kind, obj):
        if other not in KINDS:
            continue
        qs = catalog.query(other)
        pk = identifier if other == "review" else pk_for_uuid(qs.model, identifier)
        target = qs.filter(pk=pk).first() if pk else None
        if target and catalog.allowed(other, target):
            yield {**catalog.destination(other, target), "manual": True}


def private_change(method, review, kind, target):
    uid = uuid_for(target)
    if kind == "review" or not uid:
        raise ValidationError("Choose a saved case record.")
    # Never write a private import identifier to the shared activity log or sync outbox.
    qs = ChatReviewLink.objects
    pair = dict(review=review, target_kind=kind, target_uuid=uid)
    if method == "DELETE":
        return {"changed": bool(qs.filter(**pair).delete()[0])}
    return {"changed": qs.get_or_create(**pair)[1]}


@transaction.atomic
def change(request, catalog, kind, obj):
    if not isinstance(request.data, dict):
        raise ValidationError("Choose a record.")
    other, target = catalog.resolve(request.data.get("target"))
    if kind == "review":
        return private_change(request.method, obj, other, target)
    if other == "review":
        return private_change(request.method, target, kind, obj)
    first, second = (kind, uuid_for(obj)), (other, uuid_for(target))
    if not first[1] or not second[1]:
        raise ValidationError("This record has no sync identity yet. Refresh and try again.")
    if first[1] == second[1]:
        raise ValidationError("Choose a different record.")
    (a, x), (b, y) = sorted([first, second])
    pair = dict(proceeding=catalog.case, first_kind=a, first_uuid=x, second_kind=b, second_uuid=y)
    if request.method == "DELETE":
        count, _ = RecordLink.objects.filter(**pair).delete()
        changed, action = bool(count), actions.RECORD_UNLINKED
    else:
        _, changed = RecordLink.objects.get_or_create(**pair, defaults={"created_by": request.user})
        action = actions.RECORD_LINKED
    if changed:
        audit.record(request.user, action, proceeding=catalog.case, target=obj,
                     detail={"kind": kind, "other_kind": other, "other": str(second[1])})
    return {"changed": changed}


@api_view(["GET", "POST", "DELETE"])
def links(request, code):
    catalog = Catalog(get_object_or_404(Proceeding, code=code), request.user)
    kind, obj = catalog.resolve(request.query_params.get("source"))
    if request.method != "GET":
        result = change(request, catalog, kind, obj)
    elif "generation" in request.query_params:
        if kind != "chat":
            raise Http404
        try:
            version = int(request.query_params["version"])
            generation = int(request.query_params["generation"])
        except (KeyError, ValueError):
            raise Http404 from None
        if not 0 < version < 2**31 or not 0 < generation < 2**31:
            raise Http404
        result = copies(catalog, obj, version, generation)
    elif "kind" in request.query_params:
        target = request.query_params["kind"]
        if target not in KINDS:
            raise Http404
        options = catalog.search(target, request.query_params.get("q", "").strip()[:150])
        selected = catalog.destination(kind, obj)["key"]
        result = list(islice((d for d in options if d["key"] != selected), 31))
    else:
        result = {
            "source": catalog.destination(kind, obj),
            "kinds": {k: v.group for k, v in KINDS.items() if k != kind or k not in ("case", "review")},
            "links": [*related(catalog, kind, obj), *manual_links(catalog, kind, obj)],
        }
    return Response(result, headers={"Cache-Control": "private, no-store"})
