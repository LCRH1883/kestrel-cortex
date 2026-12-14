"""Evidence links and reasoning sources follow a passage when its item's file is replaced (``citations.carry``)."""

from __future__ import annotations

from caseorg_core.documents import scope

from .models import EvidenceUse


def uses_in_use(ids: set[int]) -> set[int]:
    return set(EvidenceUse.objects.filter(anchor_id__in=ids).values_list("anchor_id", flat=True))


def move_uses(old, new, version) -> int:
    """Each link moves with the copy of the new file this case may use; without one it stays on the earlier version."""
    moved = 0
    for use in EvidenceUse.objects.filter(anchor=old).select_related("proceeding"):
        copy = (
            scope.visible_acquisitions(use.proceeding)
            .filter(evidence_item_id=version.evidence_item_id, blob_id=version.blob_id)
            .order_by("created_at", "id")
            .first()
        )
        if copy is None:
            continue
        EvidenceUse.objects.filter(id=use.id).update(anchor=new, acquisition=copy)
        moved += 1
    return moved


def reasoning_in_use(ids: set[int]) -> set[int]:
    from caseorg_legal.analysis.models import ReasoningSource

    return set(ReasoningSource.objects.filter(anchor_id__in=ids).values_list("anchor_id", flat=True))


def move_reasoning(old, new, version) -> int:
    from caseorg_legal.analysis.models import ReasoningSource

    return ReasoningSource.objects.filter(anchor=old).update(anchor=new)
