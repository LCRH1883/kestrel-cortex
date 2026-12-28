"""Review actions: assign inbox copies to a proceeding, record decisions, superseding.

Assignment is the explicit reviewer decision that creates an approved UseGrant.
Every write here is transactional; previews (`plan_assign`) write nothing.
"""

from __future__ import annotations

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from caseorg_core import audit
from caseorg_core.audit import actions
from caseorg_core.cases.models import Proceeding
from caseorg_core.documents.models import Acquisition, CaseEvidence, DocumentVersion, EvidenceItem, UseGrant, UseGrantChange

from . import copy_protection, policy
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


def plan_assign(acquisitions: list[Acquisition], proceeding: Proceeding, purpose: str, audience: str, *,
                check_held: bool = True) -> list[dict]:
    """What assigning these copies would do, with plain-language warnings. Writes nothing. ``label`` is the number
    the item has now; ``assign`` returns the one it has in the case."""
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
                "warnings": (_held_warning(acq, proceeding) if check_held else []) + assign_warnings(acq, proceeding),
            }
        )
    return rows


def _held_warning(acq: Acquisition, proceeding: Proceeding) -> list[str]:
    """Why filing this one would be refused: the case it was taken out of still needs it."""
    from caseorg_core.correspondence.services.sorting import with_parts
    from caseorg_core.documents import release

    if not _left_its_case(acq.evidence_item, proceeding):
        return []
    items = {a.evidence_item_id: a.evidence_item for a in with_parts([acq])}
    held = release.holds([i for i in items.values() if i.proceeding_id not in (None, proceeding.pk)])
    return [_why_held(acq.evidence_item, proceeding, held)] if held else []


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


def _left_its_case(item: EvidenceItem, proceeding: Proceeding) -> bool:
    """Owned by another case that has no permission to use it any more: it was filed there and taken out again."""
    return item.proceeding_id not in (None, proceeding.pk) and not UseGrant.objects.filter(
        acquisition__evidence_item=item, proceeding=item.proceeding_id, status=UseGrant.Status.APPROVED).exists()


def _why_held(item: EvidenceItem, proceeding: Proceeding, held) -> str:
    owner = Proceeding.all_objects.get(pk=item.proceeding_id).code
    return (f"{item.label} can't be filed in {proceeding.code} yet: {' '.join(h.text for h in held)} "
            f"File it in {owner} again first. {proceeding.code} can then have its own copy.")


def _take_over(change):
    """Run a change of owner, or say plainly that a file could not be copied. The transaction undoes the rest."""
    try:
        return change()
    except (OSError, RuntimeError) as exc:
        raise ValidationError({"detail": "A stored file could not be read or copied, so nothing was filed."}) from exc


def _take_back(families: dict[int, list[Acquisition]], proceeding: Proceeding) -> None:
    """Hand over items another case owns but was made to give up (by root item id, each with its parts), whole.
    One that a case still needs is refused: its own case can no longer show its files, so a copy would arrive
    without them."""
    from caseorg_core.documents import ownership

    for root_id, family in families.items():
        # Read again: an earlier family may have taken a shared attachment along.
        current = EvidenceItem.objects.in_bulk({a.evidence_item_id for a in family})
        root = current[root_id]
        if not _left_its_case(root, proceeding):
            continue
        away = [i for i in current.values() if i.proceeding_id not in (None, proceeding.pk)]
        if held := _take_over(lambda away=away: ownership.release_to(away, proceeding)):
            raise ValidationError({"detail": _why_held(root, proceeding, held)})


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
    include_parts: bool = True,
) -> list[dict]:
    from caseorg_core.correspondence.services.sorting import with_parts
    from caseorg_core.documents import ownership, transfer

    plan = plan_assign(acquisitions, proceeding, purpose, audience, check_held=False)
    now = timezone.now()
    copied_batch: list[transfer.CopiedItem] = []
    in_case: dict[int, str] = {}  # receipt -> the number its item has in this case
    copies: set[int] = set()
    # An email goes to the case with its attachments; evidence is assigned one item at a time.
    chosen = with_parts(acquisitions) if include_parts else list(acquisitions)
    back = [a for a in acquisitions if _left_its_case(a.evidence_item, proceeding)]
    if back:
        _take_back({a.evidence_item_id: with_parts([a]) for a in back}, proceeding)
        for acq in chosen:
            acq.refresh_from_db()
    for acq in chosen:
        item = EvidenceItem.objects.select_for_update().get(pk=acq.evidence_item_id)
        if item.proceeding_id is None:
            item = _take_over(lambda item=item: ownership.take_over(item, proceeding))
            acq.refresh_from_db()
        elif item.proceeding_id != proceeding.pk:
            # Evidence is strictly per-case: assigning an item already owned by another case
            # creates an independent copy in this case's vault instead of sharing across cases.
            copied = transfer.copy_item_to_case(
                source_proceeding=item.proceeding,
                target_proceeding=proceeding,
                item=item,
                user=user,
                basis=basis or "Assigned from the Evidence Inbox",
                purpose=purpose,
                audience=audience,
                source_acquisitions=[acq],
            )
            copied_batch.append(copied)
            in_case[acq.pk] = copied.target.label
            copies.add(acq.pk)
            record_decision(
                item=copied.target, proceeding=proceeding, purpose=purpose, relevance=relevance,
                rationale=rationale, user=user,
            )
            set_status(acq, InboxEntry.Status.CLASSIFIED, user)
            continue

        in_case[acq.pk] = item.label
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
            proceeding=proceeding, evidence_item=item,
            defaults={"placed_in": "correspondence" if item.area == "correspondence" else ""},
        )
        record_decision(
            item=item, proceeding=proceeding, purpose=purpose, relevance=relevance,
            rationale=rationale, user=user,
        )
        set_status(acq, InboxEntry.Status.CLASSIFIED, user)
    if copied_batch:
        transfer.relink_copied_family(copied_batch)
    for row in plan:
        row["label"] = in_case[row["acquisition_id"]]  # what Undo has to ask for
        row["copied"] = row["acquisition_id"] in copies  # the case got its own copy; another case keeps the item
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
    Grounds are recorded only on this item and its copies in the case (``passed_to``) - never on family members."""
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
        assessment.passed_to = copy_protection.pass_on_assessment(assessment)
        return assessment
