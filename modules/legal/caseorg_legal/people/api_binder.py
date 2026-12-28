"""A binder of one person's papers: the list to look over first, and the draft made from what is ticked."""

from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.cases.models import Party

from ..binders.models import Audience
from . import person_binder as service
from .api_summary import PRIVATE, person_of


class MakeForm(serializers.Serializer):
    title = serializers.CharField(max_length=200)
    audience = serializers.ChoiceField(Audience.choices)
    files = serializers.ListField(child=serializers.CharField(max_length=80), allow_empty=False,
                                  max_length=service.MAX_PAGES)
    fingerprint = serializers.CharField(max_length=64)


@api_view(["GET", "POST"])
def person_binder(request: Request, code: str, party_id: int) -> Response:
    """GET: every file tied to them, with why. POST {title, audience, files: keys in order, fingerprint}: 201 with the
    new draft edition, or 409 when the list is no longer the one that was shown."""
    proceeding, person = person_of(code, party_id)
    if request.method == "GET":
        return Response(service.choose(proceeding, person), headers=PRIVATE)
    form = MakeForm(data=request.data)
    form.is_valid(raise_exception=True)
    data = form.validated_data
    try:
        edition = service.make(proceeding=proceeding, person=get_object_or_404(Party, pk=person), user=request.user,
                               title=data["title"], audience=data["audience"], keys=data["files"],
                               fingerprint=data["fingerprint"])
    except service.BinderError as err:
        return Response({"detail": str(err)}, status=err.status)
    return Response({"edition": edition.pk}, status=201)
