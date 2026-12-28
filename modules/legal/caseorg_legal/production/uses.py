"""For ``documents.item_uses``: the productions that include a file, and the privilege lists that name it."""

from __future__ import annotations

from collections import defaultdict

from caseorg_core.documents import item_uses

from .models import PrivilegeScheduleRow, ProductionEntry


def productions(user, proceeding, versions) -> dict[int, list[dict]]:
    wanted = item_uses.by_item(versions)
    out: dict[int, list[dict]] = defaultdict(list)
    entries = (ProductionEntry.objects.filter(edition__production__proceeding=proceeding, version_id__in=list(wanted))
               .select_related("edition__production")
               .order_by("edition__production__created_at", "edition__production_id", "edition__number"))
    for entry in entries:
        edition = entry.edition
        number = f" · {entry.production_number}" if entry.production_number else ""
        for item_id in wanted[entry.version_id]:
            out[item_id].append(item_uses.use(
                "production", item_uses.RECORDS, f"{edition.production.title}, edition {edition.number}",
                f"/c/{proceeding.code}/productions?edition={edition.id}", record=edition.id,
                detail=f"{'Production' if edition.is_frozen else 'Draft production'}{number}",
                locked=edition.is_frozen))
    return out


def privilege_lists(user, proceeding, versions) -> dict[int, list[dict]]:
    """The list, never its description or grounds. A row for a version that is hidden here is not mentioned."""
    out: dict[int, list[dict]] = defaultdict(list)
    rows = (PrivilegeScheduleRow.objects.filter(schedule__proceeding=proceeding, item_id__in=list(versions))
            .select_related("schedule").order_by("schedule__number", "order"))
    for row in rows:
        if row.version_id and row.version_id not in versions[row.item_id]:
            continue
        schedule = row.schedule
        out[row.item_id].append(item_uses.use(
            "privilege_list", item_uses.RECORDS, f"Privilege list, version {schedule.number}",
            f"/c/{proceeding.code}/productions?view=privilege&version={schedule.id}", record=schedule.id,
            detail=f"{schedule.get_status_display()} list, number {row.doc_number}", locked=schedule.is_approved))
    return out
