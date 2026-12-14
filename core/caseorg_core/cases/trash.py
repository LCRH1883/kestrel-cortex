"""Deleting a case: first to the Trash (can be undone), then erased for good (approved 2026-12-10).

- **Trash** hides the case everywhere: ``Proceeding.objects`` leaves it out, so every page, list and link does too.
  Nothing is removed; ``restore`` brings it back as it was.
- **Erase** (from the Trash only, typing the case's name) removes the case and everything that belongs to it:
  pleadings (filed ones too), court documents, binders (frozen editions too), notes, tasks, chats and the evidence
  used only in this case, with their files. Evidence also used in another case stays there; only this case's use of
  it goes. A full backup (database and files) is made first, so even an erase can be undone from Settings → Backups.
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
from caseorg_core.documents import purge
from caseorg_core.documents.models import Blob, CaseEvidence, EvidenceItem, UseGrant
from caseorg_core.documents.trash import _path, _unlink_all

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
    """(items used only in this case: erased with it, items also used in another case: kept there)."""
    def items_in(q: Q) -> set:
        via_grant = UseGrant.objects.filter(q).values_list("acquisition__evidence_item_id", flat=True)
        via_case = CaseEvidence.objects.filter(q).values_list("evidence_item_id", flat=True)
        return set(via_grant) | set(via_case)

    here = items_in(Q(proceeding=proceeding))
    elsewhere = items_in(~Q(proceeding=proceeding)) & here
    return here - elsewhere, elsewhere


def _plan(proceeding: Proceeding) -> tuple[purge.Plan, set, int]:
    only_here, shared = _evidence(proceeding)
    p = purge.Plan()
    if only_here:
        purge.plan(EvidenceItem, only_here, p)
    purge.plan(Proceeding, [proceeding.pk], p)
    return p, purge.forward_ids(p, Blob), len(shared)


def _named_counts(p: purge.Plan) -> dict[str, int]:
    counts = p.counts()
    counts.pop("proceedings", None)  # the case itself
    return counts


def preview(proceeding: Proceeding) -> dict:
    """What erasing would remove, without removing anything."""
    try:
        p, blob_ids, shared_items = _plan(proceeding)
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
        try:
            p, blob_ids, _shared = _plan(proceeding)
        except purge.Blocked as exc:
            raise CaseTrashError(str(exc)) from exc
        purge.run(p, frozen_binders=True)
        # Bytes no other row needs any more go too (an item in another case may share identical bytes).
        gone = [b for b in Blob.objects.filter(id__in=blob_ids) if not purge.still_referenced(Blob, b.pk)]
        if gone:
            purge.run(purge.plan(Blob, [b.pk for b in gone]))
        paths = [_path(b) for b in gone]
        transaction.on_commit(lambda: _unlink_all(paths))
        audit.record(user, actions.CASE_ERASED, target=("cases.proceeding", "", code),
                     detail={"label": label, "files": len(gone), "backup": backup_stamp})
    return {"code": code, "label": label, "counts": _named_counts(p), "files": len(gone), "backup": backup_stamp}
