"""Read-only discovery of historical attachment associations."""

from django.http import Http404

from caseorg_core.correspondence.models import MimePart
from caseorg_core.documents import scope
from caseorg_core.documents.models import FamilyLink

from . import attachment_repair
from .sorting import PART_ROLES


def preview_receipt_occurrences(actor, proceeding, receipt, *, verified_blobs):
    versions = scope.visible_versions(proceeding, receipt.evidence_item).filter(blob_id=receipt.blob_id)
    visible_ids = [
        version.pk for version in versions
        if scope.decide(actor, proceeding, version=version, acquisition=receipt).allowed
    ]
    links = FamilyLink.objects.filter(parent_version_id__in=visible_ids, role__in=(*PART_ROLES, FamilyLink.Role.REFERENCE))
    parts = MimePart.objects.filter(message__native_version_id__in=visible_ids, role__in=PART_ROLES)
    locators = set(links.values_list("locator", flat=True)) | set(parts.values_list("path", flat=True))
    for locator in sorted(locators):
        try:
            result = attachment_repair.preview_attachment_repair(
                actor=actor, proceeding=proceeding, parent_request_id=receipt.request_id, locator=locator,
                verified_blobs=verified_blobs, issue_token=False,
            )
        except Http404:
            return
        yield {key: result[key] for key in ("locator", "status", "reason", "association", "sources") if key in result}
