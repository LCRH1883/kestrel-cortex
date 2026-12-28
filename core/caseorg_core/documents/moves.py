"""Move blobs between the main vault and evidence drives. Content never changes; only where it lives.

One blob: copy, check the SHA-256 of the copy as it sits on the destination, switch the pointer, then
remove the old copy only when a verified backup includes the file (otherwise keep it and say why).
Every attempt is one append-only ``BlobMove`` row. Moving a blob that is already at the destination
only tries again to remove a kept old copy, so a job can be run again at any time.
"""

import hashlib
import os
import time
import uuid
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path

from django.db import transaction
from django.utils import timezone
from django_q.tasks import async_task

from caseorg_core import audit
from caseorg_core.audit import actions
from caseorg_core.platform import files

from . import vault, volumes
from .models import Blob
from .volume_models import BlobMove, StorageVolume, VolumeMoveJob

TASK_TIMEOUT_S = 600  # the queue's limit for one task
BUDGET_S = 300  # no new file after this long in one task; the rest goes to a follow-up task
STALE = timedelta(seconds=TASK_TIMEOUT_S + 120)
SPACE_MARGIN = 64 * 1024 * 1024

NO_BACKUP = (
    "The old copy was kept: no verified backup includes this file. Make a backup that includes the evidence "
    "vault, then move the same files again to free the space."
)


class MoveError(Exception):
    """A move that cannot go ahead; the message is safe to show and is written to the log."""


@dataclass
class Outcome:
    result: str  # BlobMove.Result value, or "unchanged" when there was nothing to do
    old_copy: str
    detail: str


def _copy(src: Path, part: Path) -> str:
    """Copy ``src`` to ``part`` and return the SHA-256 of the bytes that were read."""
    digest = hashlib.sha256()
    with open(src, "rb") as fin, open(part, "xb") as out:
        for chunk in iter(lambda: fin.read(vault.CHUNK), b""):
            digest.update(chunk)
            out.write(chunk)
        out.flush()
        os.fsync(out.fileno())
    return digest.hexdigest()


def _unlink(path: Path) -> None:
    try:
        os.chmod(path, 0o644)
    except OSError:
        pass
    files.remove(path)


def _place(src: Path, dest_root: Path, blob: Blob, dest_label: str) -> Path:
    """Put a verified copy of the blob under ``dest_root``. Raises MoveError and leaves no bad copy behind."""
    final = dest_root / blob.relative_path
    if final.exists():
        if vault.sha256_of(final) == blob.sha256:
            return final  # an earlier, interrupted move already put it there
        _unlink(final)  # a broken leftover that no record points at
    tmp = dest_root / "tmp"
    tmp.mkdir(parents=True, exist_ok=True)
    part = tmp / f"{uuid.uuid4().hex}.part"
    try:
        if _copy(src, part) != blob.sha256:
            raise MoveError("The file at its current place does not match its recorded SHA-256. Nothing was moved.")
        final.parent.mkdir(parents=True, exist_ok=True)
        files.replace(part, final)
    finally:
        part.unlink(missing_ok=True)
    try:
        os.chmod(final, 0o444)
    except OSError:
        pass  # exFAT and FAT drives have no file modes
    if vault.sha256_of(final) != blob.sha256:
        _unlink(final)
        raise MoveError(f"The copy on {dest_label} did not match the original (SHA-256). The original was kept.")
    return final


def _settle_old_copy(old: Path, blob: Blob, cover) -> tuple[str, str]:
    """Remove the old copy when a verified backup includes the file. Returns (BlobMove.OldCopy, why)."""
    record = cover.covering(blob.relative_path, blob.size)
    if record is None:
        return BlobMove.OldCopy.KEPT, NO_BACKUP
    try:
        _unlink(old)
    except OSError as exc:
        return BlobMove.OldCopy.KEPT, f"The old copy was kept: it could not be removed ({exc.strerror or exc})."
    return BlobMove.OldCopy.REMOVED, f"Old copy removed; backup {record.stamp} includes this file."


