"""Settings → Storage: evidence drives, where evidence lives, and moving it.

Storage numbers (counts, bytes, hashes of moved files) are installation facts. Anything that names evidence
(the list of items, a move chosen by label) resolves through documents.scope for the proceeding given.
"""

from django.conf import settings
from django.db import transaction
from django.db.models import Count, Sum
from django.shortcuts import get_object_or_404
from rest_framework.decorators import api_view
from rest_framework.request import Request
from rest_framework.response import Response

from caseorg_core import audit
from caseorg_core.audit import actions
from caseorg_core.cases.models import Proceeding

from . import moves, scope, volumes
from .models import Blob
from .volume_models import BlobMove, StorageVolume, VolumeMoveJob

MB = 1024 * 1024
LIST_LIMIT = 500


def _volume(v: StorageVolume) -> dict:
    connected = v.status != StorageVolume.Status.OFFLINE
    free, total = volumes.space(v.mount_path) if connected else (None, None)
    stats = Blob.objects.filter(volume=v).aggregate(n=Count("id"), size=Sum("size"))
    return {
        "id": v.id, "label": v.label, "mount_path": v.mount_path, "status": v.status,
        "status_label": v.get_status_display(), "free_bytes": free, "total_bytes": total,
        "blob_count": stats["n"], "blob_bytes": stats["size"] or 0, "last_seen_at": v.last_seen_at,
        "last_verified_at": v.last_verified_at, "last_verified_ok": v.last_verified_ok,
    }


def _job(job: VolumeMoveJob) -> dict:
    return {
        "id": job.id, "target": job.target_label, "status": job.status,
        "status_label": job.get_status_display(), "total": job.total, "done": job.done, "moved": job.moved,
        "kept_old": job.kept_old, "failed": job.failed, "detail": job.detail, "can_resume": moves.can_resume(job),
        "requested_by": job.requested_by.get_username(), "created_at": job.created_at, "finished_at": job.finished_at,
    }


def _move(m: BlobMove) -> dict:
    return {
        "id": m.id, "sha256": m.sha256, "size": m.size, "from": m.from_label, "to": m.to_label, "result": m.result,
        "result_label": m.get_result_display(), "old_copy": m.old_copy, "old_copy_label": m.get_old_copy_display(),
        "detail": m.detail, "by": m.created_by.get_username() if m.created_by else None, "at": m.created_at,
    }


def _latest_backup() -> dict | None:
    from caseorg_core.platform import backups  # platform imports documents, so import late
    from caseorg_core.platform.models import BackupRecord

    rec = BackupRecord.objects.filter(status=BackupRecord.Status.OK, include_vault=True).first()
    if rec is None:
        return None
    return {"stamp": rec.stamp, "created_at": rec.created_at, "available": backups.resolve_archive_path(rec) is not None}


def overview(rescan: bool = False) -> dict:
    drives = volumes.find_volumes() if rescan else [volumes.refresh(v) for v in StorageVolume.objects.all()]
    free, total = volumes.space(settings.VAULT_DIR)
    main = Blob.objects.filter(volume__isnull=True).aggregate(n=Count("id"), size=Sum("size"))
    return {
        "main": {"label": volumes.MAIN_LABEL, "path": str(settings.VAULT_DIR), "free_bytes": free,
                 "total_bytes": total, "blob_count": main["n"], "blob_bytes": main["size"] or 0},
        "drives": [_volume(v) for v in drives],
        "jobs": [_job(j) for j in VolumeMoveJob.objects.select_related("target", "requested_by")[:10]],
        "moves": [_move(m) for m in BlobMove.objects.select_related("created_by")[:50]],
        "latest_backup": _latest_backup(),
    }


@api_view(["GET"])
def storage(request: Request) -> Response:
    return Response(overview())


@api_view(["POST"])
def find_drives(request: Request) -> Response:
    """Look for every known drive again, at its recorded path and at the usual mount places."""
    return Response(overview(rescan=True))


@api_view(["POST"])
def drives(request: Request) -> Response:
    data = request.data if isinstance(request.data, dict) else {}
    try:
        volumes.add_volume(data.get("label", ""), data.get("path", ""), request.user)
    except volumes.VolumeError as exc:
        return Response({"detail": str(exc)}, status=400)
    return Response(overview(), status=201)


@api_view(["DELETE"])
def drive_detail(request: Request, volume_id: int) -> Response:
    """Forget a drive that holds no evidence. Its id file is left on the drive."""
    volume = get_object_or_404(StorageVolume, pk=volume_id)
    held = Blob.objects.filter(volume=volume).count()
    if held:
        return Response(
            {"detail": f"Drive “{volume.label}” still holds {held} file(s). Move them back to the main vault first.",
             "code": "volume_in_use"}, status=409,
        )
    active = [VolumeMoveJob.Status.QUEUED, VolumeMoveJob.Status.RUNNING]
    if volume.move_jobs.filter(status__in=active).exists():
        return Response({"detail": f"Drive “{volume.label}” has a move in progress. Try again when it is done.",
                         "code": "volume_in_use"}, status=409)
    audit.record(request.user, actions.SETTINGS_STORAGE, target=("drive", volume.id, volume.label),
                 detail={"change": "drive_removed"})
    volume.delete()
    return Response(overview())


