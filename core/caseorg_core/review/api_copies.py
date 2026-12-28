"""Copies in a case that lack the privilege tag or restrictions of their original."""

from django.shortcuts import get_object_or_404
from django.views.decorators.cache import never_cache
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import scope

from . import copy_protection


class CopiesForm(serializers.Serializer):
    labels = serializers.ListField(child=serializers.CharField(max_length=30), allow_empty=False, max_length=5000)
    action = serializers.ChoiceField(["protect", "leave"])


def _rows(case) -> list[dict]:
    found = copy_protection.gaps(case)
    named = set(scope.visible_items(case, review_mode=True).filter(
        pk__in=[g.original.pk for g in found]).values_list("pk", flat=True)) if found else set()
    return [{
        "label": g.copy.label,
        "title": g.copy.title,
        # An original that has left the case is not named here.
        "original": g.original.label if g.original.pk in named else None,
        "missing": [*(a.get_state_display() for a in g.assessments),
                    *dict.fromkeys(r.other_text or r.get_category_display() for r in g.restrictions)],
    } for g in found]


@never_cache
@api_view(["GET", "POST"])
def copy_gaps(request: Request, code: str) -> Response:
    """GET: the copies to decide about. POST {labels, action: "protect" | "leave"}: decide, and what is left."""
    case = get_object_or_404(Proceeding, code=code)
    done = []
    if request.method == "POST":
        form = CopiesForm(data=request.data)
        form.is_valid(raise_exception=True)
        done = copy_protection.close(case, set(form.validated_data["labels"]), request.user,
                                     protect=form.validated_data["action"] == "protect")
    return Response({"copies": _rows(case), "done": done})
