"""Claim order (it sets report order) and how many chronology events each claim has."""

from __future__ import annotations

from django.db import transaction
from django.db.models import Count

from .models import ClaimIssue, Proceeding


def event_counts(proceeding: Proceeding) -> dict[int, int]:
    """{claim id: events linked to the claim}, counting only events that belong to this case."""
    from caseorg_core.chronology.models import ClaimEvent

    rows = (
        ClaimEvent.objects.filter(claim__proceeding=proceeding, event__links__proceeding=proceeding)
        .values("claim_id")
        .annotate(n=Count("event_id", distinct=True))
    )
    return {r["claim_id"]: r["n"] for r in rows}


class OrderError(ValueError):
    pass


@transaction.atomic
def set_order(proceeding: Proceeding, local_ids: list[str]) -> list[str]:
    """Number the claims 1, 2, 3… in the order given. Claims left out keep their place after the ones given."""
    if not isinstance(local_ids, list) or not all(isinstance(x, str) for x in local_ids):
        raise OrderError("local_ids must be a list of claim IDs.")
    if len(set(local_ids)) != len(local_ids):
        raise OrderError("A claim is listed twice.")
    claims = {c.local_id: c for c in ClaimIssue.objects.select_for_update().filter(proceeding=proceeding)}
    unknown = [x for x in local_ids if x not in claims]
    if unknown:
        raise OrderError(f"Not a claim in this case: {', '.join(unknown)}.")
    rest = [c.local_id for c in sorted(claims.values(), key=lambda c: (c.order, c.local_id)) if c.local_id not in local_ids]
    final = local_ids + rest
    for position, local_id in enumerate(final, start=1):
        claim = claims[local_id]
        if claim.order != position:
            ClaimIssue.objects.filter(pk=claim.pk).update(order=position)
    return final


def move(proceeding: Proceeding, local_id: str, step: int) -> list[str]:
    """Move one claim up (step -1) or down (step +1) in the current order."""
    current = list(ClaimIssue.objects.filter(proceeding=proceeding).order_by("order", "local_id")
                   .values_list("local_id", flat=True))
    if local_id not in current:
        raise OrderError("Not a claim in this case.")
    i = current.index(local_id)
    j = i + step
    if 0 <= j < len(current):
        current[i], current[j] = current[j], current[i]
    return set_order(proceeding, current)
