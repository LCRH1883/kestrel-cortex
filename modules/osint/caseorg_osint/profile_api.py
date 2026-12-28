"""Investigation-scoped, independently cited observations on an entity profile."""

from django.db import transaction
from django.utils import timezone
from django.views.decorators.cache import never_cache
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.response import Response

from .api import _investigation
from .profile_models import EntityAttribute
from .profile_service import EntityProfile
from .report_models import Finding
from .reports import preview_token


class AttributeFields(serializers.Serializer):
    name = serializers.CharField(max_length=100)
    value = serializers.CharField(max_length=2000)
    confidence = serializers.ChoiceField(choices=Finding.Confidence.choices, default=Finding.Confidence.UNASSESSED)
    note = serializers.CharField(max_length=2000, allow_blank=True, default="")
    anchor_ids = serializers.ListField(child=serializers.IntegerField(min_value=1), min_length=1, max_length=12)

    def validate_name(self, name):
        return " ".join(name.split())

    def validate_anchor_ids(self, ids):
        if len(set(ids)) != len(ids):
            raise serializers.ValidationError("Select each citation once.")
        return sorted(ids)

    def validate(self, attrs):
        if "entity_id" in self.initial_data:
            raise serializers.ValidationError("An attribute stays with its original entity record.")
        if not attrs:
            raise serializers.ValidationError("Choose an attribute field to update.")
        return attrs


class CreateFields(AttributeFields):
    request_id = serializers.UUIDField()


class Revision(serializers.Serializer):
    revision = serializers.IntegerField(min_value=1)


class PageFields(serializers.Serializer):
    page = serializers.IntegerField(min_value=1, max_value=2_147_483_647, default=1)
    page_size = serializers.IntegerField(min_value=1, max_value=50, default=20)
    attribute_id = serializers.IntegerField(min_value=1, required=False)


@never_cache
@api_view(["GET", "POST"])
def attributes(request, investigation_id, entity_id):
    if request.method == "POST":
        return create(request, investigation_id, entity_id)
    inv = _investigation(request.user, investigation_id)
    form = PageFields(data=request.query_params)
    form.is_valid(raise_exception=True)
    profile = EntityProfile(inv, request.user, entity_id)
    return Response(profile.page(**form.validated_data))


@transaction.atomic
def create(request, investigation_id, entity_id):
    inv = _investigation(request.user, investigation_id, lock=True)
    form = CreateFields(data=request.data)
    form.is_valid(raise_exception=True)
    fields = dict(form.validated_data)
    request_id = fields.pop("request_id")
    profile = EntityProfile(inv, request.user, entity_id)
    fingerprint = preview_token({"entity_id": entity_id, **fields})
    prior = EntityAttribute.objects.filter(investigation=inv, request_id=request_id).first()
    if prior:
        record = profile.detail(prior.pk)
        if prior.creation_fingerprint != fingerprint:
            return Response({"detail": "This request ID belongs to a different attribute."}, status=409)
        return Response(record)
    anchors = fields.pop("anchor_ids")
    row = EntityAttribute.objects.create(investigation=inv, entity_id=entity_id, request_id=request_id,
                                         creation_fingerprint=fingerprint, **fields)
    profile.replace_citations(row, anchors)
    return Response(profile.detail(row.pk), status=201)


@never_cache
@api_view(["GET", "PATCH", "DELETE"])
@transaction.atomic
def attribute(request, investigation_id, entity_id, attribute_id):
    inv = _investigation(request.user, investigation_id, lock=request.method != "GET")
    profile = EntityProfile(inv, request.user, entity_id)
    if request.method == "GET":
        return Response(profile.detail(attribute_id))

    row = profile.origin_attribute(attribute_id)
    revision = Revision(data=request.query_params if request.method == "DELETE" else request.data)
    revision.is_valid(raise_exception=True)
    if revision.validated_data["revision"] != row.revision:
        return Response({"detail": "This attribute has changed. Reopen it before making changes."}, status=409)
    row.revision += 1
    if request.method == "DELETE":
        row.retracted_at = timezone.now()
        row.save(update_fields=["retracted_at", "revision", "updated_at"])
        return Response(status=204)

    form = AttributeFields(data=request.data, partial=True)
    form.is_valid(raise_exception=True)
    fields = dict(form.validated_data)
    if "anchor_ids" in fields:
        profile.replace_citations(row, fields.pop("anchor_ids"))
    for field, value in fields.items():
        setattr(row, field, value)
    row.save(update_fields=[*fields, "revision", "updated_at"])
    return Response(profile.detail(row.pk))
