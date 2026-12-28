"""The Trash: deleting an evidence item, first reversibly, then for good.

- **Trash** hides the item in every case (``review.policy`` leaves it out) until it is restored. A reason is kept.
- **Erase** (from the Trash only) removes the item, its versions, copies, extracted text, passages and everything
  made from them (``documents.purge``), then its file bytes when no other item shares them.

Deleting is never refused: the owner decides what to delete (decided 2026-12-09). A frozen binder or production
edition, or an approved privilege list, still can't lose its pages or rows, so erasing an item one holds is refused by
the database guard. Backups made before an erase
still hold the item.
"""

from __future__ import annotations

import logging
import os

from django.db import DatabaseError, transaction
from django.db.models import Q
from django.utils import timezone

from caseorg_core import audit
from caseorg_core.audit import actions
from caseorg_core.cases.models import Proceeding
from caseorg_core.platform import files

from . import kept_uses, media_peaks, purge
from .models import Blob, EvidenceItem, UseGrant

log = logging.getLogger(__name__)


class TrashError(ValueError):
    pass


def blockers(item: EvidenceItem) -> list[dict]:
    """The court records that stop ``item`` being deleted. Strict: a failing check raises."""
    return [k for k in kept_uses.everywhere(item) if k.get("blocks_delete")]


def in_case(proceeding: Proceeding):
    """Items in the Trash belonging to ``proceeding``."""
    return EvidenceItem.objects.filter(
        trashed_at__isnull=False,
    ).filter(
        Q(proceeding=proceeding)
        | Q(
            id__in=UseGrant.objects.filter(proceeding=proceeding, status=UseGrant.Status.APPROVED).values(
                "acquisition__evidence_item_id"
            )
        )
    ).distinct()


@transaction.atomic
def trash(proceeding: Proceeding, item: EvidenceItem, *, reason: str, user) -> EvidenceItem:
    reason = (reason or "").strip()
    item = EvidenceItem.objects.select_for_update().get(pk=item.pk)
    if item.trashed_at is not None:
        raise TrashError(f"{item.label} is already in the Trash.")
    item.trashed_at, item.trashed_by, item.trash_reason = timezone.now(), user, reason
    item.save(update_fields=["trashed_at", "trashed_by", "trash_reason"])
    audit.record(user, actions.EVIDENCE_TRASHED, target=item, proceeding=proceeding)
    return item


def trashed_or_none(proceeding: Proceeding, label: str) -> EvidenceItem | None:
    return (in_case(proceeding).filter(label=label).first()
            or in_case(proceeding).filter(label_aliases__label=label).first())


@transaction.atomic
def restore(proceeding: Proceeding, item: EvidenceItem, *, user) -> EvidenceItem:
    item = EvidenceItem.objects.select_for_update().get(pk=item.pk)
    item.trashed_at, item.trashed_by, item.trash_reason = None, None, ""
    item.save(update_fields=["trashed_at", "trashed_by", "trash_reason"])
    audit.record(user, actions.EVIDENCE_RESTORED, target=item, proceeding=proceeding)
    return item


def _plan(item: EvidenceItem) -> tuple[purge.Plan, set]:
    p = purge.plan(EvidenceItem, [item.pk])
    return p, purge.forward_ids(p, Blob)


def preview(item: EvidenceItem) -> dict:
    """What erasing would remove, without removing anything."""
    try:
        p, blob_ids = _plan(item)
    except purge.Blocked as exc:
        raise TrashError(str(exc)) from exc
    shared = Blob.objects.filter(id__in=blob_ids).filter(
        Q(versions__evidence_item__trashed_at__isnull=True) & ~Q(versions__evidence_item=item)
    ).distinct().count()
    return {"label": item.label, "counts": p.counts(), "files": len(blob_ids) - shared, "shared_files": shared}


def _held_by(proceeding: Proceeding, item: EvidenceItem) -> str:
    """The locked records of this case that hold ``item``. Another case's are never named, nor that there are any."""
    try:
        with transaction.atomic():
            held = [k["detail"] for k in blockers(item) if k.get("locked") and k["proceeding"] == proceeding.code]
    except Exception:  # noqa: BLE001 - the erase is refused either way; only the reason is missing
        log.exception("Could not name what holds item %s", item.pk)
        held = []
    return " ".join(held) or "A record that can't change still needs it."


def erase(proceeding: Proceeding, item: EvidenceItem, *, confirm: str, user) -> dict:
    """Erase a trashed item for good. ``confirm`` must be its label."""
    if item.trashed_at is None:
        raise TrashError("Only an item in the Trash can be erased.")
    if (confirm or "").strip() != item.label:
        raise TrashError(f"Type {item.label} to confirm.")
    label = item.label
    with transaction.atomic():
        item = EvidenceItem.objects.select_for_update().get(pk=item.pk)
        try:
            p, blob_ids = _plan(item)
        except purge.Blocked as exc:
            raise TrashError(str(exc)) from exc
        case, hashes = item.proceeding or proceeding, list(Blob.objects.filter(id__in=blob_ids).values_list("sha256", flat=True))
        try:
            with transaction.atomic():
                purge.run(p)
        except DatabaseError as exc:  # e.g. a frozen binder edition guards its pages
            raise TrashError(f"{item.label} can't be erased for good. {_held_by(proceeding, item)} "
                             "It stays in the Trash, hidden everywhere.") from exc
        # Bytes no other row needs any more go too (another item may share identical bytes).
        gone: list[Blob] = []
        for blob in Blob.objects.filter(id__in=blob_ids):
            if not purge.still_referenced(Blob, blob.pk):
                gone.append(blob)
        if gone:
            bp = purge.plan(Blob, [b.pk for b in gone])
            purge.run(bp)
        paths = [_path(b) for b in gone]
        transaction.on_commit(lambda: _unlink_all(paths))
        transaction.on_commit(lambda: media_peaks.remove(case, hashes))
        audit.record(user, actions.EVIDENCE_ERASED, target=("documents.evidenceitem", "", label),
                     proceeding=proceeding, detail={"files": len(gone)})
    return {"label": label, "counts": p.counts(), "files": len(gone)}


def _path(blob: Blob):
    try:
        return blob.path
    except Exception:  # noqa: BLE001 - its drive is offline: the bytes stay there, unreferenced
        log.warning("Erased blob %s is on a drive that is not connected; its file was left in place.", blob.sha256)
        return None


def _unlink_all(paths) -> None:
    for path in paths:
        if path is None:
            continue
        try:
            os.chmod(path, 0o644)
        except OSError:
            pass
        try:
            files.remove(path)
        except OSError:
            log.exception("Couldn't remove erased file %s", path)