def _log(blob, source, target, result, old_copy, detail, actor, job_id) -> Outcome:
    BlobMove.objects.create(
        blob=blob, sha256=blob.sha256, size=blob.size,
        from_label=volumes.location_label(source), from_volume_id=source.volume_id if source else "",
        to_label=volumes.location_label(target), to_volume_id=target.volume_id if target else "",
        result=result, old_copy=old_copy, detail=detail, job_id=job_id,
        created_by=actor if (actor is not None and getattr(actor, "is_authenticated", False)) else None,
    )
    return Outcome(result, old_copy, detail)


def _cover():
    from caseorg_core.platform.backup_index import BackupCover  # platform imports documents, so import late

    return BackupCover()


def release_old_copy(blob: Blob, *, actor=None, cover=None, job_id=None) -> Outcome:
    """A blob already where it should be: remove the old copy an earlier move kept, if a backup now covers it."""
    unchanged = Outcome("unchanged", BlobMove.OldCopy.NONE, "Already there.")
    last = blob.moves.exclude(result=BlobMove.Result.FAILED).order_by("-id").first()
    if last is None or last.result != BlobMove.Result.MOVED or last.old_copy != BlobMove.OldCopy.KEPT:
        return unchanged
    old_volume = None
    if last.from_volume_id:
        old_volume = StorageVolume.objects.filter(volume_id=last.from_volume_id).first()
        if old_volume is None:
            return unchanged
    current = blob.volume
    kept = Outcome("unchanged", BlobMove.OldCopy.KEPT, "")
    try:
        old = volumes.root_of(old_volume) / blob.relative_path
        here = blob.path
    except volumes.VolumeOffline as exc:
        kept.detail = f"The old copy was kept: {exc}"
        return kept
    if not old.exists() or old.resolve() == here.resolve():
        return unchanged
    if not vault.verify(blob):
        kept.detail = "The old copy was kept: the file at its new place could not be verified."
        return kept
    state, why = _settle_old_copy(old, blob, cover or _cover())
    if state != BlobMove.OldCopy.REMOVED:
        kept.detail = why
        return kept
    return _log(blob, old_volume, current, BlobMove.Result.RELEASED, state, why, actor, job_id)


def move_blob(blob: Blob, target: StorageVolume | None, *, actor=None, cover=None, job_id=None) -> Outcome:
    """Move one blob to ``target`` (None = the main vault). Never raises for an expected problem; it is logged."""
    blob = Blob.objects.select_related("volume").get(pk=blob.pk)
    source = blob.volume
    if (source.pk if source else None) == (target.pk if target else None):
        return release_old_copy(blob, actor=actor, cover=cover, job_id=job_id)
    dest_label = "the main vault" if target is None else f"drive “{target.label}”"
    try:
        src = blob.path
        dest_root = volumes.root_of(target)
        if not src.is_file():
            raise MoveError("The file is missing at its current place. Nothing was moved.")
        if target is not None and not volumes._writable(dest_root):
            raise MoveError(f"Drive “{target.label}” is read-only. Nothing was moved.")
        free, _total = volumes.space(dest_root)
        if free is not None and free < blob.size + SPACE_MARGIN:
            raise MoveError(f"Not enough free space on {dest_label}. Nothing was moved.")
        _place(src, dest_root, blob, dest_label)
    except (MoveError, volumes.VolumeOffline) as exc:
        return _log(blob, source, target, BlobMove.Result.FAILED, BlobMove.OldCopy.NONE, str(exc), actor, job_id)
    except OSError as exc:
        why = f"Could not copy to {dest_label} ({exc.strerror or exc}). The original was kept."
        return _log(blob, source, target, BlobMove.Result.FAILED, BlobMove.OldCopy.NONE, why, actor, job_id)

    if not Blob.objects.filter(pk=blob.pk, volume=source).update(volume=target):
        why = "The file was moved by another job meanwhile. Nothing was changed."
        return _log(blob, source, target, BlobMove.Result.FAILED, BlobMove.OldCopy.NONE, why, actor, job_id)
    state, why = _settle_old_copy(src, blob, cover or _cover())
    return _log(blob, source, target, BlobMove.Result.MOVED, state, why, actor, job_id)