# ------------------------------------------------------------------ which evidence


@api_view(["GET"])
def storage_evidence(request: Request) -> Response:
    """Evidence of one proceeding with its size and where it is stored, largest first."""
    proceeding = get_object_or_404(Proceeding, code=request.query_params.get("proceeding", ""))
    items: dict[int, dict] = {}
    seen: set[tuple[int, int]] = set()
    for v in scope.all_visible_versions(proceeding).select_related("blob__volume", "evidence_item"):
        row = items.setdefault(v.evidence_item_id, {
            "label": v.evidence_item.label, "title": v.evidence_item.title, "size": 0, "files": 0, "stored": []})
        if (v.evidence_item_id, v.blob_id) in seen:
            continue
        seen.add((v.evidence_item_id, v.blob_id))
        row["size"] += v.blob.size
        row["files"] += 1
        where = volumes.location_label(v.blob.volume)
        if where not in row["stored"]:
            row["stored"].append(where)
    rows = sorted(items.values(), key=lambda r: (-r["size"], r["label"]))
    return Response({"proceeding": proceeding.code, "total": len(rows), "items": rows[:LIST_LIMIT]})


def _selection(data: dict) -> tuple[list[Blob] | None, str]:
    """The blobs a move request names: by evidence label in a proceeding, and/or by a minimum size."""
    labels = data.get("labels")
    code = str(data.get("proceeding") or "")
    min_bytes = 0
    if data.get("min_size_mb") not in (None, ""):
        try:
            min_bytes = int(float(data["min_size_mb"]) * MB)
        except (TypeError, ValueError):
            return None, "min_size_mb must be a number."
        if min_bytes <= 0:
            return None, "min_size_mb must be more than 0."
    if labels is not None and (not isinstance(labels, list) or not labels or not code):
        return None, "Choose a proceeding and at least one evidence item."
    if labels is None and not min_bytes:
        return None, "Choose evidence items, or a minimum file size."
    if code:
        proceeding = get_object_or_404(Proceeding, code=code)
        versions = scope.all_visible_versions(proceeding).select_related("blob__volume", "evidence_item")
        if labels is not None:
            wanted = {str(x) for x in labels}
            versions = versions.filter(evidence_item__label__in=wanted)
            missing = sorted(wanted - {v.evidence_item.label for v in versions})
            if missing:  # same answer whether an item does not exist or is not permitted here
                return None, f"Not found in this proceeding: {', '.join(missing[:10])}."
        blobs = {v.blob_id: v.blob for v in versions if v.blob.size >= min_bytes}
        return list(blobs.values()), ""
    return list(Blob.objects.filter(size__gte=min_bytes).select_related("volume")), ""


@api_view(["POST"])
def storage_moves(request: Request) -> Response:
    """Move a selection to a drive (``target`` = drive id) or back to the main vault (``target`` = null).

    ``dry_run`` answers with what would move, and whether it fits, without starting anything.
    """
    data = request.data if isinstance(request.data, dict) else {}
    target = None
    if data.get("target") not in (None, "", "main"):
        target = StorageVolume.objects.filter(pk=data["target"]).first() if str(data["target"]).isdigit() else None
        if target is None:
            return Response({"detail": "No such drive."}, status=400)
        volumes.refresh(target)
        if target.status == StorageVolume.Status.OFFLINE:
            return Response(volumes.offline_payload(volumes.VolumeOffline(target.label)), status=409)
        if target.status == StorageVolume.Status.READ_ONLY:
            return Response({"detail": f"Drive “{target.label}” is read-only.", "code": "volume_read_only"}, status=409)
    blobs, error = _selection(data)
    if blobs is None:
        return Response({"detail": error}, status=400)
    target_pk = target.pk if target else None
    to_move = [b for b in blobs if b.volume_id != target_pk]
    need = sum(b.size for b in to_move)
    free, _total = volumes.space(target.mount_path if target else settings.VAULT_DIR)
    summary = {
        "target": volumes.location_label(target), "selected": len(blobs), "to_move": len(to_move),
        "already_there": len(blobs) - len(to_move), "bytes": need, "free_bytes": free,
        "fits": free is None or need + moves.SPACE_MARGIN <= free,
    }
    if data.get("dry_run"):
        return Response(summary)
    if not blobs:
        return Response({"detail": "Nothing matches this selection."}, status=400)
    if not summary["fits"]:
        return Response({"detail": f"Not enough free space on {summary['target']} for this selection.",
                         "code": "no_space", **summary}, status=409)
    with transaction.atomic():
        job = moves.start_job([b.id for b in blobs], target, request.user)
    return Response({"job": _job(job), **summary}, status=202)


@api_view(["POST"])
def storage_move_resume(request: Request, job_id: int) -> Response:
    job = get_object_or_404(VolumeMoveJob.objects.select_related("target", "requested_by"), pk=job_id)
    if not moves.can_resume(job):
        return Response({"detail": "This move is finished or still running.", "code": "not_resumable"}, status=409)
    with transaction.atomic():
        moves.resume_job(job)
    return Response({"job": _job(job)}, status=202)
