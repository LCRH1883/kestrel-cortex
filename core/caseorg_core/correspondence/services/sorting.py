"""Sorting correspondence into cases. An email's attachments (and inline parts, and messages forwarded inside it) are
part of the email: they are listed inside it, go to a case with it, and leave a case with it.

Messages taken out of a mailbox export are not parts: each is its own email, sorted on its own.
"""

from __future__ import annotations

from django.db.models import Exists, OuterRef
from rest_framework.exceptions import ValidationError

from caseorg_core.correspondence.models import AttachmentReceiptCorrection
from caseorg_core.documents.models import Acquisition, FamilyLink

from .family import existing_part

AREA = "correspondence"
PART_ROLES = (FamilyLink.Role.ATTACHMENT, FamilyLink.Role.INLINE, FamilyLink.Role.EMBEDDED_MESSAGE)


def is_part():
    """For an Acquisition queryset: is this copy a part of an email (listed inside it, not on its own)?"""
    return Exists(FamilyLink.objects.filter(child_item_id=OuterRef("evidence_item_id"), role__in=PART_ROLES))


def _reviewed_parts(acquisition, proceeding, actor):
    from caseorg_core.review import policy

    corrections = AttachmentReceiptCorrection.objects.filter(
        proceeding=proceeding, parent_acquisition=acquisition, superseded_by__isnull=True,
    ).select_related("parent_version", "child_acquisition__evidence_item", "child_version")
    associations = {}
    children = {}
    for correction in corrections:
        child = correction.child_acquisition
        association = associations.setdefault(correction.locator, correction.association)
        if (association != correction.association or child.evidence_item.trashed_at
                or child.blob_id != correction.child_version.blob_id
                or child.evidence_item_id != correction.child_version.evidence_item_id
                or not policy.decide(actor, proceeding, version=correction.parent_version, acquisition=acquisition).allowed
                or not policy.decide(actor, proceeding, version=correction.child_version, acquisition=child).allowed):
            raise ValidationError({"detail": "Cannot identify the exact attachment receipt. Review the email before filing."})
        children[correction.locator] = child
    return children


def with_parts(acquisitions, *, proceeding=None, actor=None) -> list[Acquisition]:
    """``acquisitions`` and, for correspondence, the copies of every part inside them (parts of parts too), each once,
    in order. Evidence is returned as it is: an evidence item's family is reviewed one item at a time."""
    out: list[Acquisition] = []
    seen: set[int] = set()
    queue = list(acquisitions)
    while queue:
        acq = queue.pop(0)
        if acq.pk in seen:
            continue
        seen.add(acq.pk)
        out.append(acq)
        if acq.evidence_item.area != AREA:
            continue
        reviewed = _reviewed_parts(acq, proceeding, actor) if proceeding is not None else {}
        queue.extend(reviewed.values())
        links = FamilyLink.objects.filter(
            parent_version__evidence_item_id=acq.evidence_item_id, parent_version__blob_id=acq.blob_id,
            role__in=PART_ROLES, child_item__trashed_at__isnull=True, child_version__isnull=False,
        ).select_related("child_item", "child_acquisition__evidence_item", "child_version")
        for link in links:
            if link.locator in reviewed:
                continue
            child = existing_part(acq, link.locator, link.child_item, blob_id=link.child_version.blob_id)
            if child is None:
                # A legacy link with a remapped parent PK can only identify a unique receipt.
                candidate = link.child_acquisition
                if (candidate is None or candidate.evidence_item_id != link.child_item_id
                        or candidate.blob_id != link.child_version.blob_id
                        or Acquisition.objects.filter(evidence_item_id=acq.evidence_item_id,
                                                      blob_id=acq.blob_id).exclude(pk=acq.pk).exists()):
                    raise ValidationError({"detail": "Cannot identify the exact attachment receipt. Review the email before filing."})
                child = candidate
            queue.append(child)
    return out
