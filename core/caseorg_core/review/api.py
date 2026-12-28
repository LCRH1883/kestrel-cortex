"""Evidence Inbox, Processing Centre and review API (private reviewer views).

The inbox and processing lists are the single local user's private intake
workspace: they list every acquisition, assigned or not. Nothing here is
proceeding-scoped case work; case views keep going through documents.scope.
`GET /items/{label}/review?proceeding=C2` narrows the review history to what
belongs to that proceeding (used by the evidence drawer).
"""

from __future__ import annotations

from django.db.models import Prefetch, ProtectedError, Q
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import scope
from caseorg_core.documents.models import EvidenceItem, UseGrant

from . import policy, services
from .grants import change_json, latest_change
from .models import ItemTag, Restriction, Tag

# Moved to modules of their own; still imported from here.
from .api_common import TRUE, _flag, _user  # noqa: F401
from .api_processing import (  # noqa: F401
    JOB_STATUS,
    JOB_STATUS_LABEL,
    RETRYABLE,
    _latest_runs,
    _run_brief,
    processing_jobs,
    processing_retry,
)
from .api_inbox import (  # noqa: F401
    REQUEST_ID_RE,
    AssignForm,
    BulkForm,
    InboxImportForm,
    StatusForm,
    _assignment,
    _do_assign,
    _inbox_queryset,
    _inbox_rows,
    inbox,
    inbox_assign,
    inbox_bulk,
    inbox_import,
    inbox_status,
)
from .api_decisions import (  # noqa: F401
    AmbiguousItem,
    AssessmentForm,
    DecisionForm,
    ItemLocator,
    RestrictionForm,
    _assessment_json,
    _decision_json,
    _is_current,
    _item,
    _locate,
    _proceeding_for,
    _restriction_json,
    _version,
    privilege_assessments,
    restriction_lift,
    restrictions,
    review_decisions,
)


# ---------------------------------------------------------------- item review (private)


@api_view(["GET"])
def item_review(request: Request, label: str) -> Response:
    """Private reviewer view of one item: decisions, privilege, restrictions, tags, family.
    ?proceeding=C2 limits it to that proceeding (and 404s if the item is not there)."""
    code = request.query_params.get("proceeding")
    item = _locate(request.query_params, label, proceeding_code=code)
    proceeding = None
    if code:
        proceeding = get_object_or_404(Proceeding, code=code)
        scope.item_or_404(proceeding, label, review_mode=True)

    def in_scope(qs):
        return qs.filter(Q(proceeding__isnull=True) | Q(proceeding=proceeding)) if proceeding else qs

    acquisitions = item.acquisitions.select_related("origin_proceeding").prefetch_related(
        Prefetch("grants", queryset=UseGrant.objects.select_related("proceeding"))
    )
    if proceeding:
        acquisitions = acquisitions.filter(id__in=scope.visible_acquisitions(proceeding, review_mode=True))

    decisions = in_scope(item.review_decisions.select_related("version", "proceeding", "reviewer"))
    assessments = in_scope(
        item.privilege_assessments.select_related("version", "proceeding", "reviewer")
    )
    restr = Restriction.objects.filter(
        Q(item=item) | Q(acquisition__evidence_item=item)
    ).select_related("item", "acquisition__evidence_item", "created_by", "lifted_by").prefetch_related("proceedings")
    if proceeding:
        restr = restr.filter(Q(proceedings=None) | Q(proceedings=proceeding)).distinct()
    tags = in_scope(item.item_tags.select_related("tag", "proceeding"))

    destinations = {}
    if proceeding:
        for dest in (policy.UI, policy.LOCAL_AI, policy.HOSTED_AI, policy.EXPORT_PRIVATE, policy.EXPORT_SHARED):
            dec = policy.decide(request.user, proceeding, item=item, destination=dest)
            destinations[dest] = {"allowed": dec.allowed, "reason_code": dec.reason_code}

    family = policy.family_members(item)
    return Response(
        {
            "item": {"label": item.label, "title": item.title, "is_synthetic": item.is_synthetic},
            "proceeding": proceeding.code if proceeding else None,
            "flags": policy.flags_for(None, item) if proceeding is None else _review_flags(proceeding, item),
            "destinations": destinations,
            "versions": [
                {"number": v.number, "original_name": v.original_name, "kind": v.kind}
                for v in (scope.visible_versions(proceeding, item, review_mode=True) if proceeding else item.versions.all())
            ],
            "acquisitions": [
                {
                    "id": a.id,
                    "original_filename": a.original_filename,
                    "method_label": a.get_method_display(),
                    "received_from": a.received_from,
                    "intake_status": services.entry_for(a).intake_status,
                    "grants": [
                        {"id": g.id, "proceeding": g.proceeding.code, "purpose": g.purpose, "audience": g.audience,
                         "status": g.status, "latest_change": change_json(latest_change(g))}
                        for g in a.grants.all()
                        if proceeding is None or g.proceeding_id == proceeding.id
                    ],
                }
                for a in acquisitions
            ],
            "relevance": [_decision_json(d) for d in decisions],
            "privilege": [_assessment_json(a) for a in assessments],
            "restrictions": [_restriction_json(r) for r in restr],
            "tags": [
                {"id": t.id, "tag_id": t.tag_id, "name": t.tag.name, "color": t.tag.color,
                 "proceeding": t.proceeding.code if t.proceeding else None}
                for t in tags
            ],
            # Family names are only listed in full private review; in a proceeding only
            # members visible there are named.
            "family": _family_for(family, proceeding),
        }
    )


