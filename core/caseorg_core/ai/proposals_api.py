"""REST API for the AI Proposals Review Queue (list, inspect, accept/edit, reject)."""

from __future__ import annotations

from django.http import Http404
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core.ai.models import Proposal
from caseorg_core.ai.services import from_scan
from caseorg_core.ai.services import proposals as proposal_service
from caseorg_core.cases.models import Proceeding
from caseorg_core.transcripts import shown_words


class AcceptProposalIn(serializers.Serializer):
    title = serializers.CharField(max_length=300, required=False, allow_blank=False)
    payload = serializers.DictField(required=False)
    review_notes = serializers.CharField(required=False, allow_blank=True, default="")


class RejectProposalIn(serializers.Serializer):
    review_notes = serializers.CharField(required=False, allow_blank=True, default="")


def _shown(proceeding: Proceeding, items: list[dict]) -> list[dict]:
    return from_scan.mark(proceeding, shown_words.cited(proceeding, items))


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def proposal_list(request: Request, code: str) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    status_filter = request.query_params.get("status")
    kind_filter = request.query_params.get("kind")
    run_id = request.query_params.get("run_id") or None

    items = proposal_service.list_proposals(
        request.user,
        proceeding,
        status=status_filter,
        kind=kind_filter,
        run_id=run_id,
    )
    return Response(
        {
            "proposals": _shown(proceeding, items),
            "pending_count": proposal_service.pending_proposal_count(proceeding, request.user),
        }
    )


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def proposal_detail(request: Request, code: str, proposal_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    proposal = get_object_or_404(
        Proposal.objects.select_related("proceeding", "run", "created_by", "reviewed_by"),
        pk=proposal_id,
        proceeding=proceeding,
    )
    item = proposal_service.serialize_proposal(request.user, proposal, omit_unavailable_review=True)
    if item is None:
        raise Http404
    return Response(_shown(proceeding, [item])[0])


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def proposal_accept(request: Request, code: str, proposal_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    proposal = get_object_or_404(
        Proposal.objects.select_related("proceeding", "run", "created_by", "reviewed_by"),
        pk=proposal_id,
        proceeding=proceeding,
    )
    form = AcceptProposalIn(data=request.data)
    form.is_valid(raise_exception=True)
    data = form.validated_data

    try:
        accepted, created = proposal_service.accept_proposal(
            proposal,
            request.user,
            edited_payload=data.get("payload"),
            edited_title=data.get("title"),
            review_notes=data.get("review_notes", ""),
        )
    except proposal_service.ProposalError as exc:
        return Response({"detail": str(exc)}, status=exc.status)

    return Response(
        {
            "proposal": _shown(proceeding, [proposal_service.serialize_proposal(request.user, accepted)])[0],
            "created": created,
        }
    )


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def proposal_reject(request: Request, code: str, proposal_id: int) -> Response:
    proceeding = get_object_or_404(Proceeding, code=code)
    proposal = get_object_or_404(
        Proposal.objects.select_related("proceeding", "run", "created_by", "reviewed_by"),
        pk=proposal_id,
        proceeding=proceeding,
    )
    form = RejectProposalIn(data=request.data)
    form.is_valid(raise_exception=True)
    data = form.validated_data

    try:
        rejected = proposal_service.reject_proposal(
            proposal,
            request.user,
            review_notes=data.get("review_notes", ""),
        )
    except proposal_service.ProposalError as exc:
        return Response({"detail": str(exc)}, status=exc.status)

    return Response(
        {
            "proposal": _shown(proceeding, [proposal_service.serialize_proposal(request.user, rejected)])[0],
        }
    )
