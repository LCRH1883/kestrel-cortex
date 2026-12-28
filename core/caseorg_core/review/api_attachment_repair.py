"""Preview and confirm corrections to historical email attachment receipts."""

from django.core.exceptions import ValidationError
from django.db.models import Exists, OuterRef
from django.shortcuts import get_object_or_404
from django.views.decorators.cache import never_cache
from rest_framework import serializers
from rest_framework.decorators import api_view
from rest_framework.response import Response

from caseorg_core.cases.models import Proceeding
from caseorg_core.correspondence.models import AttachmentReceiptCorrection
from caseorg_core.correspondence.services import attachment_repair
from caseorg_core.correspondence.services.attachment_discovery import preview_receipt_occurrences
from caseorg_core.documents import scope

from . import policy


class PreviewForm(serializers.Serializer):
    action = serializers.ChoiceField(choices=["preview", "apply"])
    parent_receipt_id = serializers.IntegerField(min_value=1, max_value=2**63 - 1)
    locator = serializers.CharField(max_length=200)


class ApplyForm(PreviewForm):
    token = serializers.CharField(max_length=8192)
    reason = serializers.CharField(max_length=4000)


def _corrections(actor, proceeding, receipts):
    decisions = AttachmentReceiptCorrection.objects.filter(proceeding=proceeding)
    visible = decisions.filter(
        parent_acquisition__in=receipts, child_acquisition__in=scope.visible_acquisitions(proceeding),
    ).select_related(
        "actor", "parent_acquisition", "parent_version", "child_acquisition", "child_version__evidence_item",
    ).annotate(
        has_successor=Exists(decisions.filter(supersedes=OuterRef("pk"))),
    ).order_by("created_at", "pk")
    for decision in visible:
        if (not policy.decide(actor, proceeding, version=decision.parent_version,
                              acquisition=decision.parent_acquisition).allowed
                or not policy.decide(actor, proceeding, version=decision.child_version,
                                     acquisition=decision.child_acquisition).allowed):
            continue
        yield {
            "id": decision.pk,
            "parent_receipt_id": decision.parent_acquisition_id,
            "locator": decision.locator,
            "child_label": decision.child_version.evidence_item.label,
            "child_version": decision.child_version.number,
            "at": decision.created_at,
            "actor_label": decision.actor.get_full_name() or decision.actor.get_username(),
            "reason": decision.reason,
            "sources": decision.sources,
            "current": not decision.has_successor,
        }


@never_cache
@api_view(["GET", "POST"])
def evidence_attachment_repair(request, code, label):
    proceeding = get_object_or_404(Proceeding, code=code, trashed_at__isnull=True)
    item = scope.item_or_404(proceeding, label)
    receipts = scope.visible_acquisitions(proceeding).filter(evidence_item=item)
    if request.method == "GET":
        verified_blobs = {}
        candidates = [
            {"parent_receipt_id": receipt.pk, "locator": result["locator"],
             "status": result["status"], "reason": result["reason"]}
            for receipt in receipts.filter(blob__isnull=False)
            for result in preview_receipt_occurrences(request.user, proceeding, receipt, verified_blobs=verified_blobs)
            if result["status"] != "already_correct"
        ]
        return Response({
            "candidates": candidates,
            "corrections": list(_corrections(request.user, proceeding, receipts)),
        })

    form = PreviewForm(data=request.data)
    form.is_valid(raise_exception=True)
    data = form.validated_data
    receipt = get_object_or_404(receipts, pk=data["parent_receipt_id"])
    args = dict(actor=request.user, proceeding=proceeding, parent_request_id=receipt.request_id, locator=data["locator"])
    try:
        if data["action"] == "apply":
            form = ApplyForm(data=request.data)
            form.is_valid(raise_exception=True)
            return Response(attachment_repair.confirm_attachment_repair(
                **args, token=form.validated_data["token"], reason=form.validated_data["reason"],
            ))
        preview = attachment_repair.preview_attachment_repair(**args)
    except ValidationError as exc:
        return Response({"detail": " ".join(exc.messages)}, status=400)
    preview.pop("parent_request_id", None)
    return Response({**preview, "parent_receipt_id": receipt.pk})
