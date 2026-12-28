"""Evidence › Files view tabs: Not read, Part-read, No date yet and one per upload, with their counts.

Every row starts from ``documents.scope`` (only items permitted in the case) and the privilege side from the
review badges (``review.policy`` through ``scope.flags_for_items``): privilege is the user's own "not for court"
tag. Reading state is the signed-in person's own (``reading``). An upload is the ``ImportBatch`` the item's first
visible copy came in with.
"""

from __future__ import annotations

from caseorg_core.cases.models import Proceeding
from caseorg_core.documents import details, numbering, scope

from . import reading
from .models import ImportBatch

SIDES = ("court", "privileged", "all")
READING = ("unreviewed", "part_read")
PRIVILEGED = "privilege_asserted"


class FilterError(ValueError):
    pass


class BatchTaken(ValueError):
    pass


# --------------------------------------------------------------------------- per-row facts


def uploads(proceeding: Proceeding, item_ids: list[int]) -> dict[int, dict]:
    """{item id: {id, created_at, source_type}} for items whose first visible copy came in with an upload."""
    first = (
        scope.visible_acquisitions(proceeding)
        .filter(evidence_item_id__in=item_ids)
        .order_by("evidence_item_id", "created_at", "pk")
        .distinct("evidence_item_id")
        .values_list("evidence_item_id", "inbox_entry__batch_id", "inbox_entry__batch__created_at",
                     "inbox_entry__batch__source_type")
    )
    return {
        item_id: {"id": batch_id, "created_at": created_at, "source_type": source_type}
        for item_id, batch_id, created_at, source_type in first
        if batch_id
    }


def reading_states(user, proceeding: Proceeding) -> dict[str, str]:
    """{label: "part_read" | "complete"} for items this person has seen a page of; others are unreviewed."""
    states = {}
    for row in reading.case_progress(user, proceeding):
        if row["pages_seen"]:
            states[row["label"]] = "complete" if row["complete"] else "part_read"
    return states


def dated(row: dict) -> bool:
    """The date the Document date column shows: the user's, or an email's or chat's own date."""
    return bool((row.get("details") or {}).get("document_date") or row.get("document_date"))


def side_of(row: dict) -> str:
    return "privileged" if any(f.get("code") == PRIVILEGED for f in row.get("flags") or []) else "court"


# --------------------------------------------------------------------------- filters


def parse(params) -> dict:
    """The view-tab filters from query parameters; raises FilterError on a value the list cannot apply."""
    out: dict = {}
    if view := params.get("view"):
        if view not in SIDES:
            raise FilterError("Choose which evidence to show: court, privileged or all.")
        out["view"] = view
    if state := params.get("reading"):
        if state not in READING:
            raise FilterError("Reading must be 'unreviewed' or 'part_read'.")
        out["reading"] = state
    if undated := params.get("undated"):
        if undated != "1":
            raise FilterError("'undated' must be 1.")
        out["undated"] = True
    if upload := params.get("upload"):
        if not upload.isdigit():
            raise FilterError("The upload must be a number.")
        out["upload"] = int(upload)
    return out


def matches(row: dict, filters: dict, states: dict[str, str]) -> bool:
    view = filters.get("view", "all")
    if view != "all" and side_of(row) != view:
        return False
    if (state := filters.get("reading")) and states.get(row["label"], "unreviewed") != state:
        return False
    if filters.get("undated") and dated(row):
        return False
    if (upload := filters.get("upload")) is not None and (row.get("upload") or {}).get("id") != upload:
        return False
    return True


def apply(user, proceeding: Proceeding, rows: list[dict], filters: dict) -> list[dict]:
    if not filters:
        return rows
    states = reading_states(user, proceeding) if "reading" in filters else {}
    return [row for row in rows if matches(row, filters, states)]


# --------------------------------------------------------------------------- counts


def counts(user, proceeding: Proceeding, view: str = "court") -> dict:
    """Tab counts for one privilege side, over the same scoped evidence the list shows."""
    if view not in SIDES:
        raise FilterError("Choose which evidence to show: court, privileged or all.")
    items = list(scope.visible_items(proceeding).filter(area=numbering.EVIDENCE_AREA))
    flags = scope.flags_for_items(proceeding, items)
    batches = uploads(proceeding, [i.pk for i in items])
    derived = details.derived_for(items)
    rows = [
        {"label": i.label, "document_date": i.document_date or derived.get(i.pk, {}).get("document_date"),
         "flags": flags.get(i.pk, []), "upload": batches.get(i.pk)}
        for i in items
    ]
    rows = [r for r in rows if matches(r, {"view": view}, {})]
    states = reading_states(user, proceeding)
    per_upload: dict[int, dict] = {}
    for row in rows:
        if upload := row["upload"]:
            per_upload.setdefault(upload["id"], {**upload, "count": 0})["count"] += 1
    return {
        "view": view,
        "total": len(rows),
        "unreviewed": sum(1 for r in rows if r["label"] not in states),
        "part_read": sum(1 for r in rows if states.get(r["label"]) == "part_read"),
        "undated": sum(1 for r in rows if not dated(r)),
        "uploads": sorted(per_upload.values(), key=lambda u: (u["created_at"], u["id"]), reverse=True),
    }


# --------------------------------------------------------------------------- uploads from a case


def upload_batch(user, key: str) -> ImportBatch:
    """The batch grouping files added together from one Add files drawer (``key`` chosen by the client)."""
    batch, _ = ImportBatch.objects.get_or_create(
        request_id=key, defaults={"initiated_by": user, "source_type": ImportBatch.SourceType.UPLOAD},
    )
    if batch.initiated_by_id != user.pk:
        raise BatchTaken("This upload is already in use.")
    return batch
