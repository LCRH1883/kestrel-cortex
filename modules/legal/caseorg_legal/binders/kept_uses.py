"""For ``documents.kept_uses``: binder records of a case that already used an item and stay as they are.

Frozen binder editions and court exhibits are immutable; an exhibit copy of chat messages never changes and warns
instead (``chat_exhibit_links``). When use of the item in the case is withdrawn they are listed, not changed.
"""

from __future__ import annotations

from django.db.models import Count, Q

from .chat_exhibit_state import records
from .models import BinderEdition, BinderPlacement, CourtExhibit


def frozen_binder_anchor_counts(proceeding, anchor_ids: set[int]) -> dict[int, int]:
    """Count frozen binder placements referencing each anchor (read-only/immutable)."""
    if not anchor_ids:
        return {}
    rows = (
        BinderPlacement.objects.filter(
            anchor_id__in=anchor_ids,
            edition__binder__proceeding=proceeding,
            edition__status=BinderEdition.Status.FROZEN,
        )
        .values("anchor_id")
        .annotate(count=Count("id"))
    )
    return {row["anchor_id"]: row["count"] for row in rows}


def kept_uses(proceeding, item) -> list[dict]:
    versions = item.versions.values("id")
    out = []
    editions = (
        BinderEdition.objects.filter(binder__proceeding=proceeding, status=BinderEdition.Status.FROZEN)
        .filter(Q(leaves__version__in=versions) | Q(placements__version__in=versions))
        .select_related("binder").distinct().order_by("binder__title", "number")
    )
    for e in editions:
        out.append({"kind": "frozen_binder_edition", "label": f"{e.binder.title}, edition {e.number}", "blocks_delete": True,
                    "locked": True, "detail": f"Frozen binder edition {e.number} of {e.binder.title} already contains "
                    f"{item.label} and stays as it is."})
    exhibits = (CourtExhibit.objects.filter(proceeding=proceeding, evidence_item=item)
                .exclude(status=CourtExhibit.Status.WITHDRAWN).order_by("hearing", "designation"))
    for x in exhibits:
        at = f" at {x.hearing}" if x.hearing else ""
        out.append({"kind": "court_exhibit", "label": x.designation, "blocks_delete": True,
                    "detail": f"{x.designation}{at} ({x.get_status_display().lower()}) stays on the court record."})
    copies = (records().filter(proceeding=proceeding, source_rows__source_version__evidence_item=item)
              .distinct().order_by("created_at", "id"))
    for c in copies:
        out.append({"kind": "exhibit_copy", "label": c.evidence_item.label, "blocks_delete": True,
                    "detail": f"Exhibit copy {c.evidence_item.label} was made from {item.label}. It stays as it is "
                    "and now warns that its source was taken out of this case."})
    return out
