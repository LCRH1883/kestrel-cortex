"""Opt-in entry point for the local document fact worker."""

from django.db import transaction
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding

from .api_graph import _error, _not_found
from .models import SuggestionRun
from .services import fact_chronology, fact_model, fact_runs, suggestion_runs
from .services.common import AnalysisError


class StartFacts(serializers.Serializer):
    label = serializers.CharField(max_length=80, required=False)
    version = serializers.IntegerField(min_value=1, max_value=2**31 - 1, required=False)
    continue_run = serializers.CharField(max_length=160, required=False)

    def validate(self, attrs):
        if set(attrs) not in ({"label", "version"}, {"continue_run"}):
            raise serializers.ValidationError("Choose a document version or continue a completed fact scan.")
        return attrs


class ProposeChronology(serializers.Serializer):
    revision = serializers.IntegerField(min_value=0)
    event = serializers.IntegerField(min_value=1, max_value=2**63 - 1, required=False)
    description = serializers.CharField(max_length=2000, required=False)

    def validate(self, attrs):
        if set(attrs) not in ({"revision", "event"}, {"revision", "description"}):
            raise serializers.ValidationError("Choose an existing event or describe a new event.")
        return attrs


@api_view(["GET", "POST"])
def facts(request, code):
    proceeding = Proceeding.objects.filter(code=code).first()
    if proceeding is None:
        return _not_found()
    try:
        if request.method == "GET":
            runs = SuggestionRun.objects.filter(proceeding=proceeding, scope__kind=fact_runs.SCOPE)
            return Response({"enabled": fact_model.configured_model() is not None,
                             "runs": [suggestion_runs.run_payload(run, request.user) for run in runs[:10]]})
        form = StartFacts(data=request.data)
        form.is_valid(raise_exception=True)
        with transaction.atomic():
            run = fact_runs.start(proceeding, request.user, **form.validated_data)
    except AnalysisError as exc:
        return _error(exc)
    return Response(suggestion_runs.run_payload(run, request.user), status=202)


@api_view(["GET"])
def chronology(request, code):
    proceeding = Proceeding.objects.filter(code=code).first()
    if proceeding is None:
        return _not_found()
    return Response(fact_chronology.pending(proceeding, request.user))


@api_view(["POST"])
def chronology_proposal(request, code, local_id):
    proceeding = Proceeding.objects.filter(code=code).first()
    if proceeding is None:
        return _not_found()
    form = ProposeChronology(data=request.data)
    form.is_valid(raise_exception=True)
    try:
        proposal = fact_chronology.propose_chronology(proceeding, request.user, local_id, **form.validated_data)
    except AnalysisError as exc:
        return _error(exc)
    return Response({"local_id": proposal.local_id}, status=201)
