"""Deleting a case: first to the Trash (can be undone), then erased for good (approved 2026-12-10).

- **Trash** hides the case everywhere: ``Proceeding.objects`` leaves it out, so every page, list and link does too.
  Nothing is removed; ``restore`` brings it back as it was.
- **Erase** (from the Trash only, typing the case's name) removes the case and everything that belongs to it:
  pleadings (filed ones too), court documents, binders (frozen editions too), notes, tasks, chats and the evidence
  used only in this case, with their files. Evidence also used in another case stays there; only this case's use of
  it goes. An item taken out of the case that waits in the Inbox stops the erase: it would go with the case, though
  the user has only decided it does not belong there. A full backup (database and files) is made first, so even an erase can be undone from Settings → Backups.
  The activity log keeps its record of the case.
"""

from __future__ import annotations

import logging

from django.apps import apps
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from caseorg_core import audit
from caseorg_core.audit import actions
from caseorg_core.documents import ownership, purge, scope, shared_split, vault
from caseorg_core.documents.models import Blob, BlobMove, CaseEvidence, EvidenceItem, UseGrant
from caseorg_core.documents.trash import _path, _unlink_all
from caseorg_core.platform import files
from caseorg_core.platform.access import READ_EVIDENCE, can

from .models import Proceeding

log = logging.getLogger(__name__)


class CaseTrashError(ValueError):
    pass


def trashed():
    """Cases in the Trash, most recently deleted first."""
    return Proceeding.all_objects.filter(trashed_at__isnull=False).order_by("-trashed_at")


def trashed_case(code: str) -> Proceeding | None:
    return trashed().filter(code=code).first()


@transaction.atomic
def trash(proceeding: Proceeding, *, reason: str = "", user) -> Proceeding:
    proceeding = Proceeding.all_objects.select_for_update().get(pk=proceeding.pk)
    if proceeding.trashed_at is not None:
        raise CaseTrashError(f"{proceeding.display_label} is already in the Trash.")
    proceeding.trashed_at, proceeding.trashed_by = timezone.now(), user
    proceeding.trash_reason = (reason or "").strip()
    proceeding.save(update_fields=["trashed_at", "trashed_by", "trash_reason"])
    audit.record(user, actions.CASE_TRASHED, target=proceeding, proceeding=proceeding)
    return proceeding


@transaction.atomic
def restore(proceeding: Proceeding, *, user) -> Proceeding:
    proceeding = Proceeding.all_objects.select_for_update().get(pk=proceeding.pk)
    proceeding.trashed_at, proceeding.trashed_by, proceeding.trash_reason = None, None, ""
    proceeding.save(update_fields=["trashed_at", "trashed_by", "trash_reason"])
    audit.record(user, actions.CASE_RESTORED, target=proceeding, proceeding=proceeding)
    return proceeding


def _evidence(proceeding: Proceeding) -> tuple[set, set]:
    """(items owned by / used only in this case: erased with it, legacy items also used elsewhere: kept there)."""
    def items_in(q: Q) -> set:
        via_grant = UseGrant.objects.filter(q).values_list("acquisition__evidence_item_id", flat=True)
        via_case = CaseEvidence.objects.filter(q).values_list("evidence_item_id", flat=True)
        return set(via_grant) | set(via_case)

    owned = set(EvidenceItem.objects.filter(proceeding=proceeding).values_list("id", flat=True))
    here = owned | items_in(Q(proceeding=proceeding))
    # A withdrawn permission alone is not use, unless that case still has records that cite the item.
    current = ~Q(proceeding=proceeding) & ~Q(status=UseGrant.Status.REVOKED)
    elsewhere = here & (
        set(UseGrant.objects.filter(current).values_list("acquisition__evidence_item_id", flat=True))
        | set(CaseEvidence.objects.filter(~Q(proceeding=proceeding)).values_list("evidence_item_id", flat=True))
    )
    withdrawn = UseGrant.objects.filter(
        ~Q(proceeding=proceeding), status=UseGrant.Status.REVOKED, acquisition__evidence_item__in=here - elsewhere,
    ).select_related("acquisition__evidence_item", "proceeding")
    for grant in withdrawn:
        item = grant.acquisition.evidence_item
        if item.pk not in elsewhere and shared_split.records_in_case(item, grant.proceeding, strict=False):
            elsewhere.add(item.pk)
    return here - elsewhere, elsewhere


