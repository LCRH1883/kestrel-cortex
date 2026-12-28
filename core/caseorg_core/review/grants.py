"""Withdrawing (revoking) a use grant, and approving it again.

A grant is permission to use one copy of an item in one case. Revoking it never deletes anything and never touches
the vault: the grant row gets the new status (with ``reviewed_at``/``reviewed_by``) and an append-only
``UseGrantChange`` row keeps the reason. Approving again is another change row, never an edit of an old one.

Revoking takes effect on the next read through ``documents.scope`` and ``review.policy``: the item leaves this case's
lists, searches and AI tools unless another approved grant still covers it. Records that already used the item and
are immutable stay as they are; ``documents.kept_uses`` lists them so the user knows.
"""

from __future__ import annotations

from django.db import transaction
from django.utils import timezone

from caseorg_core import audit
from caseorg_core.audit import actions
from caseorg_core.documents import kept_uses, scope
from caseorg_core.documents.models import CaseEvidence, UseGrant, UseGrantChange

REASON_REQUIRED = "Say why, in a few words. The reason is kept with the change."


class GrantChangeError(ValueError):
    pass


def record_change(grant: UseGrant, to_status: str, *, reason: str, user, at=None) -> UseGrantChange:
    """Set the grant's status and log the change. The caller holds the transaction."""
    at = at or timezone.now()
    change = UseGrantChange.objects.create(
        grant=grant, from_status=grant.status, to_status=to_status, reason=reason, changed_by=user, changed_at=at,
    )
    grant.status = to_status
    grant.reviewed_at = at
    grant.reviewed_by = user
    grant.save(update_fields=["status", "reviewed_at", "reviewed_by"])
    return change


def _locked(grant: UseGrant) -> UseGrant:
    return UseGrant.objects.select_for_update().select_related("acquisition__evidence_item", "proceeding").get(
        pk=grant.pk
    )


def _reason(reason) -> str:
    reason = reason.strip() if isinstance(reason, str) else ""
    if not reason:
        raise GrantChangeError(REASON_REQUIRED)
    return reason


@transaction.atomic
def revoke(grant: UseGrant, *, reason, user) -> dict:
    """Withdraw an approved grant. Refused without a reason, or when the grant is not approved."""
    reason = _reason(reason)
    grant = _locked(grant)
    if grant.status != UseGrant.Status.APPROVED:
        raise GrantChangeError(
            f"This permission is {grant.get_status_display().lower()}: only an approved one can be revoked."
        )
    change = record_change(grant, UseGrant.Status.REVOKED, reason=reason, user=user)
    item, proceeding = grant.acquisition.evidence_item, grant.proceeding
    _audit(user, actions.GRANT_REVOKED, grant, change)
    return {
        "grant": grant_json(grant, change),
        "label": item.label,
        # Another approved copy or purpose can keep the item in this case.
        "still_in_case": scope.visible_items(proceeding).filter(pk=item.pk).exists(),
        "kept": kept_uses.found(proceeding, item),
    }


@transaction.atomic
def approve(grant: UseGrant, *, reason, user) -> dict:
    """Approve a revoked (or pending) grant again, with a reason. Refused when it is already approved."""
    from .services import assign_warnings  # services imports record_change from here

    reason = _reason(reason)
    grant = _locked(grant)
    if grant.status == UseGrant.Status.APPROVED:
        raise GrantChangeError("This permission is already approved.")
    item = grant.acquisition.evidence_item
    if (item.proceeding_id not in (None, grant.proceeding_id)
            and not CaseEvidence.objects.filter(proceeding=grant.proceeding, evidence_item=item).exists()):
        # Taken out of this case and since filed in another one (documents.release): it is no longer this case's.
        raise GrantChangeError("This item was filed in another case since. File it here again from the Inbox.")
    change = record_change(grant, UseGrant.Status.APPROVED, reason=reason, user=user)
    _audit(user, actions.GRANT_APPROVED, grant, change)
    return {
        "grant": grant_json(grant, change),
        "label": grant.acquisition.evidence_item.label,
        "warnings": assign_warnings(grant.acquisition, grant.proceeding),
    }


def _audit(user, action: str, grant: UseGrant, change: UseGrantChange) -> None:
    # The reason is the user's own words about the item; the log keeps only that one was given (it stays on the change).
    audit.record(user, action, target=grant.acquisition.evidence_item, proceeding=grant.proceeding,
                 detail={"grant": grant.id, "change_id": change.id, "from": change.from_status, "to": change.to_status,
                         "purpose": grant.purpose, "audience": grant.audience})


def latest_change(grant: UseGrant) -> UseGrantChange | None:
    return grant.changes.select_related("changed_by").order_by("-changed_at", "-id").first()


def change_json(change: UseGrantChange | None) -> dict | None:
    if change is None:
        return None
    return {
        "id": change.id,
        "from_status": change.from_status,
        "to_status": change.to_status,
        "reason": change.reason,
        "changed_at": change.changed_at,
        "changed_by": change.changed_by.get_username() if change.changed_by_id else None,
    }


def grant_json(grant: UseGrant, change: UseGrantChange | None = None) -> dict:
    return {
        "id": grant.id,
        "proceeding": grant.proceeding.code,
        "acquisition_id": grant.acquisition_id,
        "purpose": grant.purpose,
        "purpose_label": grant.get_purpose_display(),
        "audience": grant.audience,
        "audience_label": grant.get_audience_display(),
        "status": grant.status,
        "basis": grant.basis,
        "reviewed_at": grant.reviewed_at,
        "latest_change": change_json(change or latest_change(grant)),
    }
