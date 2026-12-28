"""Moving an evidence item out of a case: to another case, or back to the Evidence Inbox.

Nothing is deleted. Each permission to use the item here is revoked with the user's reason (and logged, like
**Revoke use in this case**); moving to another case first approves the same copies there. Records that already used
the item here (frozen binder editions, exhibits, filed documents) keep it, and are listed in the result.

Taken back to the Inbox, the item can be filed in any other case and goes there whole, unless a case still needs it:
the result then says why (``not_released``), and filing it elsewhere is refused with the same reasons.
"""

from __future__ import annotations

from hashlib import sha256

from django.core import signing
from django.db import transaction

from caseorg_core import audit
from caseorg_core.audit import actions
from caseorg_core.cases.models import Proceeding
from caseorg_core.correspondence.services import sorting
from caseorg_core.documents import filing_history, kept_uses, release
from caseorg_core.documents.models import EvidenceItem, UseGrant

from . import grants, policy, services
from .models import InboxEntry

INBOX = "inbox"


class MoveError(ValueError):
    pass


def _plan(proceeding, item, to, user, *, lock):
    qs = UseGrant.objects.select_related("acquisition__evidence_item")
    if lock:
        qs = qs.select_for_update(of=("self", "acquisition"))
    here = list(
        qs.filter(proceeding=proceeding, acquisition__evidence_item=item, status=UseGrant.Status.APPROVED)
        .order_by("id")
    )
    # Resolve each root once. Target grants must use exactly the family that the
    # source case was able to preview, including reviewed historical repairs.
    families = {g.acquisition_id: [g.acquisition] for g in here}
    if here and item.area == sorting.AREA:
        for receipt_id, roots in families.items():
            families[receipt_id] = sorting.with_parts(roots, proceeding=proceeding, actor=user)
        part_ids = {part.pk for family in families.values() for part in family if part.evidence_item_id != item.pk}
        here += list(
            qs.filter(proceeding=proceeding, acquisition_id__in=part_ids, status=UseGrant.Status.APPROVED)
            .order_by("id")
        )
    if not here:
        raise MoveError(f"{item.label} is not in {proceeding.code}.")

    target = None
    if to != INBOX:
        target = Proceeding.objects.filter(code=to, trashed_at__isnull=True).first()
        if target is None:
            raise MoveError("That case does not exist.")
        if target.pk == proceeding.pk:
            raise MoveError(f"{item.label} is already in {proceeding.code}.")
    copies = {g.acquisition_id: g.acquisition for g in here}
    if any(not policy.decide(user, proceeding, acquisition=copy).allowed for copy in copies.values()):
        raise MoveError("A copy is unavailable. Review the filing before continuing.")
    if target and item.area == sorting.AREA:
        approved = {(g.acquisition_id, g.purpose, g.audience) for g in here}
        for grant in here:
            if grant.acquisition.evidence_item_id == item.id:
                if any((part.pk, grant.purpose, grant.audience) not in approved
                       for part in families[grant.acquisition_id]):
                    raise MoveError("An attachment lacks matching permission. Review the email before moving it.")
    retained = kept_uses.found(proceeding, item)
    roots = [copy for copy in copies.values() if copy.evidence_item_id == item.pk]
    report = {
        "source": proceeding.code, "destination": target.code if target else INBOX,
        "receipts": len(roots), "parts": len(copies) - len(roots),
        "origin_here": sum(copy.origin_proceeding_id == proceeding.pk for copy in roots),
        "origin_elsewhere": sum(copy.origin_proceeding_id not in (None, proceeding.pk) for copy in roots),
        "conditions": sum(bool(copy.conditions) for copy in copies.values()),
        "kept": retained,
    }
    stamps = [(g.pk, g.acquisition_id, g.acquisition.blob_id, g.acquisition.origin_proceeding_id,
               g.acquisition.conditions, g.reviewed_at, g.purpose, g.audience) for g in here]
    membership = sorted((root, sorted(part.pk for part in family)) for root, family in families.items())
    key = sha256(repr((user.pk, proceeding.pk, item.pk, item.area, target and target.pk, stamps, membership, report)).encode()).hexdigest()
    return here, target, report, key, families


SALT = "review.move.preview.v1"


def preview(proceeding, item, to, user):
    _, _, report, key, _ = _plan(proceeding, item, to, user, lock=False)
    return {**report, "preview": signing.dumps(key, salt=SALT)}


@transaction.atomic
def move_item(proceeding: Proceeding, item: EvidenceItem, *, to: str, reason: str, user, preview_token=None) -> dict:
    """Recheck exact access and any supplied preview before changing a grant."""
    if not isinstance(reason, str) or not reason.strip():
        raise MoveError("Give a reason: it is kept with the change.")
    reason = reason.strip()
    here, target, report, key, families = _plan(proceeding, item, to, user, lock=True)
    if preview_token is not None:
        try:
            if not isinstance(preview_token, str) or signing.loads(preview_token, salt=SALT, max_age=300) != key:
                raise signing.BadSignature()
        except signing.BadSignature:
            raise MoveError("The filing preview changed or expired. Preview it again.") from None
    new_label = None
    if target:
        from caseorg_core.documents import transfer

        root_acqs = list(dict.fromkeys(
            g.acquisition for g in here if g.acquisition.evidence_item_id == item.id
        ))
        copied = transfer.copy_item_to_case(
            source_proceeding=proceeding,
            target_proceeding=target,
            item=item,
            user=user,
            basis=f"Moved from {proceeding.code}: {reason}",
            source_acquisitions=root_acqs,
        )
        new_label = copied.target.label
        # Copy email attachments that were part of the previewed family.
        part_items = []
        seen_part_ids = {item.pk}
        for root_acq in root_acqs:
            for part_acq in families.get(root_acq.pk, []):
                if part_acq.evidence_item_id not in seen_part_ids:
                    seen_part_ids.add(part_acq.evidence_item_id)
                    part_items.append((part_acq.evidence_item, part_acq))
        copied_family = [copied]
        for part_item, part_acq in part_items:
            copied_family.append(
                transfer.copy_item_to_case(
                    source_proceeding=proceeding,
                    target_proceeding=target,
                    item=part_item,
                    user=user,
                    basis=f"Moved from {proceeding.code}: {reason}",
                    source_acquisitions=[part_acq],
                )
            )
        transfer.relink_copied_family(copied_family)

    kept = report["kept"]
    for g in here:
        grants.revoke(g, reason=f"Moved to {target.code if target else 'the Inbox'}: {reason}", user=user)
    if target is None:
        # Back in the Inbox to be sorted again, unless another case still uses the copy. This case stays the owner
        # until it is filed again (``documents.release``); say now whether it will then let go.
        for g in here:
            still_used = UseGrant.objects.filter(acquisition=g.acquisition, status=UseGrant.Status.APPROVED).exists()
            if not still_used:
                services.set_status(g.acquisition, InboxEntry.Status.UNREVIEWED, user)

    audit.record(
        user, actions.EVIDENCE_MOVED, target=item, proceeding=proceeding,
        detail={"to": target.code if target else INBOX, "new_label": new_label, **filing_history.audit_target(item)},
    )
    out = {"label": item.label, "to": target.code if target else INBOX, "kept": kept}
    if new_label is not None:
        out["new_label"] = new_label
    else:
        family = {g.acquisition.evidence_item_id: g.acquisition.evidence_item for g in here}
        family |= {a.evidence_item_id: a.evidence_item for parts in families.values() for a in parts}
        why = release.told_in(proceeding, release.holds(list(family.values())))
        out["released"], out["not_released"] = not why, why
    return out
