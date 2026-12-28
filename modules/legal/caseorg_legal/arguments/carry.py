"""Evidence links and reasoning sources follow a passage when its item's file is replaced (``citations.carry``)."""

from __future__ import annotations

from django.db.models import Count, Exists, Q

from caseorg_core.citations import carry as passage_carry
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

    cases = passage_carry.cases_with(version)
    return ReasoningSource.objects.filter(
        Q(inference__proceeding__in=cases) | Q(challenge__proceeding__in=cases), anchor=old).update(anchor=new)


def review_uses(proceeding):
    from .services import accepted_link_basis, scoped_uses

    return scoped_uses(proceeding).filter(~Exists(accepted_link_basis(proceeding)))


def review_pinned_use_counts(proceeding, anchor_ids):
    from .services import accepted_link_basis, scoped_uses

    # Moving these uses would detach them from the accepted proposal's grant policy.
    uses = scoped_uses(proceeding, Exists(accepted_link_basis(proceeding)), anchor_id__in=anchor_ids)
    counts = uses.order_by().values("anchor_id").annotate(count=Count("pk"))
    return {row["anchor_id"]: row["count"] for row in counts}


def review_reasoning(proceeding):
    from caseorg_legal.analysis.models import ReasoningSource

    return ReasoningSource.objects.filter(Q(inference__proceeding=proceeding) | Q(challenge__proceeding=proceeding))


def review_positions(proceeding):
    from caseorg_legal.analysis.models import PropositionPosition

    return PropositionPosition.objects.filter(proposition__proceeding=proceeding, anchor__isnull=False)
