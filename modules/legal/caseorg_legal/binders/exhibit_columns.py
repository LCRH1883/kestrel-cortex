"""The Exhibit column of the evidence list: the court exhibit number a hearing gave each item.

Registered with ``documents.item_columns`` from BindersConfig.ready(). Items arrive already scoped to the
proceeding; only this proceeding's exhibits are read, and withdrawn ones are left out.
"""

from .models import CourtExhibit


def exhibit_columns(proceeding, items) -> dict[int, dict]:
    ids = [item.pk for item in items]
    exhibits = (
        CourtExhibit.objects.filter(proceeding=proceeding, evidence_item_id__in=ids)
        .exclude(status=CourtExhibit.Status.WITHDRAWN)
        .order_by("evidence_item_id", "id")
    )
    out: dict[int, dict] = {}
    for exhibit in exhibits:
        row = out.setdefault(exhibit.evidence_item_id, {"exhibit": "", "exhibits": []})
        row["exhibits"].append({
            "designation": exhibit.designation, "hearing": exhibit.hearing, "status": exhibit.status,
        })
    for row in out.values():
        # A number actually marked at a hearing wins over a proposed one.
        marked = [e for e in row["exhibits"] if e["status"] == CourtExhibit.Status.MARKED]
        row["exhibit"] = (marked or row["exhibits"])[0]["designation"]
    return out
