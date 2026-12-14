"""Review actions: assign inbox copies to a proceeding, record decisions, superseding.

Assignment is the explicit reviewer decision that creates an approved UseGrant.
Every write here is transactional; previews (`plan_assign`) write nothing.
"""

from __future__ import annotations

from django.db import transaction
from django.utils import timezone

from caseorg_core import audit
from caseorg_core.audit import actions
from caseorg_core.cases.models import Proceeding
from caseorg_core.documents.models import Acquisition, CaseEvidence, DocumentVersion, EvidenceItem, UseGrant, UseGrantChange

from . import policy
from .grants import record_change
from .models import InboxEntry, PrivilegeAssessment, ReviewDecision


def entry_for(acquisition: Acquisition) -> InboxEntry:
    """Inbox entry of an acquisition (created if an older copy predates the inbox)."""
    try:
        return acquisition.inbox_entry
    except InboxEntry.DoesNotExist:
        granted = acquisition.grants.filter(status=UseGrant.Status.APPROVED).exists()
        entry, _ = InboxEntry.objects.get_or_create(
            acquisition=acquisition,
            defaults={"intake_status": InboxEntry.Status.CLASSIFIED if granted else InboxEntry.Status.UNREVIEWED},
        )
    return entry


# ---------------------------------------------------------------- assign


def plan_assign(acquisitions: list[Acquisition], proceeding: Proceeding, purpose: str, audience: str) -> list[dict]:
    """What assigning these copies would do, with plain-language warnings. Writes nothing."""
    rows = []
    for acq in acquisitions:
        item = acq.evidence_item
        grant = UseGrant.objects.filter(
            acquisition=acq, proceeding=proceeding, purpose=purpose, audience=audience
        ).first()
        if grant is None:
            action = "create_grant"
        elif grant.status == UseGrant.Status.APPROVED:
            action = "already_approved"
        else:
            action = "approve_existing"
        rows.append(
            {
                "acquisition_id": acq.id,
                "label": item.label,
                "title": item.title,
                "original_filename": acq.original_filename,
                "intake_status": (
                    acq.inbox_entry.intake_status if hasattr(acq, "inbox_entry")
                    else InboxEntry.Status.CLASSIFIED if acq.grants.filter(status=UseGrant.Status.APPROVED).exists()
                    else InboxEntry.Status.UNREVIEWED
                ),
                "action": action,
                "warnings": assign_warnings(acq, proceeding),
            }
        )
    return rows


def assign_warnings(acq: Acquisition, proceeding: Proceeding) -> list[str]:
    item = acq.evidence_item
    warnings = []
    flags = {f["code"] for f in policy.flags_for(None, item)}
    if policy.SEALED in flags:
        warnings.append("Marked sealed: it stays hidden from case work even after assigning.")
    if flags & {policy.PRIVILEGE_ASSERTED, policy.PRIVILEGE_POTENTIAL, policy.PRIVILEGE_DISPUTED}:
        warnings.append("Marked privileged: it stays usable in your own work but is kept out of court binders, "
                        "exhibits and hosted AI.")
    if policy.FAMILY_HOLD in flags:
        warnings.append("Its email or one of its attachments is marked privileged or restricted. "
                        "This item keeps its own tag.")
    if policy.RESTRICTED in flags:
        warnings.append("Has an active use restriction.")
    if acq.origin_proceeding_id and acq.origin_proceeding_id != proceeding.id:
        warnings.append(
            f"This copy was produced in {acq.origin_proceeding.code}. Check any implied undertaking "
            f"before using it in {proceeding.code}."
        )
    if acq.conditions:
        warnings.append(f"Conditions recorded on this copy: {acq.conditions[:200]}")
    fam = policy.family_members(item)
    n_children, n_parents = len(fam["children"]), len(fam["parents"])
    if item.area == "correspondence":
        # Correspondence is sorted with its attachments (correspondence.services.sorting).
        if n_children:
            warnings.append(f"Its {n_children} attachment(s) go with it.")
        return warnings
    if n_children:
        warnings.append(f"Has {n_children} attachment(s)/part(s). They are not assigned automatically; review each one.")
    if n_parents:
        warnings.append("Is an attachment/part of another item. The parent is not assigned automatically.")
    return warnings