# ------------------------------------------------------------------ jobs


def _queue(job_id: int) -> None:
    transaction.on_commit(lambda: async_task(
        "caseorg_core.documents.moves.run", job_id, task_name=f"volume-move-{job_id}-{int(time.time())}",
        timeout=TASK_TIMEOUT_S,
    ))


def start_job(blob_ids: list[int], target: StorageVolume | None, user) -> VolumeMoveJob:
    ids = sorted(set(blob_ids))
    job = VolumeMoveJob.objects.create(
        target=target, to_main=target is None, target_label=volumes.location_label(target), blob_ids=ids,
        total=len(ids), requested_by=user,
    )
    audit.record(user, actions.SETTINGS_STORAGE, target=("drive", target.pk if target else "", job.target_label),
                 detail={"change": "move_started", "job": job.id, "files": len(ids), "to_main": target is None})
    _queue(job.id)
    return job


def can_resume(job: VolumeMoveJob) -> bool:
    if job.status == VolumeMoveJob.Status.DONE or (job.target_id is None and not job.to_main):
        return False
    if job.status == VolumeMoveJob.Status.FAILED:
        return True
    return (job.heartbeat_at or job.created_at) < timezone.now() - STALE  # a worker that went away


def resume_job(job: VolumeMoveJob) -> VolumeMoveJob:
    job.status = VolumeMoveJob.Status.QUEUED
    job.heartbeat_at = timezone.now()
    job.save(update_fields=["status", "heartbeat_at"])
    _queue(job.id)
    return job


def run(job_id: int) -> str:
    """Worker task. Continues at ``job.done``, so a retried or resumed task never starts over."""
    job = VolumeMoveJob.objects.select_related("target", "requested_by").get(pk=job_id)
    if job.status == VolumeMoveJob.Status.DONE:
        return "already done"
    if job.target is None and not job.to_main:
        job.status = VolumeMoveJob.Status.DONE
        job.finished_at = timezone.now()
        job.detail = f"Drive “{job.target_label}” was removed from the list; the rest was not moved."
        job.save(update_fields=["status", "finished_at", "detail"])
        return "drive removed"
    began = time.monotonic()
    job.status = VolumeMoveJob.Status.RUNNING
    job.heartbeat_at = timezone.now()
    job.save(update_fields=["status", "heartbeat_at"])
    cover = _cover()
    try:
        while job.done < len(job.blob_ids):
            if time.monotonic() - began > BUDGET_S:
                _queue(job.id)
                return "continues in a follow-up task"
            blob = Blob.objects.filter(pk=job.blob_ids[job.done]).first()
            if blob is not None:
                outcome = move_blob(blob, job.target, actor=job.requested_by, cover=cover, job_id=job.id)
                if outcome.result == BlobMove.Result.FAILED:
                    job.failed += 1
                    job.detail = outcome.detail
                elif outcome.old_copy == BlobMove.OldCopy.KEPT:
                    job.kept_old += 1
                    job.detail = job.detail or outcome.detail
                if outcome.result == BlobMove.Result.MOVED:
                    job.moved += 1
            job.done += 1
            job.heartbeat_at = timezone.now()
            job.save(update_fields=["done", "moved", "kept_old", "failed", "detail", "heartbeat_at"])
    except Exception as exc:
        job.status = VolumeMoveJob.Status.FAILED
        job.detail = f"Stopped: {exc}"
        job.save(update_fields=["status", "detail"])
        raise
    job.status = VolumeMoveJob.Status.DONE
    job.finished_at = timezone.now()
    job.save(update_fields=["status", "finished_at"])
    return f"done: {job.moved} moved, {job.kept_old} old copies kept, {job.failed} not moved"
