"""Recorded decisions that let a draft be used despite a denied source."""

from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from . import policy
from .api_shared import _document, _proceeding
from .models import DerivedUseApproval


class ApprovalForm(serializers.Serializer):
    destination = serializers.ChoiceField(list(policy.DESTINATIONS))
    reason = serializers.CharField(max_length=2000)
    action = serializers.ChoiceField(DerivedUseApproval.Action.choices, default=DerivedUseApproval.Action.APPROVE)


@api_view(["GET", "POST"])
def approvals(request: Request, code: str, draft_id: int) -> Response:
    """Recorded decisions that let this draft be used despite a denied source (append-only)."""
    proceeding = _proceeding(code)
    doc = _document(proceeding, draft_id)
    if request.method == "POST":
        form = ApprovalForm(data=request.data)
        form.is_valid(raise_exception=True)
        data = form.validated_data
        if not data["reason"].strip():
            return Response({"detail": "Record why this use is permitted."}, status=400)
        decision = policy.evaluate(request.user, proceeding, doc.head, data["destination"])
        if data["action"] == DerivedUseApproval.Action.APPROVE:
            if decision.sources_allowed:
                return Response({"detail": "Every source is already permitted; nothing to approve."}, status=400)
            if not decision.waivable:
                return Response(
                    {"detail": "A sealed source cannot be waived for a derived document."}, status=409,
                )
            waived = sorted(s.version.id for s in decision.blocked)
        else:
            waived = []
        DerivedUseApproval.objects.create(
            document=doc, revision=doc.head, proceeding=proceeding, destination=data["destination"],
            action=data["action"], waived_versions=waived, reason=data["reason"].strip(),
            approved_by=request.user,
        )
        return Response(
            policy.evaluate(request.user, proceeding, doc.head, data["destination"]).summary(), status=201,
        )
    rows = DerivedUseApproval.objects.filter(document=doc, proceeding=proceeding).select_related(
        "revision", "approved_by"
    )
    return Response([
        {
            "id": a.id, "destination": a.destination, "action": a.action, "reason": a.reason,
            "revision": a.revision.number, "at": a.at,
            "by": a.approved_by.get_username() if a.approved_by_id else None,
        }
        for a in rows
    ])