def _review_flags(proceeding: Proceeding, item: EvidenceItem) -> list[dict]:
    d = policy._decide(proceeding, item=item, destination=policy.REVIEW)
    return [{"code": f, "label": policy.FLAG_LABELS.get(f, f)} for f in d.flags]


def _family_for(family: dict, proceeding: Proceeding | None) -> dict:
    if proceeding is None:
        return family
    visible = set(scope.visible_items(proceeding).values_list("label", flat=True))
    out = {}
    for key in ("parents", "children"):
        members = family[key]
        out[key] = [m for m in members if m["label"] in visible]
        out[f"{key}_hidden"] = len(members) - len(out[key])
    return out


# ---------------------------------------------------------------- tags


class TagForm(serializers.ModelSerializer):
    class Meta:
        model = Tag
        fields = ["id", "name", "color", "description"]


@api_view(["GET", "POST"])
def tags(request: Request) -> Response:
    if request.method == "POST":
        form = TagForm(data=request.data)
        form.is_valid(raise_exception=True)
        form.save()
        return Response(form.data, status=201)
    return Response(TagForm(Tag.objects.all(), many=True).data)


@api_view(["PATCH", "DELETE"])
def tag_detail(request: Request, tag_id: int) -> Response:
    tag = get_object_or_404(Tag, pk=tag_id)
    if request.method == "DELETE":
        try:
            tag.delete()
        except ProtectedError:
            return Response({"detail": "This tag is still applied to items or passages; remove it from them first."}, status=409)
        return Response(status=204)
    form = TagForm(tag, data=request.data, partial=True)
    form.is_valid(raise_exception=True)
    form.save()
    return Response(form.data)


class ItemTagForm(serializers.Serializer):
    tag = serializers.IntegerField(required=False, allow_null=True, default=None)
    name = serializers.CharField(required=False, allow_blank=True, max_length=60, default="")
    proceeding = serializers.SlugField(required=False, allow_null=True, allow_blank=True, default=None)

    def validate(self, attrs):
        if not attrs["tag"] and not attrs["name"].strip():
            raise serializers.ValidationError("Choose a tag or type a new one")
        return attrs


@api_view(["POST"])
def item_tags(request: Request, label: str) -> Response:
    form = ItemTagForm(data=request.data)
    form.is_valid(raise_exception=True)
    d = form.validated_data
    item = _locate(request.data, label, proceeding_code=d["proceeding"])
    proceeding = _proceeding_for(item, d["proceeding"])
    if d["tag"]:
        tag = get_object_or_404(Tag, pk=d["tag"])
    else:
        tag, _ = Tag.objects.get_or_create(name=d["name"].strip())
    it, created = ItemTag.objects.get_or_create(
        item=item, tag=tag, proceeding=proceeding, defaults={"added_by": request.user}
    )
    return Response(
        {"id": it.id, "tag_id": tag.id, "name": tag.name, "color": tag.color,
         "proceeding": proceeding.code if proceeding else None},
        status=201 if created else 200,
    )


@api_view(["DELETE"])
def item_tag_detail(request: Request, label: str, item_tag_id: int) -> Response:
    it = get_object_or_404(ItemTag, pk=item_tag_id, item__label=label)
    it.delete()
    return Response(status=204)
