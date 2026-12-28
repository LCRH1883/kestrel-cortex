"""Suggested common origins (under ``/api/proceedings/<code>/analysis/origin-suggestions/``).

- ``GET check`` -> ``{total, checked, failed}`` readable items compared so far; ``POST check`` queues a check now;
- ``GET compare?key=<candidate key>`` -> the shared passages side by side;
- ``POST decide`` ``{key, answer: "same"|"separate", confirmed?}`` -> 201 the origin group. 409 ``confirm_join`` asks
  before an answer joins two reviewed groups or replaces an earlier "separate" answer.

Suggestions themselves are listed with the other candidates by ``GET source-origins``. A suggestion naming an item
this case may not see answers the generic 404, or is simply absent.
"""

from django.views.decorators.cache import never_cache
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding

from .api_origins import _error, _invalid, _not_found, _one_group
from .services import origin_matches, origin_scan
from .services.common import AnalysisError


class DecideIn(serializers.Serializer):
    key = serializers.CharField(max_length=80)
    answer = serializers.ChoiceField(["same", "separate"])
    confirmed = serializers.BooleanField(required=False, default=False)


@never_cache
@api_view(["GET", "POST"])
def check(request, code):
    proceeding = Proceeding.objects.filter(code=code, trashed_at__isnull=True).first()
    if proceeding is None:
        return _not_found()
    if request.method == "POST":
        origin_scan.queue(proceeding.pk)
    return Response(origin_scan.status(proceeding), status=202 if request.method == "POST" else 200)


@never_cache
@api_view(["GET"])
def compare(request, code):
    proceeding = Proceeding.objects.filter(code=code).first()
    if proceeding is None:
        return _not_found()
    try:
        return Response(origin_matches.compare(proceeding, request.query_params.get("key", "")))
    except AnalysisError as exc:
        return _error(exc)


@api_view(["POST"])
def decide(request, code):
    proceeding = Proceeding.objects.filter(code=code).first()
    if proceeding is None:
        return _not_found()
    form = DecideIn(data=request.data)
    if not form.is_valid():
        return _invalid(form)
    data = form.validated_data
    try:
        group = origin_matches.decide(proceeding, request.user, data["key"], data["answer"] == "same",
                                      confirmed=data["confirmed"])
    except AnalysisError as exc:
        return _error(exc)
    return Response(_one_group(proceeding, group), status=201)
