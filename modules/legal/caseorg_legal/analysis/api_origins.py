"""Source-origin review and review impact.

Routes (under ``/api/proceedings/<code>/analysis/``):

- ``GET source-origins`` -> ``OriginsResponse`` (groups with visible members only, candidates);
  ``POST source-origins`` ``{label, basis?, review_status?, item_ids: [>=1], candidate?}`` -> 201 group;
- ``GET/PATCH/DELETE source-origins/<local_id>`` (PATCH ``{revision, label?, basis?, review_status?}``);
- ``POST source-origins/<local_id>/members`` ``{item_id, note?, revision?}`` -> 201 group;
- ``DELETE source-origin-members/<id>`` -> 200 group (so the client keeps its revision);
- ``GET impact?prop=<local id> | use=<id> | inference=<local id>`` -> ``ImpactResponse`` (read-only).

An item may be in only one REVIEWED group per proceeding (409 ``already_grouped`` naming the group).
Items must be visible in the proceeding; unknown, foreign or hidden ids answer the generic 404.
Every write bumps the group's revision; a stale revision answers 409 ``stale_revision``.
"""

from django.db import transaction
from django.views.decorators.cache import never_cache
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding

from .models import SourceOriginGroup, SourceOriginMember
from .services import origins as origin_services
from .services.common import AnalysisError, bump, check_revision, next_local_id

NOT_FOUND = "No such record in this proceeding."
STATUS = SourceOriginGroup.ReviewStatus


class GroupIn(serializers.Serializer):
    label = serializers.CharField(max_length=300)
    basis = serializers.CharField(max_length=10000, required=False, allow_blank=True)
    review_status = serializers.ChoiceField(STATUS.choices, required=False)
    item_ids = serializers.ListField(child=serializers.IntegerField(min_value=1), min_length=1, max_length=200)
    candidate = serializers.CharField(max_length=80, required=False)


class GroupUpdateIn(serializers.Serializer):
    revision = serializers.IntegerField(min_value=1, required=False)
    label = serializers.CharField(max_length=300, required=False)
    basis = serializers.CharField(max_length=10000, required=False, allow_blank=True)
    review_status = serializers.ChoiceField(STATUS.choices, required=False)


class MemberIn(serializers.Serializer):
    item_id = serializers.IntegerField(min_value=1)
    note = serializers.CharField(max_length=300, required=False, allow_blank=True)
    revision = serializers.IntegerField(min_value=1, required=False)


def _not_found() -> Response:
    return Response({"detail": NOT_FOUND}, status=404)


def _error(exc: AnalysisError) -> Response:
    if exc.status == 404:
        return _not_found()
    return Response({"detail": str(exc), "code": exc.code}, status=exc.status)


def _invalid(form) -> Response:
    return Response({"detail": "Check the fields marked.", "code": "invalid", "errors": form.errors}, status=400)


def _occurrences(proceeding, sc) -> dict[int, int]:
    from caseorg_legal.arguments.services import visible_uses

    out: dict[int, int] = {}
    for u in visible_uses(proceeding):
        item_id = u.anchor.version.evidence_item_id if u.anchor_id else u.evidence_item_id
        out[item_id] = out.get(item_id, 0) + 1
    return out


def _group_payload(index, group, occurrences) -> dict:
    return {
        "id": group.id,
        "local_id": group.local_id,
        "label": group.label,
        "basis": group.basis,
        "review_status": group.review_status,
        "review_label": group.get_review_status_display(),
        "revision": group.revision,
        "members": [
            {"id": m.id, "item": origin_services.item_ref(m.evidence_item), "note": m.note,
             "occurrences": occurrences.get(m.evidence_item_id, 0)}
            for m in index.visible_members[group.id]
        ],
    }


def _one_group(proceeding, group_id) -> dict:
    origin_services.forget(proceeding)
    index = origin_services.OriginIndex.for_request(proceeding)
    group = next(g for g in index.groups if g.id == group_id)
    return _group_payload(index, group, _occurrences(proceeding, index.sc))


def _visible_items(proceeding, item_ids):
    from caseorg_legal.arguments.sources import SourceScope
    from caseorg_core.documents.models import EvidenceItem

    sc = SourceScope(proceeding)
    if not all(sc.item_visible(i) for i in item_ids):
        raise AnalysisError(NOT_FOUND, 404, "not_found")
    items = {i.id: i for i in EvidenceItem.objects.filter(id__in=item_ids)}
    return [items[i] for i in dict.fromkeys(item_ids)], sc


def _check_reviewed(proceeding, group, item_ids, sc) -> None:
    """An item may be in only one reviewed group of this proceeding."""
    clash = (
        SourceOriginMember.objects.filter(
            group__proceeding=proceeding, group__review_status=STATUS.REVIEWED, evidence_item_id__in=item_ids
        )
        .select_related("group", "evidence_item")
        .order_by("group_id", "id")
    )
    if group is not None:
        clash = clash.exclude(group=group)
    row = clash.first()
    if row is not None:
        who = row.evidence_item.label if sc.item_visible(row.evidence_item_id) else "One of these items"
        raise AnalysisError(
            f"{who} is already in reviewed group {row.group.local_id}. An item can be in one reviewed "
            "origin group only; change that group first.", 409, "already_grouped",
        )


def _group_of(proceeding, local_id) -> SourceOriginGroup:
    group = SourceOriginGroup.objects.select_for_update().filter(proceeding=proceeding, local_id=local_id).first()
    if group is None:
        raise AnalysisError(NOT_FOUND, 404, "not_found")
    return group


