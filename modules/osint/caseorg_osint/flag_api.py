"""Personal flags for a whole acquisition or one immutable source citation."""

from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.views.decorators.cache import never_cache
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.response import Response

from .api import _investigation
from .documents import scope
from .documents.scope import visible_flags
from .review_models import EvidenceFlag


class SourceFields(serializers.Serializer):
    original_id = serializers.IntegerField(min_value=1)


class FlagFields(SourceFields):
    anchor_id = serializers.IntegerField(min_value=1, required=False, allow_null=True)
    revision = serializers.IntegerField(min_value=1, required=False)
    completed = serializers.BooleanField(default=False)
    note = serializers.CharField(max_length=1200, allow_blank=True, default="")
    due_on = serializers.DateField(allow_null=True, default=None)


class FlagVersion(serializers.Serializer):
    revision = serializers.IntegerField(min_value=1)


def flag_item(flag):
    return {
        "id": flag.pk, "original_id": flag.acquisition_id, "anchor_id": flag.anchor_id,
        "title": flag.acquisition.title, "version": flag.acquisition.version,
        "locator": flag.anchor.locator if flag.anchor_id else "Original file",
        "note": flag.note, "due_on": flag.due_on, "completed_at": flag.completed_at,
        "revision": flag.revision,
    }


def _stale():
    return Response({"detail": "This flag changed in another window. Refresh before saving."}, status=409)


@never_cache
@api_view(["GET", "POST"])
def flags(request, investigation_id):
    if request.method == "POST":
        return _save_flag(request, investigation_id)
    inv = _investigation(request.user, investigation_id)
    form = SourceFields(data=request.query_params)
    form.is_valid(raise_exception=True)
    source = scope.original(form.validated_data["original_id"], inv, request.user)
    rows = visible_flags(inv, request.user).filter(acquisition=source).order_by("pk")
    return Response({"flags": [flag_item(flag) for flag in rows]})


@transaction.atomic
def _save_flag(request, investigation_id):
    user = request.user
    inv = _investigation(user, investigation_id, lock=True)
    form = FlagFields(data=request.data)
    form.is_valid(raise_exception=True)
    fields = form.validated_data
    source = scope.original(fields["original_id"], inv, user, lock=True)
    anchor_id = fields.get("anchor_id")
    row = visible_flags(inv, user).filter(acquisition=source, anchor_id=anchor_id).first()
    if (row.revision if row else None) != fields.get("revision"):
        return _stale()
    if anchor_id:
        anchor = get_object_or_404(scope.source_anchors(inv, user), pk=anchor_id, acquisition=source)
        scope.verify_anchor(anchor, inv, user)
    else:
        with scope.verified_stream(source):
            pass
    creating = row is None
    if creating:
        row = EvidenceFlag(acquisition=source, anchor_id=anchor_id, analyst=user)
    else:
        row.revision += 1
    row.note = fields["note"]
    row.due_on = fields["due_on"]
    row.completed_at = (row.completed_at or timezone.now()) if fields["completed"] else None
    row.save()
    return Response(flag_item(row), status=201 if creating else 200)


@never_cache
@api_view(["DELETE"])
@transaction.atomic
def remove_flag(request, investigation_id, flag_id):
    inv = _investigation(request.user, investigation_id, lock=True)
    row = get_object_or_404(visible_flags(inv, request.user), pk=flag_id)
    form = FlagVersion(data=request.query_params)
    form.is_valid(raise_exception=True)
    if row.revision != form.validated_data["revision"]:
        return _stale()
    row.delete()
    return Response(status=204)
