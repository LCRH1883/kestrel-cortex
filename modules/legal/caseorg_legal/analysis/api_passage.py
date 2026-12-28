"""Create a factual proposition and its evidence use in one transaction."""

from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding
from caseorg_core.citations.api import anchor_in_scope
from caseorg_core.review import policy
from caseorg_legal.arguments import services as arguments
from caseorg_legal.arguments.models import EvidenceUse

from .services import propositions
from .services.common import AnalysisError


class PassagePropositionIn(serializers.Serializer):
    anchor_id = serializers.IntegerField(min_value=1)
    text = serializers.CharField(max_length=10000)


@api_view(["POST"])
def proposition_from_passage(request, code):
    proceeding = get_object_or_404(Proceeding, code=code)
    form = PassagePropositionIn(data=request.data)
    form.is_valid(raise_exception=True)
    data = form.validated_data
    anchor = anchor_in_scope(proceeding, data["anchor_id"])
    if not policy.decide(request.user, proceeding, version=anchor.version, destination=policy.UI).allowed:
        raise Http404
    try:
        with transaction.atomic():
            proposition = propositions.create_proposition(
                proceeding=proceeding, user=request.user, data={"text": data["text"]},
            )
            use = arguments.create_use(
                proceeding=proceeding, user=request.user, proposition=proposition,
                anchor=anchor, direction=EvidenceUse.Direction.CONTEXT, explanation="",
            )
    except AnalysisError as exc:
        return Response({"detail": str(exc), "code": exc.code}, status=exc.status)
    except arguments.UseError as exc:
        return Response({"detail": str(exc)}, status=exc.status)
    return Response({
        "local_id": proposition.local_id,
        "use": arguments.use_payload(use, request.user),
    }, status=201)