@never_cache
@api_view(["GET", "POST"])
def origins(request, code):
    proceeding = Proceeding.objects.filter(code=code).first()
    if proceeding is None:
        return _not_found()
    if request.method == "GET":
        index = origin_services.OriginIndex.for_request(proceeding)
        occ = _occurrences(proceeding, index.sc)
        body = {
            "groups": [_group_payload(index, g, occ) for g in sorted(index.groups, key=lambda g: g.id)],
            "candidates": index.candidates(),
        }
        if index.truncated:
            body["truncated"] = True
        return Response(body)

    form = GroupIn(data=request.data)
    if not form.is_valid():
        return _invalid(form)
    data = form.validated_data
    try:
        with transaction.atomic():
            items, sc = _visible_items(proceeding, data["item_ids"])
            if key := data.get("candidate"):
                candidate = next((c for c in origin_services.candidates(proceeding) if c["key"] == key), None)
                if (not candidate or candidate["group"]
                        or {i["id"] for i in candidate["items"]} != {item.id for item in items}):
                    raise AnalysisError("The common-origin lead changed. Review the available sources again.",
                                        409, "reference_changed")
            status = data.get("review_status", STATUS.PROPOSED)
            if status == STATUS.REVIEWED:
                _check_reviewed(proceeding, None, [i.id for i in items], sc)
            existing = list(SourceOriginGroup.objects.select_for_update().filter(proceeding=proceeding)
                            .values_list("local_id", flat=True))
            group = SourceOriginGroup.objects.create(
                proceeding=proceeding, local_id=next_local_id(existing, "SO", proceeding=proceeding), label=data["label"].strip(),
                basis=data.get("basis", ""), review_status=status, created_by=request.user,
            )
            for item in items:
                SourceOriginMember.objects.create(group=group, evidence_item=item)
    except AnalysisError as exc:
        return _error(exc)
    return Response(_one_group(proceeding, group.id), status=201)


@api_view(["GET", "PATCH", "DELETE"])
def origin_detail(request, code, local_id):
    proceeding = Proceeding.objects.filter(code=code).first()
    if proceeding is None:
        return _not_found()
    if request.method == "GET":
        group = SourceOriginGroup.objects.filter(proceeding=proceeding, local_id=local_id).first()
        if group is None:
            return _not_found()
        return Response(_one_group(proceeding, group.id))
    try:
        with transaction.atomic():
            group = _group_of(proceeding, local_id)
            if request.method == "DELETE":
                group.delete()  # members cascade; items, uses and acquisitions are untouched
                return Response(status=204)
            form = GroupUpdateIn(data=request.data)
            if not form.is_valid():
                return _invalid(form)
            data = form.validated_data
            check_revision(group, data.get("revision"))
            if "label" in data:
                if not data["label"].strip():
                    raise AnalysisError("Give the group a label.")
                group.label = data["label"].strip()
            if "basis" in data:
                group.basis = data["basis"]
            if "review_status" in data and data["review_status"] != group.review_status:
                if data["review_status"] == STATUS.REVIEWED:
                    from caseorg_legal.arguments.sources import SourceScope

                    _check_reviewed(proceeding, group, list(group.members.values_list("evidence_item_id", flat=True)),
                                    SourceScope(proceeding))
                group.review_status = data["review_status"]
            bump(group)
            group.save()
    except AnalysisError as exc:
        return _error(exc)
    return Response(_one_group(proceeding, group.id))


@api_view(["POST"])
def origin_members(request, code, local_id):
    proceeding = Proceeding.objects.filter(code=code).first()
    if proceeding is None:
        return _not_found()
    form = MemberIn(data=request.data)
    if not form.is_valid():
        return _invalid(form)
    data = form.validated_data
    try:
        with transaction.atomic():
            group = _group_of(proceeding, local_id)
            if data.get("revision") is not None:
                check_revision(group, data["revision"])
            items, sc = _visible_items(proceeding, [data["item_id"]])
            if group.members.filter(evidence_item=items[0]).exists():
                raise AnalysisError(f"{items[0].label} is already in {group.local_id}.", 409, "duplicate")
            if group.review_status == STATUS.REVIEWED:
                _check_reviewed(proceeding, group, [items[0].id], sc)
            SourceOriginMember.objects.create(group=group, evidence_item=items[0], note=data.get("note", ""))
            bump(group)
            group.save(update_fields=["revision", "updated_at"])
    except AnalysisError as exc:
        return _error(exc)
    return Response(_one_group(proceeding, group.id), status=201)


@api_view(["DELETE"])
def member_detail(request, code, member_id):
    proceeding = Proceeding.objects.filter(code=code).first()
    if proceeding is None:
        return _not_found()
    from caseorg_legal.arguments.sources import SourceScope

    with transaction.atomic():
        member = (SourceOriginMember.objects.select_related("group")
                  .filter(id=member_id, group__proceeding=proceeding).first())
        # A hidden member is not addressable here either.
        if member is None or not SourceScope(proceeding).item_visible(member.evidence_item_id):
            return _not_found()
        group = SourceOriginGroup.objects.select_for_update().get(pk=member.group_id)
        member.delete()
        bump(group)
        group.save(update_fields=["revision", "updated_at"])
    return Response(_one_group(proceeding, group.id))


@api_view(["GET"])
def impact(request, code):
    from .services import impact as impact_services

    proceeding = Proceeding.objects.filter(code=code).first()
    if proceeding is None:
        return _not_found()
    named = [k for k in ("prop", "use", "inference") if request.query_params.get(k)]
    if len(named) != 1:
        return Response({"detail": "Choose one of prop, use or inference.", "code": "invalid"}, status=400)
    try:
        return Response(impact_services.impact(proceeding, named[0], request.query_params[named[0]]))
    except AnalysisError as exc:
        return _error(exc)
