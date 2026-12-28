"""A copy of a file starts with the privilege tag and restrictions of its original, whichever way it is copied."""

from __future__ import annotations

from django.db.models import Q
from django.utils import timezone

from caseorg_core.cases.models import Proceeding

from .models import EvidenceItem


def carry_safeguards(
    source_item: EvidenceItem,
    target_item: EvidenceItem,
    *,
    source_proceeding: Proceeding,
    target_proceeding: Proceeding,
    user,
    also: Proceeding | None = None,
) -> None:
    """Carry holding privilege assessments and restrictions onto the target copy: those that apply everywhere, in the
    source case, or in ``also`` (when a shared item is split, the case that is getting its own copy)."""
    from caseorg_core.review import policy, services
    from caseorg_core.review import restrictions as restriction_service
    from caseorg_core.review.models import PrivilegeAssessment, Restriction

    cases = [source_proceeding] if also is None else [source_proceeding, also]

    # Carry current holding privilege assessments (never drop privilege protection on transfer).
    holds = (
        policy.current_assessments()
        .filter(item=source_item, state__in=PrivilegeAssessment.HOLDING)
        .filter(
            proceeding__in=cases,
        )
        | policy.current_assessments().filter(
            item=source_item, state__in=PrivilegeAssessment.HOLDING, proceeding__isnull=True,
        )
    ).distinct().order_by("id")
    # Pick the most restrictive holding state to apply to the new copy.
    order = {
        PrivilegeAssessment.State.ASSERTED: 3,
        PrivilegeAssessment.State.DISPUTED: 2,
        PrivilegeAssessment.State.POTENTIAL: 1,
    }
    best = max(holds, key=lambda a: (order.get(a.state, 0), a.id), default=None)
    if best is not None:
        services.record_assessment(
            item=target_item,
            user=user,
            state=best.state,
            grounds=list(best.grounds or []),
            other_ground=best.other_ground,
            private_rationale=best.private_rationale,
            approved_public_description=best.approved_public_description,
            proceeding=target_proceeding,
        )

    # Restrictions on the item or any copy of it, including ones that only start later: the copy outlives today.
    active = Restriction.objects.filter(
        Q(item=source_item) | Q(acquisition__evidence_item=source_item),
        Q(effective_to__isnull=True) | Q(effective_to__gte=timezone.localdate()),
        Q(proceedings=None) | Q(proceedings__in=cases),
        active=True,
    ).distinct().order_by("id")
    seen: set[tuple] = set()
    for r in active:
        sig = (r.category, r.audience, r.basis, r.other_text, r.effective_from, r.effective_to)
        if sig in seen:
            continue
        seen.add(sig)
        restriction_service.create_restriction(
            item=target_item,
            acquisition=None,
            category=r.category,
            proceedings=[target_proceeding],
            audience=r.audience,
            basis=r.basis or f"Carried from {source_proceeding.code} ({source_item.label})",
            other_text=r.other_text,
            effective_from=r.effective_from,
            effective_to=r.effective_to,
            user=user,
        )
