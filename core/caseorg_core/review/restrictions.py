"""Creating and lifting confidentiality/use restrictions with an append-only change log.

``Restriction`` keeps its current state (``active``, ``lifted_at``, ``lifted_by``, ``lift_reason``) so policy
checks and existing callers stay unchanged. Every creation and lift also appends a ``RestrictionChange`` row
and records an activity-log entry inside the same transaction.
"""

from __future__ import annotations

from django.db import transaction
from django.utils import timezone

from caseorg_core import audit
from caseorg_core.audit import actions
from caseorg_core.cases.models import Proceeding
from caseorg_core.documents.models import Acquisition, EvidenceItem

from . import copy_protection
from .models import Restriction, RestrictionChange


@transaction.atomic
def create_restriction(
    *,
    item: EvidenceItem | None = None,
    acquisition: Acquisition | None = None,
    category: str,
    proceedings: list[Proceeding] | tuple[Proceeding, ...] = (),
    audience: str = Restriction.Audience.ALL,
    basis: str = "",
    other_text: str = "",
    effective_from=None,
    effective_to=None,
    user,
    at=None,
    pass_on: bool = True,
) -> Restriction:
    """Create a restriction, append its initial RestrictionChange row, and audit the action. Copies of the item in the
    same cases get it too; ``passed_to`` on the result names them."""
    proceedings = list(proceedings)
    r = Restriction.objects.create(
        item=item,
        acquisition=acquisition,
        category=category,
        audience=audience,
        basis=basis,
        other_text=other_text,
        effective_from=effective_from,
        effective_to=effective_to,
        created_by=user,
    )
    if proceedings:
        r.proceedings.set(proceedings)
    RestrictionChange.objects.create(
        restriction=r,
        action=RestrictionChange.Action.CREATED,
        reason=basis,
        changed_by=user,
        changed_at=at or r.created_at,
    )
    _audit_restriction(user, actions.RESTRICTION_ADDED, r, proceedings)
    r.passed_to = copy_protection.pass_on_restriction(r, proceedings, user) if pass_on else []
    return r


@transaction.atomic
def lift_restriction(restriction: Restriction, *, reason: str = "", user, at=None) -> Restriction:
    """Lift an active restriction, append a RestrictionChange row, and audit the action."""
    r = (
        Restriction.objects.select_for_update(of=("self",))
        .select_related("item", "acquisition__evidence_item")
        .get(pk=restriction.pk)
    )
    if not r.active:
        raise ValueError("This restriction is already lifted.")
    at = at or timezone.now()
    reason = str(reason or "")[:2000]
    r.active = False
    r.lifted_at = at
    r.lifted_by = user
    r.lift_reason = reason
    r.save(update_fields=["active", "lifted_at", "lifted_by", "lift_reason"])
    RestrictionChange.objects.create(
        restriction=r,
        action=RestrictionChange.Action.LIFTED,
        reason=reason,
        changed_by=user,
        changed_at=at,
    )
    _audit_restriction(user, actions.RESTRICTION_LIFTED, r, list(r.proceedings.all()))
    return r


def latest_change(restriction: Restriction) -> RestrictionChange | None:
    return restriction.changes.select_related("changed_by").order_by("-changed_at", "-id").first()


def change_json(change: RestrictionChange | None) -> dict | None:
    if change is None:
        return None
    return {
        "id": change.id,
        "action": change.action,
        "reason": change.reason,
        "changed_at": change.changed_at,
        "changed_by": change.changed_by.get_username() if change.changed_by_id else None,
    }


def _audit_restriction(user, action: str, r: Restriction, proceedings: list[Proceeding]) -> None:
    # Basis and reasons stay on the restriction/change row; the activity log keeps identifiers only.
    audit.record(
        user,
        action,
        target=r.item or r.acquisition.evidence_item,
        proceeding=proceedings[0] if len(proceedings) == 1 else None,
        detail={
            "restriction": r.id,
            "category": r.category,
            "audience": r.audience,
            "acquisition": r.acquisition_id,
            "cases": [p.code for p in proceedings],
        },
    )
