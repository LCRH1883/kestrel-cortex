"""Placeholders: an evidence item for a physical exhibit held with no file (a USB stick, a signed original).

The item has an acquisition (where it came from, who may use it) with no blob and no versions, so there is nothing
to read, hash or download. Readers say "Physical item, no file". A file can be added later as the item's first
version (Replace file / attach), which leaves the placeholder acquisition as the record of the physical original.
"""

from __future__ import annotations

from dataclasses import dataclass

from django.db import transaction

from caseorg_core import audit
from caseorg_core.audit import actions
from caseorg_core.cases.models import Proceeding

from .intake import ImportMeta, approve_here, next_label
from .models import Acquisition, EvidenceItem


class PlaceholderError(ValueError):
    pass


@dataclass
class PlaceholderResult:
    item: EvidenceItem
    acquisition: Acquisition
    replayed: bool = False


def is_placeholder(item: EvidenceItem) -> bool:
    return not item.versions.exists() and item.acquisitions.filter(blob__isnull=True).exists()


def placeholder_ids(item_ids) -> set[int]:
    """The items among ``item_ids`` that are physical items with no file."""
    ids = set(item_ids)
    with_file = set(
        EvidenceItem.objects.filter(pk__in=ids, versions__isnull=False).values_list("pk", flat=True)
    )
    no_file = set(
        Acquisition.objects.filter(evidence_item_id__in=ids - with_file, blob__isnull=True)
        .values_list("evidence_item_id", flat=True)
    )
    return no_file


def create(*, user, proceeding: Proceeding, title: str, request_id: str, meta: ImportMeta | None = None,
           description: str = "") -> PlaceholderResult:
    meta = meta or ImportMeta()
    title = (title or "").strip()
    if not title:
        raise PlaceholderError("Give the physical item a title.")
    with transaction.atomic():
        existing = Acquisition.objects.select_related("evidence_item").filter(request_id=request_id).first()
        if existing is not None:
            if existing.blob_id is not None or existing.created_by_id != user.pk:
                raise PlaceholderError("This request ID is already in use.")
            return PlaceholderResult(item=existing.evidence_item, acquisition=existing, replayed=True)
        item = EvidenceItem.objects.create(
            proceeding=proceeding, label=next_label(proceeding=proceeding), title=title[:300], created_by=user
        )
        acquisition = Acquisition.objects.create(
            evidence_item=item,
            blob=None,
            original_filename="",
            method=meta.method,
            received_from=meta.received_from,
            received_on=meta.received_on,
            conditions=meta.conditions,
            request_id=request_id,
            created_by=user,
        )
        approve_here(acquisition, proceeding, user, basis="Physical item added for this proceeding")
        from caseorg_core.review.models import InboxEntry

        InboxEntry.objects.create(
            acquisition=acquisition, intake_status=InboxEntry.Status.CLASSIFIED, updated_by=user,
            notes=description[:2000],
        )
        if description:
            from . import details

            details.apply(item, {"memo": description.strip()}, user=user, proceeding=proceeding)
        audit.record(user, actions.EVIDENCE_PLACEHOLDER_ADDED, target=item, proceeding=proceeding,
                     detail={"acquisition": acquisition.id})
    return PlaceholderResult(item=item, acquisition=acquisition)