@transaction.atomic
def assign(
    acquisitions: list[Acquisition],
    proceeding: Proceeding,
    *,
    purpose: str,
    audience: str,
    user,
    basis: str = "",
    relevance: str = ReviewDecision.Relevance.POTENTIALLY_RELEVANT,
    rationale: str = "",
) -> list[dict]:
    from caseorg_core.correspondence.services.sorting import with_parts

    plan = plan_assign(acquisitions, proceeding, purpose, audience)
    now = timezone.now()
    # An email goes to the case with its attachments; evidence is assigned one item at a time.
    for acq in with_parts(acquisitions):
        grant, created = UseGrant.objects.get_or_create(
            acquisition=acq, proceeding=proceeding, purpose=purpose, audience=audience,
            defaults={"status": UseGrant.Status.PENDING},
        )
        if grant.status != UseGrant.Status.APPROVED:
            grant.basis = basis or "Assigned from the Evidence Inbox"
            if created:
                grant.status = UseGrant.Status.APPROVED
                grant.reviewed_at = now
                grant.reviewed_by = user
                grant.save()
                UseGrantChange.objects.create(
                    grant=grant,
                    from_status="",
                    to_status=UseGrant.Status.APPROVED,
                    reason=grant.basis,
                    changed_by=user,
                    changed_at=now,
                )
            else:
                # A revoked or pending grant approved again: logged like any other change of status.
                grant.save(update_fields=["basis"])
                record_change(grant, UseGrant.Status.APPROVED, reason=grant.basis, user=user, at=now)
        CaseEvidence.objects.get_or_create(
            proceeding=proceeding, evidence_item=acq.evidence_item,
            defaults={"placed_in": "correspondence" if acq.evidence_item.area == "correspondence" else ""},
        )
        record_decision(
            item=acq.evidence_item, proceeding=proceeding, purpose=purpose, relevance=relevance,
            rationale=rationale, user=user,
        )
        set_status(acq, InboxEntry.Status.CLASSIFIED, user)
    return plan


def set_status(acq: Acquisition, status: str, user, notes: str | None = None) -> InboxEntry:
    entry = entry_for(acq)
    entry.intake_status = status
    if notes is not None:
        entry.notes = notes
    entry.updated_by = user
    entry.save()
    return entry


# ---------------------------------------------------------------- append-only decisions


def record_decision(
    *, item: EvidenceItem, user, relevance: str, version: DocumentVersion | None = None,
    proceeding: Proceeding | None = None, purpose: str = "", rationale: str = "",
) -> ReviewDecision:
    with transaction.atomic():
        EvidenceItem.objects.select_for_update().filter(pk=item.pk).first()  # serialize per item
        current = (
            ReviewDecision.objects.filter(item=item, version=version, proceeding=proceeding, purpose=purpose, superseded_by__isnull=True)
            .order_by("-reviewed_at", "-id")
            .first()
        )
        return ReviewDecision.objects.create(
            item=item, version=version, proceeding=proceeding, purpose=purpose, relevance=relevance,
            rationale=rationale, reviewer=user, reviewed_at=timezone.now(), supersedes=current,
        )


def record_assessment(
    *, item: EvidenceItem, user, state: str, grounds: list[str] | None = None, other_ground: str = "",
    private_rationale: str = "", approved_public_description: str = "",
    version: DocumentVersion | None = None, acquisition: Acquisition | None = None,
    proceeding: Proceeding | None = None,
) -> PrivilegeAssessment:
    """New current assessment for this subject (item + optional version/acquisition/proceeding).
    Grounds are recorded only on this item - never copied to family members."""
    with transaction.atomic():
        EvidenceItem.objects.select_for_update().filter(pk=item.pk).first()  # serialize per item
        current = (
            PrivilegeAssessment.objects.filter(
                item=item, version=version, acquisition=acquisition, proceeding=proceeding,
                superseded_by__isnull=True,
            )
            .order_by("-reviewed_at", "-id")
            .first()
        )
        assessment = PrivilegeAssessment.objects.create(
            item=item, version=version, acquisition=acquisition, proceeding=proceeding, state=state,
            grounds=sorted(set(grounds or [])), other_ground=other_ground, private_rationale=private_rationale,
            approved_public_description=approved_public_description, reviewer=user,
            reviewed_at=timezone.now(), supersedes=current,
        )
        # Grounds and rationale are the user's private words: the log keeps the state change only.
        audit.record(user, actions.PRIVILEGE_SET, target=item, proceeding=proceeding,
                     detail={"assessment": assessment.id, "from": current.state if current else None, "to": state,
                             "version": version.number if version else None,
                             "acquisition": acquisition.id if acquisition else None})
        return assessment