def _waiting(only_here: set) -> int:
    """How many of the items that would be erased with the case were taken out of it and wait in the Inbox: no case
    may use them, and they are not in the Trash. An email counts once: its attachments are inside it."""
    from caseorg_core.correspondence.services import sorting
    from caseorg_core.documents.models import Acquisition

    approved = UseGrant.objects.filter(status=UseGrant.Status.APPROVED)
    return (
        Acquisition.objects.filter(evidence_item__in=only_here, evidence_item__trashed_at__isnull=True)
        .exclude(evidence_item__in=approved.values("acquisition__evidence_item_id"))
        .exclude(sorting.is_part(), evidence_item__area=sorting.AREA)
        .values("evidence_item_id").distinct().count()
    )


def _refuse_waiting(proceeding: Proceeding) -> None:
    n = _waiting(_evidence(proceeding)[0])
    if n:
        it = "it" if n == 1 else "them"
        raise CaseTrashError(
            f"{n} {'item' if n == 1 else 'items'} taken out of this case {'is' if n == 1 else 'are'} waiting in the "
            f"Inbox and would be erased too. Nothing was erased. File {it} in another case first, or restore this "
            f"case and file {it} back in it; you can then keep or delete {it} there.")


def _hand_over_shared(proceeding: Proceeding, user) -> None:
    """Items this case owns that another case still uses get that case as their owner, with their files, so nothing
    of theirs depends on the case being erased."""
    _only_here, shared = _evidence(proceeding)
    for item in EvidenceItem.objects.filter(pk__in=shared, proceeding=proceeding).order_by("pk"):
        heir = ownership.other_user(item, proceeding)
        if heir is None:
            raise CaseTrashError(f"{item.label} is used in another case that could not be found. Nothing was erased.")
        # Named only if that case may see the item now: a sealed or withdrawn one is not told of.
        seen = can(user, READ_EVIDENCE, heir) and scope.visible_items(heir).filter(pk=item.pk).exists()
        try:
            ownership.take_over(item, heir)
        except (OSError, RuntimeError) as exc:
            raise CaseTrashError(
                (f"{item.label} is also used in {heir.display_label}, and its file could not be copied there " if seen
                 else f"The file of {item.label} could not be moved out of this case's storage ")
                + "(is its evidence drive connected?). Nothing was erased."
            ) from exc


def _check_files_not_needed_elsewhere(proceeding: Proceeding, p: purge.Plan) -> None:
    """Refuse the erase when a record it keeps still needs one of this case's files."""
    blobs = Blob.objects.filter(proceeding=proceeding)
    for related, fk in purge._relations(Blob):
        if related is BlobMove:
            continue  # the history of moving the file between drives goes with the file
        kept = related._base_manager.filter(**{f"{fk.name}__in": blobs}).exclude(pk__in=p.seen[related])
        if kept.exists():
            raise CaseTrashError("Another case still uses a file stored in this one. Nothing was erased.")


def _plan(proceeding: Proceeding) -> tuple[purge.Plan, set, int, int]:
    only_here, shared = _evidence(proceeding)
    p = purge.Plan()
    if only_here:
        purge.plan(EvidenceItem, only_here, p)
    case_blob_ids = set(Blob.objects.filter(proceeding=proceeding).values_list("id", flat=True))
    purge.plan(Proceeding, [proceeding.pk], p)
    return p, purge.forward_ids(p, Blob) | case_blob_ids, len(shared), _waiting(only_here)


def _named_counts(p: purge.Plan) -> dict[str, int]:
    counts = p.counts()
    counts.pop("proceedings", None)  # the case itself
    return counts


