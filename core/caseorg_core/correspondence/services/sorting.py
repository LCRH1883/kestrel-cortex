"""Sorting correspondence into cases. An email's attachments (and inline parts, and messages forwarded inside it) are
part of the email: they are listed inside it, go to a case with it, and leave a case with it.

Messages taken out of a mailbox export are not parts: each is its own email, sorted on its own.
"""

from __future__ import annotations

from django.db.models import Exists, OuterRef

from caseorg_core.documents.models import Acquisition, FamilyLink

AREA = "correspondence"
PART_ROLES = (FamilyLink.Role.ATTACHMENT, FamilyLink.Role.INLINE, FamilyLink.Role.EMBEDDED_MESSAGE)


def is_part():
    """For an Acquisition queryset: is this copy a part of an email (listed inside it, not on its own)?"""
    return Exists(FamilyLink.objects.filter(child_item_id=OuterRef("evidence_item_id"), role__in=PART_ROLES))


def with_parts(acquisitions) -> list[Acquisition]:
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
        links = FamilyLink.objects.filter(
            parent_version__evidence_item_id=acq.evidence_item_id, parent_version__blob_id=acq.blob_id,
            role__in=PART_ROLES, child_item__trashed_at__isnull=True, child_version__isnull=False,
        ).select_related("child_acquisition__evidence_item", "child_version")
        for link in links:
            child = link.child_acquisition
            if child is None or child.evidence_item_id != link.child_item_id:
                child = (
                    Acquisition.objects.select_related("evidence_item")
                    .filter(evidence_item_id=link.child_item_id, blob_id=link.child_version.blob_id)
                    .order_by("created_at", "pk")
                    .first()
                )
            if child is not None:
                queue.append(child)
    return out
