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
from caseorg_core.cases.merge_models import kept_id, with_merged
from caseorg_core.cases.models import Proceeding
from caseorg_core.chats.models import ChatReviewLink
from caseorg_core.sync.identity import pk_for_uuid, uuid_for, uuid_for_pk

from .chat_records import copies
from .models import RecordLink
from .records import KINDS, Catalog
from .relationships import related


def identities(kind, obj):
    """What a stored link may name this record by. A link is not a reference a merge moves, so a person's may still name
    a record merged into theirs."""
    pks = with_merged([obj.pk]) if kind == "person" else [obj.pk]
    return [uid for pk in pks if (uid := uuid_for_pk(type(obj), pk))]


def endpoints(catalog, kind, obj):
    if kind == "review":
        yield from obj.record_links.values_list("target_kind", "target_uuid")
        return
    own = identities(kind, obj)
    if not own:
        return
    private = ChatReviewLink.objects.filter(review__in=catalog.query("review"), target_kind=kind,
                                            target_uuid__in=own)
    for review_id in private.values_list("review_id", flat=True):
        yield "review", review_id
    pairs = catalog.case.record_links.filter(
        Q(first_kind=kind, first_uuid__in=own) | Q(second_kind=kind, second_uuid__in=own))
    for link in pairs:
        if link.first_kind == kind and link.first_uuid in own:
            yield link.second_kind, link.second_uuid
        else:
            yield link.first_kind, link.first_uuid


def manual_links(catalog, kind, obj):
    seen = {(kind, obj.pk)}
    for other, identifier in endpoints(catalog, kind, obj):
        if other not in KINDS:
            continue
        qs = catalog.query(other)
        pk = identifier if other == "review" else pk_for_uuid(qs.model, identifier)
        if pk and other == "person":
            pk = kept_id(pk)
        if (other, pk) in seen:
            continue
        seen.add((other, pk))
        target = qs.filter(pk=pk).first() if pk else None
        if target and catalog.allowed(other, target):
            yield {**catalog.destination(other, target), "manual": True}


def private_change(method, review, kind, target):
    uid = uuid_for(target)
    if kind == "review" or not uid:
        raise ValidationError("Choose a saved case record.")
    # Never write a private import identifier to the shared activity log or sync outbox.
    qs = ChatReviewLink.objects
    stored = qs.filter(review=review, target_kind=kind, target_uuid__in=identities(kind, target))
    if method == "DELETE":
        return {"changed": bool(stored.delete()[0])}
    return {"changed": not stored.exists() and qs.get_or_create(
        review=review, target_kind=kind, target_uuid=uid)[1]}


@transaction.atomic
def set_link(user, case, first, second, *, linked: bool) -> bool:
    """Link or unlink two resolved records, each given as (kind, object). True when something changed."""
    (kind, obj), (other, target) = first, second
    ends = (kind, uuid_for(obj)), (other, uuid_for(target))
    if not ends[0][1] or not ends[1][1]:
        raise ValidationError("This record has no sync identity yet. Refresh and try again.")
    if ends[0][1] == ends[1][1]:
        raise ValidationError("Choose a different record.")
    (a, x), (b, y) = sorted(ends)
    pair = dict(proceeding=case, first_kind=a, first_uuid=x, second_kind=b, second_uuid=y)
    one, two = identities(kind, obj), identities(other, target)
    stored = RecordLink.objects.filter(proceeding=case).filter(
        Q(first_kind=kind, first_uuid__in=one, second_kind=other, second_uuid__in=two)
        | Q(first_kind=other, first_uuid__in=two, second_kind=kind, second_uuid__in=one))
    if linked:
        changed = not stored.exists() and RecordLink.objects.get_or_create(**pair, defaults={"created_by": user})[1]
        action = actions.RECORD_LINKED
    else:
        changed, action = bool(stored.delete()[0]), actions.RECORD_UNLINKED
    if changed:
        audit.record(user, action, proceeding=case, target=obj,
                     detail={"kind": kind, "other_kind": other, "other": str(ends[1][1])})
    return changed


def change(request, catalog, kind, obj):
    if not isinstance(request.data, dict):
        raise ValidationError("Choose a record.")
    other, target = catalog.resolve(request.data.get("target"))
    if kind == "review":
        return private_change(request.method, obj, other, target)
    if other == "review":
        return private_change(request.method, target, kind, obj)
    linked = request.method != "DELETE"
    return {"changed": set_link(request.user, catalog.case, (kind, obj), (other, target), linked=linked)}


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
