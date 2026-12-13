"""Tags on passages: ``POST /proceedings/<code>/anchors/<id>/tags`` {tag | name} adds one (an existing tag by id,
or a new one by name), ``DELETE /proceedings/<code>/anchor-tags/<id>`` removes one. Tags belong to the
proceeding in the URL, and the anchor must be visible there (citations.api.anchor_in_scope), as for notes."""

from __future__ import annotations

from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding
from caseorg_core.review.models import Tag

from .api import anchor_in_scope
from .models import AnchorTag


class AnchorTagIn(serializers.Serializer):
    tag = serializers.IntegerField(required=False, allow_null=True, default=None)
    name = serializers.CharField(required=False, allow_blank=True, max_length=60, default="")

    def validate(self, attrs):
        if not attrs["tag"] and not attrs["name"].strip():
            raise serializers.ValidationError("Choose a tag or type a new one")
        return attrs


def tag_payload(at: AnchorTag) -> dict:
    return {"id": at.id, "tag_id": at.tag_id, "name": at.tag.name, "color": at.tag.color}


@api_view(["POST"])
def anchor_tags(request: Request, code: str, anchor_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    anchor = anchor_in_scope(proceeding, anchor_id)
    form = AnchorTagIn(data=request.data)
    form.is_valid(raise_exception=True)
    d = form.validated_data
    if d["tag"]:
        tag = get_object_or_404(Tag, pk=d["tag"])
    else:
        tag, _ = Tag.objects.get_or_create(name=d["name"].strip())
    at, created = AnchorTag.objects.get_or_create(
        anchor=anchor, tag=tag, proceeding=proceeding, defaults={"added_by": request.user}
    )
    return Response(tag_payload(at), status=201 if created else 200)


@api_view(["DELETE"])
def anchor_tag_detail(request: Request, code: str, tag_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    get_object_or_404(AnchorTag, pk=tag_id, proceeding=proceeding).delete()
    return Response(status=204)