def preview(proceeding: Proceeding) -> dict:
    """What erasing would remove, without removing anything."""
    try:
        p, blob_ids, shared_items, waiting = _plan(proceeding)
    except purge.Blocked as exc:
        raise CaseTrashError(str(exc)) from exc
    from caseorg_core.cases.models import PleadingVersion

    filed = PleadingVersion.objects.filter(proceeding=proceeding, status=PleadingVersion.Status.FILED).count()
    frozen = _frozen_editions(proceeding)
    return {
        "code": proceeding.code,
        "label": proceeding.display_label,
        "counts": _named_counts(p),
        "files": len(blob_ids),
        "shared_items": shared_items,
        "waiting_in_inbox": waiting,  # not 0: the erase is refused until they are filed or deleted
        "filed_pleadings": filed,
        "frozen_binder_editions": frozen,
    }


def _frozen_editions(proceeding: Proceeding) -> int:
    try:  # by name: core never imports a product module
        edition = apps.get_model("binders", "BinderEdition")
    except LookupError:  # a product without binders
        return 0
    return edition.objects.filter(binder__proceeding=proceeding, frozen_at__isnull=False).count()


def erase(proceeding: Proceeding, *, confirm: str, user, backup=None) -> dict:
    """Erase a trashed case for good. ``confirm`` must be its name (or its code). ``backup`` makes the safety backup
    first (``platform.backups.create_backup``); if it fails, nothing is erased."""
    if proceeding.trashed_at is None:
        raise CaseTrashError("Only a case in the Trash can be erased.")
    typed = (confirm or "").strip()
    if typed not in {proceeding.display_label, proceeding.code}:
        raise CaseTrashError(f"Type {proceeding.display_label} to confirm.")
    _refuse_waiting(proceeding)
    code, label = proceeding.code, proceeding.display_label
    backup_stamp = None
    if backup is not None:
        try:
            record = backup()
        except Exception as exc:  # noqa: BLE001 - any failure means no safety copy: stop
            raise CaseTrashError(f"Couldn't make the backup taken before erasing, so nothing was erased: {exc}") from exc
        if getattr(record, "status", "ok") != "ok":
            raise CaseTrashError("Couldn't make the backup taken before erasing, so nothing was erased. "
                                 "Check Settings → Backups.")
        backup_stamp = getattr(record, "stamp", None)
    with transaction.atomic():
        proceeding = Proceeding.all_objects.select_for_update().get(pk=proceeding.pk)
        _refuse_waiting(proceeding)  # again: one may have been taken out while the backup was made
        case_vault_dir = vault.case_dir(proceeding)
        _hand_over_shared(proceeding, user)
        try:
            p, blob_ids, _shared, _none = _plan(proceeding)
        except purge.Blocked as exc:
            raise CaseTrashError(str(exc)) from exc
        _check_files_not_needed_elsewhere(proceeding, p)
        purge.run(p, frozen_binders=True)
        # Bytes no other row needs any more go too (each case owns its own blobs).
        gone = [b for b in Blob.objects.filter(id__in=blob_ids) if not purge.still_referenced(Blob, b.pk)]
        if gone:
            purge.run(purge.plan(Blob, [b.pk for b in gone]))
        paths = [_path(b) for b in gone]
        # Only remove the whole case vault directory when no surviving (e.g. legacy shared)
        # Blob row still points inside it.
        dir_prefix = f"cases/{proceeding.storage_key}/"
        can_remove_dir = not Blob.objects.filter(relative_path__startswith=dir_prefix).exists()

        def _cleanup_case_files():
            _unlink_all(paths)
            if can_remove_dir and case_vault_dir.exists():
                files.remove_tree(case_vault_dir)

        transaction.on_commit(_cleanup_case_files)
        audit.record(user, actions.CASE_ERASED, target=("cases.proceeding", "", code),
                     detail={"label": label, "files": len(gone), "backup": backup_stamp})
    return {"code": code, "label": label, "counts": _named_counts(p), "files": len(gone), "backup": backup_stamp}
