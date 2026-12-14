"""Read the names and dates a scan found, grouped for review, and the names ruled out for people of a case.

Every job view gets its job through ``api_documents._job`` (scope and policy checks, 404 when any source is not
visible) and answers only for name-and-date scans. Group keys for shared names are hashes, so no written name is
ever part of a URL or query string.
"""

from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.response import Response

from caseorg_core.ai.services.identifier_candidates import scan_identifiers
from caseorg_core.cases import case_people, name_rejections as rejections
from caseorg_core.cases.merge_models import active_merges
from caseorg_core.cases.models import Party, Proceeding

from .api_documents import _job
from .services.mention_listing import STATUS_FILTERS, Filters, Listing, snippet
from .services import mail_participants, mention_scan

PRIVATE = {"Cache-Control": "private, no-store"}
ID = {"min_value": 0, "max_value": 2**63 - 1}
GROUP = r"^(p[1-9][0-9]{0,18}|s[0-9a-f]{8}|x|d|da|u)$"


class RowQuery(serializers.Serializer):
    group = serializers.RegexField(GROUP, required=False)
    status = serializers.ChoiceField(list(STATUS_FILTERS), default="pending")
    kind = serializers.ChoiceField(["name", "date", "unread"], required=False)
    source = serializers.IntegerField(min_value=1, max_value=ID["max_value"], required=False)
    cursor = serializers.IntegerField(default=0, **ID)


class NextQuery(serializers.Serializer):
    after = serializers.IntegerField(default=0, **ID)
    group = serializers.RegexField(GROUP, required=False)
    source = serializers.IntegerField(min_value=1, max_value=ID["max_value"], required=False)


class IdentifierQuery(serializers.Serializer):
    source = serializers.IntegerField(min_value=1, max_value=ID["max_value"])
    after = serializers.IntegerField(default=0, **ID)


def _mention_job(request, code, pk):
    job, items = _job(request, code, pk)
    if any(item.operation != "mentions" for item in items):
        raise Http404
    return Listing(job, items)


def _query(form_class, request):
    form = form_class(data=request.query_params)
    form.is_valid(raise_exception=True)
    return form.validated_data


@api_view(["GET"])
def groups(request, code, pk):
    listing = _mention_job(request, code, pk)
    return Response({"groups": listing.groups()}, headers=PRIVATE)


@api_view(["GET"])
def mentions(request, code, pk):
    listing = _mention_job(request, code, pk)
    rows, after = listing.page(Filters(**_query(RowQuery, request)))
    return Response({"rows": rows, "next": after}, headers=PRIVATE)


@api_view(["GET"])
def next_mention(request, code, pk):
    listing = _mention_job(request, code, pk)
    found = listing.next_pending(**_query(NextQuery, request))
    if found is None:
        # DRF renders None as an empty body; the client expects JSON null when nothing is left.
        return JsonResponse(None, safe=False, headers=PRIVATE)
    return Response(found, headers=PRIVATE)


@api_view(["GET"])
def identifiers(request, code, pk):
    """Scan one already-processed block, without saving candidates or accepting client text."""
    job, items = _job(request, code, pk)
    if any(item.operation != "mentions" for item in items):
        raise Http404
    query = _query(IdentifierQuery, request)
    item = next((item for item in items if item.pk == query["source"]), None)
    if not item or item.state != "completed" or not item.run_id or item.run.version_id != item.version_id:
        raise Http404
    version = item.version
    participants = mail_participants.preview(job.proceeding, version) if query["after"] == 0 else None
    payload = {"block": None, "candidates": [], "refused": "", "next": None, "participants": participants}
    blocks = mention_scan.blocks(item).filter(order__gt=query["after"], order__lte=item.cursor).order_by("order")
    block = blocks.first()
    if block is None:
        return Response(payload, headers=PRIVATE)
    payload["block"] = {"label": version.evidence_item.label, "version": version.number, "page": block.page,
                        "block_key": block.block_key, "order": block.order}
    if blocks.filter(order__gt=block.order).exists():
        payload["next"] = block.order
    if mention_scan._locator(block) is None:
        payload["refused"] = "no_locator"
    else:
        result = scan_identifiers(block.text)
        payload["candidates"] = [{"kind": c.kind, "written": c.written, "start": c.start, "end": c.end,
                                  "snippet": snippet(block.text, c.start, c.end)} for c in result.candidates]
        payload["refused"] = result.refused
    return Response(payload, headers=PRIVATE)


@api_view(["GET"])
def name_rejections(request, code):
    """Names ruled out for people still in this case. The name is shown here, in the case's own panel only."""
    proceeding = get_object_or_404(Proceeding, code=code)
    if not request.user.is_active:
        raise Http404
    merges = dict(active_merges().values_list("merged_id", "kept_id"))
    members = case_people.party_ids(proceeding)
    found = [(r, rejections.resolve(r.party_id, merges)) for r in rejections.active(proceeding)]
    found = [(r, person) for r, person in found if person in members]
    names = dict(Party.objects.filter(pk__in={p for _, p in found}).values_list("id", "name")) if found else {}
    return Response([{"id": r.pk, "person": {"id": person, "name": names.get(person, "")}, "name": r.term,
                      "origin": r.origin, "reviewer": r.reviewer, "created": r.created_at} for r, person in found],
                    headers=PRIVATE)
