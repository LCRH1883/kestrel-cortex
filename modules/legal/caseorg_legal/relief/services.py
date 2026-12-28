"""Relief sought: stable R-numbers, claim links, who seeks it and against whom, and order."""

from __future__ import annotations

import re

from django.db import transaction
from django.db.models import Max

from caseorg_core.cases.groups import side_payload
from caseorg_core.cases.models import ClaimIssue, Joinder, Proceeding
from caseorg_core.cases.parties import replace_selection

from .models import ReliefClaim, ReliefParty, ReliefResponse, ReliefSought


class ReliefError(ValueError):
    """A change the rules refuse; the message is shown to the user."""


def next_local_id(proceeding: Proceeding) -> str:
    """Next "R<n>" after the highest in the case (as claims' A-numbers). Reordering never renumbers."""
    numbers = [
        int(m.group(1))
        for lid in ReliefSought.objects.filter(proceeding=proceeding).values_list("local_id", flat=True)
        if (m := re.fullmatch(r"R(\d+)", lid))
    ]
    return f"R{max(numbers, default=0) + 1}"


def relief_payload(item: ReliefSought) -> dict:
    links = item.party_links.all()
    return {
        "id": item.id,
        "local_id": item.local_id,
        "kind": item.kind,
        "kind_label": item.get_kind_display(),
        "wording": item.wording,
        "amount": None if item.amount is None else str(item.amount),
        "currency": item.currency,
        "status": item.status,
        "status_label": item.get_status_display(),
        "order": item.order,
        "notes": item.notes,
        "calculation": item.calculation,
        "claims": [
            {"local_id": l.claim.local_id, "title": l.claim.title}
            for l in item.claim_links.select_related("claim").order_by("claim__order", "claim__id")
        ],
        "sides": {
            ReliefParty.Relation.SOUGHT_BY: side_payload(
                links.filter(relation=ReliefParty.Relation.SOUGHT_BY), Joinder.NOT_STATED
            ),
            ReliefParty.Relation.AGAINST: side_payload(
                links.filter(relation=ReliefParty.Relation.AGAINST), item.against_joinder
            ),
        },
        "answered": item.responses.exclude(stance=ReliefResponse.Stance.NOT_ANSWERED).count(),
    }


def _claims(proceeding: Proceeding, local_ids: list[str]) -> list[ClaimIssue]:
    found = list(ClaimIssue.objects.filter(proceeding=proceeding, local_id__in=local_ids))
    if len(found) != len(set(local_ids)):
        raise ReliefError("Every linked claim must be in this case.")
    return found


def _set_claims(item: ReliefSought, local_ids: list[str]) -> None:
    wanted = {c.id for c in _claims(item.proceeding, local_ids)}
    item.claim_links.exclude(claim_id__in=wanted).delete()
    have = set(item.claim_links.values_list("claim_id", flat=True))
    ReliefClaim.objects.bulk_create([ReliefClaim(relief=item, claim_id=cid) for cid in wanted - have])


@transaction.atomic
def create_relief(proceeding: Proceeding, fields: dict, claims: list[str] = ()) -> ReliefSought:
    # Lock the case row so two requests can't take the same R-number.
    Proceeding.objects.select_for_update().filter(pk=proceeding.pk).first()
    top = ReliefSought.objects.filter(proceeding=proceeding).aggregate(m=Max("order"))["m"] or 0
    item = ReliefSought.objects.create(
        proceeding=proceeding, local_id=next_local_id(proceeding), order=top + 1, **fields
    )
    _set_claims(item, list(claims))
    return item


@transaction.atomic
def update_relief(item: ReliefSought, fields: dict, claims: list[str] | None = None) -> ReliefSought:
    for name, value in fields.items():
        setattr(item, name, value)
    item.save()
    if claims is not None:
        _set_claims(item, claims)
    return item


@transaction.atomic
def set_side(item: ReliefSought, relation: str, *, party_ids: list[int], group_ids: list[int], joinder: str | None) -> None:
    if relation not in ReliefParty.Relation.values:
        raise ReliefError("Unknown side.")
    if joinder is not None:
        if joinder not in Joinder.values:
            raise ReliefError("Unknown joinder.")
        if relation == ReliefParty.Relation.AGAINST:
            ReliefSought.objects.filter(pk=item.pk).update(against_joinder=joinder)
    try:
        replace_selection(
            item.party_links.filter(relation=relation),
            lambda **target: ReliefParty(relief=item, relation=relation, **target),
            proceeding_id=item.proceeding_id,
            party_ids=party_ids,
            group_ids=group_ids,
        )
    except ValueError as exc:
        raise ReliefError(str(exc)) from None


@transaction.atomic
def reorder(proceeding: Proceeding, local_ids: list[str]) -> None:
    items = {r.local_id: r for r in ReliefSought.objects.filter(proceeding=proceeding)}
    if sorted(local_ids) != sorted(items):
        raise ReliefError("List every relief item in this case once.")
    for n, lid in enumerate(local_ids, start=1):
        if items[lid].order != n:
            ReliefSought.objects.filter(pk=items[lid].pk).update(order=n)


def delete_relief(item: ReliefSought) -> None:
    if item.responses.exclude(stance=ReliefResponse.Stance.NOT_ANSWERED).exists():
        raise ReliefError("Another party has answered this item. Mark it Abandoned instead, so the answer keeps its context.")
    if item.ruling_links.exists():
        raise ReliefError("A court ruling is linked to this item on a proof map. Remove that link first, or mark the "
                          "item Abandoned instead.")
    item.delete()
