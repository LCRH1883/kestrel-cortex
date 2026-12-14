"""Moving an evidence item out of a case: to another case, or back to the Evidence Inbox.

Nothing is deleted. Each permission to use the item here is revoked with the user's reason (and logged, like
**Revoke use in this case**); moving to another case first approves the same copies there. Records that already used
the item here (frozen binder editions, exhibits, filed documents) keep it, and are listed in the result.
"""

from __future__ import annotations

from django.db import transaction

from caseorg_core import audit
from caseorg_core.audit import actions
from caseorg_core.cases.models import Proceeding
from caseorg_core.correspondence.services import sorting
from caseorg_core.documents import kept_uses
from caseorg_core.documents.models import EvidenceItem, UseGrant

from . import grants, services
from .models import InboxEntry

INBOX = "inbox"


class MoveError(ValueError):
    pass


@transaction.atomic
def move_item(proceeding: Proceeding, item: EvidenceItem, *, to: str, reason: str, user) -> dict:
    """Move ``item`` from ``proceeding`` to the case coded ``to``, or to the Inbox when ``to`` is ``"inbox"``."""
    reason = (reason or "").strip()
    if not reason:
        raise MoveError("Give a reason: it is kept with the change.")
    here = list(
        UseGrant.objects.select_related("acquisition__evidence_item")
        .filter(proceeding=proceeding, acquisition__evidence_item=item, status=UseGrant.Status.APPROVED)
        .order_by("id")
    )
    if here and item.area == sorting.AREA:
        # An email leaves the case with its attachments (moving it assigns them to the other case with it).
        parts = [a for a in sorting.with_parts([g.acquisition for g in here]) if a.evidence_item_id != item.id]
        here += list(
            UseGrant.objects.select_related("acquisition__evidence_item")
            .filter(proceeding=proceeding, acquisition__in=parts, status=UseGrant.Status.APPROVED)
            .order_by("id")
        )
    if not here:
        raise MoveError(f"{item.label} is not in {proceeding.code}.")

    target = None
    if to != INBOX:
        target = Proceeding.objects.filter(code=to).first()
        if target is None:
            raise MoveError("That case does not exist.")
        if target.pk == proceeding.pk:
            raise MoveError(f"{item.label} is already in {proceeding.code}.")
        for g in [g for g in here if g.acquisition.evidence_item_id == item.id]:
            services.assign(
                [g.acquisition], target, purpose=g.purpose, audience=g.audience, user=user,
                basis=f"Moved from {proceeding.code}: {reason}", rationale=reason,
            )

    kept = kept_uses.found(proceeding, item)
    for g in here:
        grants.revoke(g, reason=f"Moved to {target.code if target else 'the Inbox'}: {reason}", user=user)
    if target is None:
        # Back in the Inbox to be sorted again, unless another case still uses the copy.
        for g in here:
            still_used = UseGrant.objects.filter(acquisition=g.acquisition, status=UseGrant.Status.APPROVED).exists()
            if not still_used:
                services.set_status(g.acquisition, InboxEntry.Status.UNREVIEWED, user)

    audit.record(
        user, actions.EVIDENCE_MOVED, target=item, proceeding=proceeding,
        detail={"to": target.code if target else INBOX},
    )
    return {"label": item.label, "to": target.code if target else INBOX, "kept": kept}
