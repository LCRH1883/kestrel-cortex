"""Bounded, user-initiated literal search. Review stays in the proposal API."""

from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.response import Response

from caseorg_core.ai.models import Proposal
from caseorg_core.cases.models import Proceeding
from caseorg_core.platform.document_intelligence import Feature, enabled
from caseorg_core.transcripts import shown_words

from .services.common import AnalysisError


class Selection(serializers.Serializer):
    claim_local_id = serializers.CharField(max_length=20)
    proposition_local_id = serializers.CharField(max_length=20, required=False)
    identifier = serializers.CharField(max_length=60, required=False)
    phrase = serializers.CharField(min_length=2, max_length=160, required=False)
    available_by = serializers.DateField(required=False)
    cursor = serializers.CharField(max_length=1024, required=False)


@api_view(["POST"])
def find_evidence(request, code):
    from .services.evidence_matching import find_evidence as search
    from .services.link_copy_selection import choose

    proceeding = get_object_or_404(Proceeding, code=code)
    if not enabled(Feature.EVIDENCE_LINKING):
        return Response({"detail": "Evidence matching is disabled on this installation."}, status=503)
    if isinstance(request.data, dict) and set(request.data) == {"copy_selection"}:
        token = serializers.CharField(max_length=2048).run_validation(request.data["copy_selection"])
        try:
            return Response(choose(request.user, proceeding, token))
        except AnalysisError as exc:
            return Response({"detail": str(exc), "code": exc.code}, status=exc.status)
    selection = Selection(data=request.data)
    if not isinstance(request.data, dict) or request.data.keys() - selection.fields.keys():
        return Response({"detail": "Unsupported search options."}, status=400)
    selection.is_valid(raise_exception=True)
    try:
        found = search(request.user, proceeding, **selection.validated_data)
        groups = [*found["candidates"], *found.get("combinations", [])]
        shown_words.fill(proceeding, [*((group, "passages") for group in groups), (found, "candidates")])
        return Response(found)
    except AnalysisError as exc:
        return Response({"detail": str(exc), "code": exc.code}, status=exc.status)


@api_view(["POST"])
def link_advice(request, code, proposal_id):
    """Ask for, or look again for, the on-device AI's reading of one waiting evidence suggestion."""
    from .services import link_ai_advice

    proceeding = get_object_or_404(Proceeding, code=code)
    proposal = get_object_or_404(Proposal, pk=proposal_id, proceeding=proceeding, kind=Proposal.Kind.EVIDENCE_USE)
    return Response(link_ai_advice.ask(request.user, proceeding, proposal))


class LinkSettings(serializers.Serializer):
    enabled = serializers.BooleanField()


@api_view(["GET", "PUT"])
def link_settings(request, code):
    from .services import link_jobs

    proceeding = get_object_or_404(Proceeding, code=code)
    if request.method == "GET":
        return Response(link_jobs.settings_payload(proceeding, request.user))
    settings_form = LinkSettings(data=request.data)
    if not isinstance(request.data, dict) or request.data.keys() - settings_form.fields.keys():
        return Response({"detail": "Unsupported evidence matching settings."}, status=400)
    settings_form.is_valid(raise_exception=True)
    try:
        return Response(link_jobs.set_enabled(proceeding, request.user, settings_form.validated_data["enabled"]))
    except AnalysisError as exc:
        return Response({"detail": str(exc), "code": exc.code}, status=exc.status)


@api_view(["POST"])
def cancel_link_run(request, code, work_id):
    from .services import link_jobs

    proceeding = get_object_or_404(Proceeding, code=code)
    return Response(link_jobs.cancel(proceeding, request.user, work_id))



@api_view(["GET"])
def link_run(request, code, work_id):
    from .services import link_jobs

    proceeding = get_object_or_404(Proceeding, code=code)
    return Response(link_jobs.run_payload(proceeding, request.user, work_id))


@api_view(["POST"])
def retry_link_run(request, code, work_id):
    from .services import link_jobs

    proceeding = get_object_or_404(Proceeding, code=code)
    try:
        return Response(link_jobs.retry(proceeding, request.user, work_id))
    except AnalysisError as exc:
        return Response({"detail": str(exc), "code": exc.code}, status=exc.status)


@api_view(["POST"])
def scan_existing(request, code):
    from .services.link_backfill import scan

    proceeding = get_object_or_404(Proceeding, code=code)
    try:
        result = scan(proceeding, request.user, request.data)
    except AnalysisError as exc:
        return Response({"detail": str(exc), "code": exc.code}, status=exc.status)
    return Response(result, status=202 if "created" in result else 200)
