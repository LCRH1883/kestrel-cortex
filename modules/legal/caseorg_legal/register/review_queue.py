"""Checks that follow an amendment: the queue and how one is settled."""

from __future__ import annotations

from django.db import transaction
from django.db.models import Count, Q
from django.utils import timezone

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import scope

from . import amendment_carry
from .visibility import visible_family_versions
from .models import ReviewQueueItem

_CAN_RELINK = frozenset({ReviewQueueItem.Category.ALLEGATION, ReviewQueueItem.Category.RESPONSE})


def _left_behind(proceeding: Proceeding, items) -> dict[int, dict]:
    """{item id: links of its earlier paragraph that are not on the new version yet} for undecided checks."""
    waiting = (ReviewQueueItem.Status.OPEN, ReviewQueueItem.Status.DEFERRED)
    by_pair: dict[tuple, list[ReviewQueueItem]] = {}
    for item in items:
        m = item.mapping
        if m is not None and m.old_paragraph_id and item.category in _CAN_RELINK and item.status in waiting:
            by_pair.setdefault((m.from_version_id, m.to_version_id), []).append(item)
    out = {}
    for group in by_pair.values():
        left = amendment_carry.serialize_all(amendment_carry.pending(proceeding, [i.mapping for i in group]))
        for item in group:
            out[item.id] = left[item.mapping.old_paragraph_id]
    return out


def _serialize_review_item(item: ReviewQueueItem, left: dict | None = None) -> dict:
    return {
        "left_behind": left,
        "id": item.id,
        "proceeding": item.proceeding.code,
        "family_id": item.family_id,
        "family_label": item.family.display_label if item.family_id else None,
        "from_version_id": item.from_version_id,
        "from_version_number": item.from_version.version_number if item.from_version_id else None,
        "to_version_id": item.to_version_id,
        "to_version_number": item.to_version.version_number if item.to_version_id else None,
        "mapping_id": item.mapping_id,
        "mapping_kind": item.mapping.kind if item.mapping_id else None,
        "category": item.category,
        "category_label": item.get_category_display(),
        "title": item.title,
        "detail": item.detail,
        "status": item.status,
        "status_label": item.get_status_display(),
        "resolution_note": item.resolution_note,
        "resolved_by": item.resolved_by.username if item.resolved_by_id else None,
        "resolved_at": item.resolved_at.isoformat() if item.resolved_at else None,
        "created_at": item.created_at.isoformat(),
    }


def visible_review_queue(proceeding: Proceeding):
    """A review item can include excerpts from both versions of its amendment."""
    versions = visible_family_versions(proceeding).filter(
        Q(acquisition__isnull=True) | Q(acquisition__in=scope.visible_acquisitions(proceeding))
    )
    return ReviewQueueItem.objects.filter(
        Q(from_version__isnull=True) | Q(from_version__in=versions),
        Q(to_version__isnull=True) | Q(to_version__in=versions),
        proceeding=proceeding,
    )


def list_review_queue(
    proceeding: Proceeding,
    *,
    status: str = "open",
    category: str = "",
    family_id: int | None = None,
) -> dict:
    base_qs = visible_review_queue(proceeding)

    status_counts = {s: 0 for s in ReviewQueueItem.Status.values}
    for row in base_qs.values("status").annotate(c=Count("id")):
        status_counts[row["status"]] = row["c"]

    qs = base_qs.select_related(
        "proceeding", "family", "from_version", "to_version", "mapping__old_paragraph", "resolved_by"
    )
    if status and status != "all":
        qs = qs.filter(status=status)
    if family_id is not None:
        qs = qs.filter(family_id=family_id)

    by_category: dict[str, int] = {}
    for row in qs.values("category").annotate(c=Count("id")):
        by_category[row["category"]] = row["c"]

    if category:
        qs = qs.filter(category=category)

    rows = list(qs)
    left = _left_behind(proceeding, rows)
    items = [_serialize_review_item(item, left.get(item.id)) for item in rows]
    return {
        "proceeding": proceeding.code,
        "items": items,
        "counts": {
            **status_counts,
            "by_category": by_category,
        },
    }


@transaction.atomic
def resolve_review_item(
    item: ReviewQueueItem, status: str, note: str, user, relink: dict | None = None
) -> ReviewQueueItem:
    """Record a decision. "Relinked" does the relinking; the check stays open while anything is left behind."""
    if status not in ReviewQueueItem.Status.values:
        raise ValueError(f"Invalid review queue status: {status}")
    if status == ReviewQueueItem.Status.RELINKED:
        if item.category not in _CAN_RELINK:
            raise ValueError("There are no links to move for this check. Choose Confirm once you have dealt with it.")
        if not amendment_carry.relink(item, relink or {}, user):
            status = ReviewQueueItem.Status.OPEN
    item.status = status
    item.resolution_note = (note or "").strip()
    if status == ReviewQueueItem.Status.OPEN:
        item.resolved_by = None
        item.resolved_at = None
    else:
        item.resolved_by = user
        item.resolved_at = timezone.now()
    item.save(update_fields=["status", "resolution_note", "resolved_by", "resolved_at"])
    return item
