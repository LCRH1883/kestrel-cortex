"""Case-wide display preferences and private sender links. Never edit parsed text."""

from django.db import transaction
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.response import Response

from caseorg_core.cases import case_people
from caseorg_core.cases.models import Proceeding

from .models import ChatPersonColour, ChatReview, ChatReviewPerson
from .services import people

COLOURS = ("sky", "mint", "peach", "lilac", "rose", "lemon", "aqua", "sand")


class ColourForm(serializers.Serializer):
    party = serializers.IntegerField(min_value=1)
    colour = serializers.ChoiceField(choices=COLOURS, allow_blank=True)


@api_view(["GET", "PUT"])
def colours(request, code):
    case = get_object_or_404(Proceeding, code=code)
    parties = people.party_choices(case)
    if request.method == "PUT":
        form = ColourForm(data=request.data)
        form.is_valid(raise_exception=True)
        data = form.validated_data
        if not any(p["id"] == data["party"] for p in parties):
            return Response({"detail": "Choose a person in this case."}, status=400)
        ChatPersonColour.objects.update_or_create(
            proceeding=case, party_id=data["party"], defaults={"colour": data["colour"]},
        )
    overrides = dict(ChatPersonColour.objects.filter(proceeding=case).values_list("party_id", "colour"))
    return Response([{**p, "colour": overrides.get(p["id"]) or COLOURS[p["id"] % len(COLOURS)]}
                     for p in parties])


def review_people(draft):
    rows = people.sender_rows(draft.rows)
    owner_seq = draft.owner_seq or next((r.get("sender_seq") for r in rows if r.get("direction") == "sent"), None)
    members = case_people.party_ids(draft.proceeding)
    links = draft.people.filter(party_id__in=members).values_list("sender_seq", "party_id")
    return {"owner_seq": owner_seq, "links": dict(links)}


class LinkForm(serializers.Serializer):
    new_person = serializers.CharField(max_length=200, required=False)
    sender_seq = serializers.IntegerField(min_value=1, allow_null=True)
    party = serializers.IntegerField(min_value=1, required=False, allow_null=True)


@api_view(["PUT"])
@transaction.atomic
def review_person(request, code, pk):
    case = get_object_or_404(Proceeding, code=code)
    draft = get_object_or_404(ChatReview.objects.select_for_update().defer("original"),
                              owner=request.user, proceeding=case, pk=pk)
    form = LinkForm(data=request.data)
    form.is_valid(raise_exception=True)
    data = form.validated_data
    seq = data["sender_seq"]
    rows = people.sender_rows(draft.rows)
    if seq is not None and not any(r.get("sender_seq") == seq for r in rows):
        return Response({"detail": "Unknown sender."}, status=400)
    if "new_person" in data:
        if seq is None or data.get("party") is not None:
            return Response({"detail": "Choose a sender and one new person."}, status=400)
        try:
            data["party"] = people.create_person(case, data["new_person"], request.user)
        except people.PeopleError as exc:
            return Response({"detail": str(exc)}, status=400)
    if "party" not in data:
        if any(r.get("direction") == "sent" for r in rows):
            return Response({"detail": "The export already identifies the sender."}, status=400)
        draft.owner_seq = seq
        draft.save(update_fields=["owner_seq"])
    elif seq is None:
        return Response({"detail": "Choose a sender."}, status=400)
    elif data["party"] is None:
        draft.people.filter(sender_seq=seq).delete()
    elif not case_people.is_member(case, data["party"]):
        return Response({"detail": "Choose a person in this case."}, status=400)
    else:
        ChatReviewPerson.objects.update_or_create(review=draft, sender_seq=seq, defaults={"party_id": data["party"]})
    return Response(review_people(draft))
